"""Reviewed app guidance, not model-generated policy or legal advice.

Keep steps aligned with clients/form.html, intake/template_form.html,
clients/share_forms.html and accounts/standard_agreements.html. Legal links
always point at live authoritative documents, never a copied agreement.
"""

import re

from django.urls import reverse
from apps.accounts.access import has_practice_permission
from apps.billing.access import subscription_access


ARTICLES = {
    "clients": {
        "en": (
            "Create a client",
            "1. Open Clients and choose New client.\n2. Enter the profile and contact details, assign the appropriate therapist and complete insurance details if applicable.\n3. Review the details and save. You can reopen the client profile to edit them.\nCreating a record is separate from sharing forms or inviting the client to the portal.",
        ),
        "es": (
            "Crear un cliente",
            "1. Abre Clients y pulsa New client.\n2. Completa el perfil y los datos de contacto, asigna el terapeuta correspondiente y añade el seguro si procede.\n3. Revisa los datos y guarda. Después puedes editarlos desde la ficha del cliente.\nCrear la ficha es un paso distinto de compartir formularios o invitar al portal.",
        ),
        "links": ("client_create", "clients"),
    },
    "forms": {
        "en": (
            "Create a form template",
            "1. Open Client forms and choose New template.\n2. Name the template, add pages and give each page a title.\n3. Add questions: short or long text, single choice, multiple choice, dropdown or yes/no. Configure answer options, help text and whether each question is required.\n4. Review the template and its availability, then save. Assigning it to a client is a separate step.\nLater template edits apply to future assignments; already assigned forms keep their original content.",
        ),
        "es": (
            "Crear una plantilla de formulario",
            "1. Abre Client forms y pulsa New template.\n2. Pon un nombre a la plantilla, añade páginas y asigna un título a cada una.\n3. Añade preguntas de texto corto o largo, selección única, selección múltiple, desplegable o sí/no. Configura las opciones, el texto de ayuda y si la respuesta es obligatoria.\n4. Revisa la plantilla y su disponibilidad antes de guardar. Asignarla a un cliente es otro paso.\nLos cambios posteriores se aplican a futuras asignaciones; los formularios ya asignados conservan su contenido original.",
        ),
        "links": ("template_create", "forms"),
    },
    "sharing": {
        "en": (
            "Share or assign forms",
            "From Client forms, choose Assign form and select the client and an available template. The client can complete the assignment in their portal.\nFor the guided sharing flow, open the client profile and use Share forms: select templates, review the recipient and portal invitation/notification options, then review and confirm the send.\nAssignment, a portal invitation and email notification are separate choices. Check the recipient before sending.",
        ),
        "es": (
            "Compartir o asignar formularios",
            "En Client forms, pulsa Assign form y selecciona el cliente y una plantilla disponible. El cliente podrá completar la asignación en su portal.\nPara el envío guiado, abre la ficha del cliente y usa Share forms: selecciona las plantillas, revisa el destinatario y las opciones de invitación al portal y notificación; después revisa y confirma el envío.\nLa asignación, la invitación al portal y el aviso por correo son decisiones distintas. Comprueba el destinatario antes de enviar.",
        ),
        "links": ("forms", "clients"),
    },
    "appointments": {
        "en": (
            "Schedule a session",
            "1. Open Appointments and choose New appointment, or select a time on the calendar.\n2. In the Appointment tab, search for and select the client.\n3. Review the clinician, date, start/end time, session format and recurrence if needed, then save.\nThe other editor tabs cover Event, Out of office and Availability. This help message does not create or move a session.",
        ),
        "es": (
            "Programar una sesión",
            "1. Abre Appointments y pulsa New appointment, o selecciona una hora en el calendario.\n2. En la pestaña Appointment, busca y selecciona al cliente.\n3. Revisa el profesional, la fecha, la hora de inicio y fin, la modalidad y la repetición si procede; después guarda.\nLas otras pestañas del editor son Event, Out of office y Availability. Esta explicación no crea ni mueve ninguna cita.",
        ),
        "links": ("appointment_create", "appointments"),
    },
    "billing": {
        "en": (
            "Create and review an invoice",
            "Open Billing and choose New invoice. Select the client and relevant session, enter the billing details and review the amounts before saving.\nA draft invoice is not a payment and does not mean it has been sent or paid. Review the invoice status before publishing or sharing it.\nThe assistant can prepare a draft for an eligible past self-pay session; it does not charge a card or send the invoice for you.",
        ),
        "es": (
            "Crear y revisar una factura",
            "Abre Billing y pulsa New invoice. Selecciona el cliente y la sesión correspondiente, completa los datos de facturación y revisa los importes antes de guardar.\nUna factura en borrador no es un cobro y no significa que se haya enviado o pagado. Comprueba su estado antes de publicarla o compartirla.\nEl asistente puede preparar un borrador para una sesión pasada elegible de pago particular; no cobra una tarjeta ni envía la factura por ti.",
        ),
        "links": ("invoice_create", "billing"),
    },
    "privacy": {
        "en": (
            "Privacy notice",
            "The current NuviaMy Privacy notice explains account and practice data processing, providers, integrations, retention and privacy requests. Open the official notice below for the current text and version.\nIt is NuviaMy’s notice; it does not replace your practice’s patient notice or the applicable processing agreements. Use support for questions about the service, without sending client records, passwords or codes.",
        ),
        "es": (
            "Política de privacidad",
            "El aviso de privacidad vigente de NuviaMy explica el tratamiento de datos de la cuenta y la práctica, los proveedores, las integraciones, la conservación y las solicitudes de privacidad. Abre el documento oficial para consultar su texto y versión actuales.\nEs el aviso de NuviaMy; no sustituye el aviso de tu consulta a sus pacientes ni los acuerdos de tratamiento aplicables. Para dudas sobre el servicio, usa soporte sin enviar expedientes, contraseñas ni códigos.",
        ),
        "links": ("privacy", "terms", "support"),
    },
    "contracts": {
        "en": (
            "Practice agreements and contracts",
            "The practice owner opens Contracts, checks the legal practice and representative details, opens and reviews the documents, and accepts only if authorized and in agreement.\nThe standard set includes the Terms, DPA, Processing Schedule and BAA where applicable, plus acknowledgment of the Privacy notice. The standard agreements cover the trial and subsequent subscription.\nThese are practice/service agreements, not patient consent forms. This answer does not check your acceptance status or determine legal compliance. I cannot accept or sign agreements for you; check the current documents and acceptance record on the Contracts page.",
        ),
        "es": (
            "Contratos y acuerdos de la práctica",
            "El propietario abre Contracts, comprueba los datos legales de la consulta y del representante, abre y revisa los documentos, y acepta únicamente si tiene autorización y está conforme.\nEl conjunto estándar incluye los términos, el DPA, el Processing Schedule y el BAA cuando corresponde, además del reconocimiento del aviso de privacidad. Los acuerdos estándar cubren la prueba y la suscripción posterior.\nSon acuerdos de la práctica y del servicio, no consentimientos de pacientes. Esta respuesta no comprueba tu estado de aceptación ni determina el cumplimiento legal. No puedo aceptar ni firmar por ti; consulta los documentos vigentes y el registro en Contracts.",
        ),
        "links": ("contracts", "terms", "privacy", "support"),
    },
    "support": {
        "en": (
            "Get product support",
            "Open Help Center for product guidance or Contact support to describe the issue. Signed-in practice users can follow their own requests and replies in My support requests.\nInclude the steps you took and a general error description. Do not send client names, clinical records, passwords, authentication codes or card details.",
        ),
        "es": (
            "Pedir ayuda al soporte",
            "Abre Help Center para consultar la ayuda, o Contact support para describir un problema. Los usuarios de la práctica con sesión iniciada pueden seguir sus propias solicitudes y respuestas en My support requests.\nIndica los pasos que seguiste y una descripción general del error. No envíes nombres de clientes, expedientes, contraseñas, códigos de autenticación ni datos de tarjetas.",
        ),
        "links": ("help", "support", "requests"),
    },
}

