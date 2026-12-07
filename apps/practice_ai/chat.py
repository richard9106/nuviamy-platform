"""Local conversational tool routing. Free text and query results never reach Bedrock.

Only the selected category/topic reaches the existing provider boundary. Conversation
history stays in page memory; short-lived selections travel in an encrypted token.
"""
from django.utils.translation import gettext_lazy as ui_text

import json
import re
import unicodedata
from datetime import datetime, timedelta
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from cryptography.fernet import InvalidToken
from django.core.exceptions import PermissionDenied, ValidationError
from django.urls import reverse
from django.utils import timezone

from apps.accounts.access import has_practice_permission
from apps.appointments.models import Appointment
from apps.audit.models import AuditLog
from apps.audit.utils import log_audit_event
from apps.practices.fields import get_fernet
from .access import TOOLS, require_access
from .forms import ActionRequestForm
from .queries import ClientQuestionForm, QUESTIONS, answer
from .service import generate
from .tools import objects_for

HELP = (
    "I can check appointments, contact details, pending forms and invoice status, "
    "or prepare sessions, tasks, form templates, draft invoices and available hours. "
    "Try: ‘When is Keila’s next appointment?’ or ‘Create a task to review my forms’. "
    "I’ll ask for missing details and show a proposal before saving. "
    "You can also ask how to use NuviaMy, or about privacy and practice agreements. "
    "I don’t read clinical notes, send messages, take payments or make clinical decisions."
)


def normalized(value):
    return "".join(
        c
        for c in unicodedata.normalize("NFKD", value.casefold())
        if not unicodedata.combining(c)
    )


def pack(request, practice, state):
    return (
        get_fernet()
        .encrypt(
            json.dumps(
                {
                    "user": request.user.pk,
                    "practice": practice.pk,
                    "state": state,
                }
            ).encode()
        )
        .decode()
    )


def unpack(request, practice, token):
    try:
        payload = json.loads(get_fernet().decrypt(token.encode(), ttl=900))
        if payload["user"] != request.user.pk or payload["practice"] != practice.pk:
            raise PermissionDenied
        return payload["state"]
    except (InvalidToken, ValueError, KeyError, TypeError, UnicodeDecodeError):
        raise ValidationError(
            ui_text("This conversation has expired. Please start a new request.")
        ) from None


def detect(text):
    text = normalized(text)
    if re.search(r"\b(don.t|do not|never|no quiero|no crees|no hagas)\b", text):
        return None
    creating = re.search(
        r"\b(create|prepare|make|add|set|open|draft|crear|crea|creame|prepara|preparame|haz|hazme|anade|define|establece|abre)\b",
        text,
    )
    if re.search(
        r"\b(cancel|delete|remove|reschedule|cancelar|elimina|borra|mueve|reprograma)\b",
        text,
    ):
        return None
    if re.search(r"\b(task|remind me|reminder to|tarea|recuerdame)\b", text):
        return "task" if creating or re.search(r"remind me|recuerdame", text) else None
    if re.search(
        r"\b(availability|available hours|disponibilidad|horas disponibles)\b", text
    ):
        return "availability" if creating else None
    if re.search(r"\b(form|forms|questionnaire|formulario|formularios)\b", text):
        return (
            "forms"
            if re.search(r"pending|await|incomplete|pendiente|sin completar", text)
            else "form"
            if creating
            else None
        )
    if re.search(
        r"\b(invoice|invoices|billing|balance|factura|facturas|saldo)\b", text
    ):
        return (
            "invoice"
            if re.search(r"\b(create|prepare|make|crear|crea|prepara|haz)\b", text)
            else "billing"
        )
    if re.search(r"contact|email|phone|correo|telefono", text):
        return "contact"
    if re.search(
        r"\b(appointment|appointments|session|sessions|cita|citas|sesion|sesiones)\b",
        text,
    ):
        if re.search(
            r"\b(schedule|book|create|add|programa|programar|programame|agenda|agendar|agendame|crear|crea|creame|anade|reserva|reservar|reservame)\b",
            text,
        ):
            return "appointments"
        if re.search(r"\b(my next|mi proxima|mis proximas)\b", text) and not re.search(
            r"\b(with|con|de|for)\b", text
        ):
            return "my_next"
        return (
            "recent"
            if re.search(
                r"recent|previous|last|past|reciente|anterior|ultima|pasada", text
            )
            else "next"
        )
    return None