# Route, English label, Spanish label, resource/action, owner-only.
LINKS = {
    "client_create": (
        "clients:create",
        "New client",
        "Nuevo cliente",
        "clients",
        "create",
        False,
    ),
    "clients": (
        "clients:list",
        "Client directory",
        "Directorio de clientes",
        "clients",
        "view",
        False,
    ),
    "template_create": (
        "intake:template_create",
        "New template",
        "Nueva plantilla",
        "intake",
        "create",
        False,
    ),
    "forms": (
        "intake:list",
        "Client forms",
        "Formularios de clientes",
        "intake",
        "view",
        False,
    ),
    "appointment_create": (
        "appointments:create",
        "New appointment",
        "Nueva cita",
        "appointments",
        "create",
        False,
    ),
    "appointments": (
        "appointments:list",
        "Calendar",
        "Calendario",
        "appointments",
        "view",
        False,
    ),
    "invoice_create": (
        "billing:invoice_create",
        "New invoice",
        "Nueva factura",
        "billing",
        "create",
        False,
    ),
    "billing": ("billing:list", "Billing", "Facturación", "billing", "view", False),
    "privacy": (
        "privacy_policy",
        "Official privacy notice",
        "Aviso oficial de privacidad",
        None,
        None,
        False,
    ),
    "terms": (
        "terms_of_service",
        "Current terms",
        "Términos vigentes",
        None,
        None,
        False,
    ),
    "contracts": (
        "clinical_contracts",
        "Practice contracts",
        "Contratos de la práctica",
        None,
        None,
        True,
    ),
    "help": ("help_center", "Help Center", "Centro de ayuda", None, None, False),
    "support": (
        "support_contact",
        "Contact support",
        "Contactar con soporte",
        None,
        None,
        False,
    ),
    "requests": (
        "support_requests",
        "My support requests",
        "Mis solicitudes de soporte",
        None,
        None,
        False,
    ),
}


def help_reply(text, user, practice, choice=""):
    """`text` is already case/accent-normalized by the local chat router."""
    spanish = bool(
        re.search(
            r"\b(como|donde|que|puedo|ayuda|explica|explicame|crear|cliente|clientes|formulario|formularios|privacidad|contrato|contratos|acuerdo|acuerdos|politica|factura|facturas|cita|citas)\b",
            text,
        )
    )
    lang = "es" if spanish else "en"
    how = bool(
        re.search(
            r"\b(how|where|can i|could i|help|explain|guide|instructions|como|donde|puedo|ayuda|explica|explicame|pasos)\b",
            text,
        )
    )
    how = how and not re.search(r"\b(how many|how much|cuantos?|cuantas?)\b", text)
    topic = choice.removeprefix("help:") if choice.startswith("help:") else None
    if topic not in ARTICLES and topic != "overview":
        topic = None
    if not topic:
        if re.search(r"privacy|privacidad|data protection|proteccion de datos", text):
            topic = "privacy"
        elif re.search(
            r"\b(contracts?|agreements?|contratos?|acuerdos?|baa|dpa|hipaa|gdpr|rgpd)\b",
            text,
        ):
            topic = "contracts"
        elif how and re.search(
            r"share|assign|send.*form|portal.*invit|compart|asign|enviar.*form|invit.*portal",
            text,
        ):
            topic = "sharing"
        elif re.search(
            r"\b(forms?|templates?|questionnaires?|formularios?|plantillas?|cuestionarios?)\b",
            text,
        ) and (
            how
            or re.search(
                r"question types|tipos de preguntas|what (?:is|are).*forms?|que (?:es|son).*formularios?",
                text,
            )
        ):
            topic = "forms"
        elif how and re.search(
            r"\b(appointments?|sessions?|calendar|citas?|sesiones?|calendario)\b", text
        ):
            topic = "appointments"
        elif how and re.search(r"\b(invoices?|billing|facturas?|facturacion)\b", text):
            topic = "billing"
        elif how and re.search(r"\b(tasks?|tareas?)\b", text):
            topic = "overview"
        elif re.search(
            r"\b(?:create|add|register|crear|crea|creame|anadir)\s+(?:(?:a|an|new|un|una|nuevo|nueva)\s+)*(?:client|patient|cliente|paciente)\b",
            text,
        ) or (
            how and re.search(r"\b(clients?|clientes?|patients?|pacientes?)\b", text)
        ):
            topic = "clients"
        elif re.search(r"support|soporte|help center|centro de ayuda", text):
            topic = "support"
        elif re.search(
            r"app help|how.*nuviamy|how.*app|what.*can.*nuviamy|what can you do|como.*nuviamy|como.*app|que puedes hacer|ayuda",
            text,
        ):
            topic = "overview"
        elif how:
            topic = "overview"
    if not topic:
        return None
    if topic == "overview":
        return {
            "text": "Puedo guiarte para usar NuviaMy: crear clientes, preparar o compartir formularios, programar citas, facturar y encontrar los documentos de privacidad y contratos. Elige un tema o escribe tu pregunta. Estas guías no crean registros ni consumen solicitudes de IA."
            if spanish
            else "I can guide you through NuviaMy: creating clients, preparing or sharing forms, scheduling sessions, billing, privacy documents and practice agreements. Choose a topic or type your question. These guides do not create records or use AI requests.",
            "choices": [
                {"label": article[lang][0], "value": "help:" + key}
                for key, article in ARTICLES.items()
            ],
        }
    article = ARTICLES[topic]
    title, body = article[lang]
    rows = []
    writable = subscription_access(practice)["mode"] == "full"
    for key in article["links"]:
        route, en, es, resource, action, owner = LINKS[key]
        if owner and user.nuvia_profile.role != "owner":
            continue
        if resource and (
            not has_practice_permission(user, resource, action)
            or (action in {"create", "edit"} and not writable)
        ):
            continue
        rows.append(
            {
                "label": es if spanish else en,
                "value": "",
                "url": reverse(route),
                "link_label": "Abrir" if spanish else "Open",
            }
        )
    return {"text": title + "\n\n" + body, "rows": rows, "help_topic": topic}