def date_in(text, practice):
    text = normalized(text)
    match = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", text)
    if match:
        try:
            return datetime.strptime(match[1], "%Y-%m-%d").date()
        except ValueError:
            return None
    today = timezone.localdate(timezone=ZoneInfo(practice.time_zone))
    if re.search(r"\b(tomorrow|manana)\b", text):
        return today + timedelta(days=1)
    if re.search(r"\b(today|hoy)\b", text):
        return today
    return None


def times_in(text):
    # Explicit clock times, never bare numbers (fees/counts/dates aren't times).
    matches = re.findall(
        r"\b(\d{1,2})(?::([0-5]\d))\s*(am|pm)?\b|\b(\d{1,2})\s*(am|pm)\b",
        normalized(text),
    )
    result = []
    for hour, minute, suffix, short_hour, short_suffix in matches:
        hour, suffix = int(hour or short_hour), suffix or short_suffix
        if suffix:
            if not 1 <= hour <= 12:
                continue
            hour = hour % 12 + (12 if suffix == "pm" else 0)
        if 0 <= hour <= 23:
            result.append(f"{hour:02}:{int(minute or 0):02}")
    return result


def fee_in(text, bare=False):
    # Reject ambiguous separators/precision instead of silently truncating money.
    number = r"(\d+(?:\.\d{1,2})?)(?![\w.,])"
    if bare:
        match = re.fullmatch(
            r"\s*(?:USD\s*|\$\s*)?" + number + r"\s*(?:USD)?\s*", text, re.I
        )
        return match[1] if match else None
    matches = re.findall(r"(?:\$\s*|USD\s*)" + number, text, re.I)
    return matches[0] if len(matches) == 1 else None


def selections(request, practice):
    return (
        ClientQuestionForm(practice=practice, user=request.user)
        .fields["client"]
        .queryset
    )


def respond(request, message, token="", choice="", request_id=""):
    practice = require_access(request.user)
    message = message.strip()
    if len(message) > 1200 or len(token) > 16000 or len(choice) > 80:
        raise ValidationError(ui_text("Please keep your request under 1,200 characters."))
    if normalized(message) in {
        "cancel",
        "cancelar",
        "start over",
        "new chat",
        "reiniciar",
    }:
        return {"text": "Ready for a new request. " + HELP, "state": ""}
    state = unpack(request, practice, token) if token else None
    from .product_help import help_reply

    guidance = help_reply(normalized(message), request.user, practice, choice)
    if guidance is not None:
        return {**guidance, "state": token if state else ""}
    if not state:
        intent = detect(message)
        if not intent:
            return {"text": HELP, "state": ""}
        try:
            identifier = str(UUID(request_id))
        except (ValueError, TypeError, AttributeError):
            identifier = str(uuid4())
        state = {"intent": intent, "data": {}, "request_id": identifier}
    intent, data = state["intent"], state["data"]
    if intent == "form" and re.search(
        r"\b(symptom|symptoms|diagnosis|depression|trauma|clinical|phq|gad|consent|sintomas|diagnostico|depresion|clinico|consentimiento)\b",
        normalized(message),
    ):
        return {
            "text": "I can prepare nonclinical welcome, practice-preference or session-feedback drafts. Clinical assessments and consent documents need your existing reviewed templates; I won’t generate those here.",
            "state": "",
        }
    if intent in TOOLS:
        require_access(request.user, intent, write=True)
    elif intent in QUESTIONS:
        if not has_practice_permission(request.user, QUESTIONS[intent][1], "view"):
            raise PermissionDenied
    elif intent == "my_next":
        if not (
            has_practice_permission(request.user, "appointments", "view")
            and has_practice_permission(request.user, "clients", "view")
        ):
            raise PermissionDenied
    else:
        raise ValidationError(ui_text("Please start a new request."))

    if intent == "my_next":
        session = (
            Appointment.objects.filter(
                practice=practice,
                therapist__user=request.user,
                status="scheduled",
                ends_at__gt=timezone.now(),
            )
            .select_related("client")
            .order_by("starts_at")
            .first()
        )
        log_audit_event(
            request,
            AuditLog.Action.VIEW,
            "practices.Practice",
            practice.pk,
            practice=practice,
            metadata={"source": "practice_ai_chat", "question": "my_next"},
        )
        rows = (
            [
                {
                    "label": str(session.client),
                    "value": timezone.localtime(session.starts_at).strftime(
                        "%b %d, %Y · %H:%M"
                    )
                    + " · "
                    + session.get_appointment_type_display(),
                    "url": reverse("appointments:edit", args=[session.pk])
                    if has_practice_permission(request.user, "appointments", "edit")
                    else reverse("appointments:list"),
                }
            ]
            if session
            else []
        )
        return {
            "text": f"Your next appointment ({practice.time_zone}).",
            "rows": rows,
            "empty": not rows,
            "state": "",
        }

    def ask(field, text, options=None):
        state["awaiting"] = field
        state["choices"] = [str(option["value"]) for option in (options or [])]
        return {
            "text": text,
            "state": pack(request, practice, state),
            "choices": options or [],
        }

    awaiting = state.pop("awaiting", None)
    allowed_choices = state.pop("choices", [])
    if choice:
        if not awaiting or choice not in allowed_choices:
            raise ValidationError(
                ui_text("That selection is unavailable. Please start a new request.")
            )
        data[awaiting] = choice
    elif awaiting in {"count", "duration"} and re.fullmatch(r"\d{1,3}", message):
        data[awaiting] = int(message)

    # Keep explicit selections across clarifying turns without retaining the raw prompt.
    day, times = date_in(message, practice), times_in(message)
    if intent == "appointments":
        if day:
            data["day"] = day.isoformat()
        if times:
            data["time"] = times[0]
        duration = re.search(
            r"\b(\d+)\s*(?:min|minutes|minutos)\b", normalized(message)
        )
        count = re.search(
            r"\b(\d+)\s*(?:weekly sessions|weeks|sesiones semanales|semanas)\b",
            normalized(message),
        )
        if duration:
            data["duration"] = int(duration[1])
        elif len(times) == 2:
            minutes = [int(value[:2]) * 60 + int(value[3:]) for value in times]
            data["duration"] = minutes[1] - minutes[0]
        if count:
            data["count"] = int(count[1])
        if re.search(
            r"\b(video|telehealth|virtual|videollamada|online)\b", normalized(message)
        ):
            data["format"] = "video"
        elif re.search(r"\b(phone|telefono)\b", normalized(message)):
            data["format"] = "phone"
    if intent == "invoice" and "amount" not in data:
        amount = fee_in(message, bare=awaiting == "amount")
        if amount:
            data["amount"] = amount

    # Client lookup only touches authorized records and requires a unique match.
    if intent in QUESTIONS or intent in {"appointments", "invoice"}:
        clients = selections(request, practice)
        if intent == "appointments":
            clients = clients.filter(status="active")
        if not clients.exists():
            return {
                "text": "I couldn’t find any eligible clients with your current permissions. Add or review clients in the client directory first.",
                "state": "",
            }
        if "client" not in data:
            text = " " + re.sub(r"[^\w]+", " ", normalized(message)) + " "
            full_matches, first_matches = [], []
            for client in clients.iterator():
                full = normalized(str(client))
                words = re.sub(r"[^\w]+", " ", full).strip()
                first = normalized(client.first_name)
                if f" {words} " in text:
                    full_matches.append(client)
                elif len(first) >= 3 and f" {first} " in text:
                    first_matches.append(client)
            matches = full_matches or first_matches
            if len(matches) == 1:
                data["client"] = str(matches[0].pk)
            else:
                return ask(
                    "client",
                    "Which client do you mean? Type their full name or choose below.",
                    [
                        {"label": str(c), "value": str(c.pk)}
                        for c in (matches or list(clients[:8]))[:8]
                    ],
                )
        client = clients.filter(pk=data["client"]).first()
        if not client:
            raise PermissionDenied
        if intent in QUESTIONS:
            result = answer(practice, request.user, client, intent)
            log_audit_event(
                request,
                AuditLog.Action.VIEW,
                "clients.Client",
                client.pk,
                practice=practice,
                metadata={"source": "practice_ai_chat", "question": intent},
            )
            return {
                "text": f"{result['client_name']} — {result['title']} ({result['zone']}).",
                "rows": result["rows"],
                "empty": not result["rows"],
                "state": "",
            }

    if intent == "task":
        if "title" not in data:
            title = (
                message
                if awaiting == "title"
                else re.sub(
                    r"^.*?\b(?:task|tarea)\b\s*(?:to\s+|para\s+|called\s+|:)?|^\s*(?:remind me to|recuerdame)\s+",
                    "",
                    message,
                    count=1,
                    flags=re.I,
                ).strip()
            )
            if not title or normalized(title) in {
                "create a task",
                "crea una tarea",
                "task",
                "tarea",
            }:
                return ask("title", "What should the task say?")
            data["title"] = title
            if day:
                data["due_date"] = day.isoformat()
    elif intent == "form":
        data["topic"] = (
            "session_feedback"
            if re.search(r"feedback|opinion", normalized(message))
            else "practice_preferences"
            if re.search(r"preference|preferencia", normalized(message))
            else "welcome"
        )
    elif intent == "appointments":
        blank = ActionRequestForm(tool=intent, practice=practice, user=request.user)
        therapists = blank.fields["therapist"].queryset
        if "therapist" not in data:
            available_therapists = list(therapists)
            if not available_therapists:
                return {
                    "text": "Please configure an active clinician in your practice before preparing a session.",
                    "state": "",
                }
            matched = [
                t
                for t in available_therapists
                if normalized(t.user.get_full_name() or t.user.username)
                in normalized(message)
            ]
            if len(available_therapists) == 1 or len(matched) == 1:
                data["therapist"] = str((matched or available_therapists)[0].pk)
            else:
                return ask(
                    "therapist",
                    "Which clinician should lead the session?",
                    [{"label": str(t), "value": str(t.pk)} for t in therapists[:8]],
                )
        if day:
            data["day"] = day.isoformat()
        if times:
            data["time"] = times[0]
        if "day" not in data or "time" not in data:
            return ask(
                "when",
                "When should it start? Use ‘tomorrow at 10:00’ or ‘2026-12-10 14:30’. Times use "
                + practice.time_zone
                + ".",
            )
        data["starts_at"] = data["day"] + "T" + data["time"]
        duration = re.search(
            r"\b(\d{2,3})\s*(?:min|minutes|minutos)\b", normalized(message)
        )
        count = re.search(
            r"\b(\d)\s*(?:weekly sessions|weeks|sesiones semanales|semanas)\b",
            normalized(message),
        )
        data.setdefault("duration", int(duration[1]) if duration else 50)
        data.setdefault("count", int(count[1]) if count else 1)
        data.setdefault(
            "format", "video" if "video" in normalized(message) else "in_person"
        )
    elif intent == "invoice":
        if "appointment" not in data:
            sessions = (
                ActionRequestForm(tool=intent, practice=practice, user=request.user)
                .fields["appointment"]
                .queryset.filter(client=client)
                .order_by("-starts_at")
            )
            if not sessions.exists():
                return {
                    "text": "I couldn’t find an eligible past self-pay session for this client. Please review their sessions in Billing.",
                    "state": "",
                }
            return ask(
                "appointment",
                "Which past session is this draft invoice for?",
                [
                    {
                        "label": timezone.localtime(s.starts_at).strftime(
                            "%b %d, %Y · %H:%M"
                        ),
                        "value": str(s.pk),
                    }
                    for s in sessions[:8]
                ],
            )
        if "amount" not in data:
            amount = fee_in(message, bare=awaiting == "amount")
            if not amount:
                return ask(
                    "amount",
                    "What amount in USD? For example, 120.00. This will only create a draft; no charge or email.",
                )
            data["amount"] = amount
    elif intent == "availability":
        if re.search(
            r"unavailable|out of office|block|no disponible|ausente",
            normalized(message),
        ):
            return {
                "text": "I can add available hours, but not block time through this chat yet. Use Out of office in Calendar for that.",
                "state": "",
            }
        if day:
            data["date"] = day.isoformat()
        if len(times) == 2:
            data["starts_at"], data["ends_at"] = times
        if "date" not in data or "starts_at" not in data:
            return ask(
                "hours",
                "Which date and hours should be available? For example: ‘2026-12-10 09:00–17:00’. Times use "
                + practice.time_zone
                + ".",
            )

    form = ActionRequestForm(
        {**data, "request_id": state["request_id"]},
        tool=intent,
        practice=practice,
        user=request.user,
    )
    if not form.is_valid():
        # Field errors contain no submitted values; retain local selections for correction.
        if intent == "appointments":
            for field, prompt in (
                ("count", "How many weekly sessions? Choose a number from 1 to 8."),
                (
                    "duration",
                    "How long should each session last? Choose 15 to 180 minutes.",
                ),
            ):
                if field in form.errors:
                    data.pop(field, None)
                    return ask(field, prompt)
            data.pop("day", None)
            data.pop("time", None)
            return ask(
                "when",
                "Please choose a valid future start date and time, such as ‘2026-12-10 14:30’.",
            )
        if intent == "task":
            data.pop("title", None)
            return ask(
                "title", "Please give the task a title of 160 characters or fewer."
            )
        if intent == "invoice":
            data.pop("amount", None)
            return ask(
                "amount",
                "Please enter a valid nonnegative amount in USD, such as 120.00.",
            )
        return {
            "text": "Those details aren’t valid for this action. Please start a new request with a future date and valid hours.",
            "state": "",
        }
    plan = generate(request, intent, form)
    objects_for(plan, request.user)  # Validate conflicts before offering confirmation.
    return {
        "text": "Here’s my proposal. Nothing has been saved yet. Review it before confirming."
        + (
            f" Times use {practice.time_zone}."
            if intent in {"appointments", "availability"}
            else ""
        ),
        "state": "",
        "plan": str(plan.pk),
        "preview_url": reverse("practice_ai:review", args=[plan.pk]),
        "preview": preview(plan, request.user),
    }


def preview(plan, user):
    rows = []
    for obj in objects_for(plan, user):
        if plan.tool == "task":
            rows.append(
                {
                    "label": "Task assigned to you",
                    "value": obj.title
                    + (f" · Due {obj.due_date}" if obj.due_date else ""),
                }
            )
        elif plan.tool == "form":
            rows.extend(
                {"label": f"Question {i}", "value": q}
                for i, q in enumerate(obj.questions, 1)
            )
        elif plan.tool == "appointments":
            rows.append(
                {
                    "label": str(obj.client),
                    "value": timezone.localtime(obj.starts_at).strftime(
                        "%Y-%m-%d %H:%M"
                    )
                    + "–"
                    + timezone.localtime(obj.ends_at).strftime("%H:%M")
                    + f" · {obj.therapist} · {obj.get_appointment_type_display()} · Reminders off",
                }
            )
        elif plan.tool == "invoice":
            rows.append(
                {
                    "label": str(obj.client),
                    "value": timezone.localtime(obj.appointment.starts_at).strftime(
                        "%Y-%m-%d %H:%M"
                    )
                    + f" · ${obj.amount:.2f} USD · Draft only",
                }
            )
        else:
            rows.append(
                {
                    "label": str(obj.date),
                    "value": f"Available {obj.starts_at}–{obj.ends_at}",
                }
            )
    return rows
