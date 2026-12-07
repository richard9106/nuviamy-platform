"""The only model boundary: enum-only instructions, no user text or record IDs."""
from django.utils.translation import gettext_lazy as ui_text

import json
import boto3
from botocore.config import Config
from django.core.exceptions import ValidationError
from .access import TOOLS

TOPICS = {"welcome", "practice_preferences", "session_feedback"}
MODEL = "amazon.nova-micro-v1:0"


def prepare(tool, topic="welcome"):
    if tool not in TOOLS or topic not in TOPICS:
        raise ValidationError(ui_text("Unsupported assistant request."))
    # Never accept arbitrary instructions, names, URLs, dates, records or tool outputs.
    instruction = {"operation": tool}
    if tool == "form":
        instruction["topic"] = topic
    schema = {"type": "object", "properties": {}, "required": []}
    if tool == "form":
        schema = {
            "type": "object",
            "properties": {"questions": {"type": "array", "items": {"type": "string"}}},
            "required": ["questions"],
        }
    client = boto3.client(
        "bedrock-runtime",
        region_name="us-east-1",
        config=Config(
            connect_timeout=3, read_timeout=20, retries={"total_max_attempts": 1}
        ),
    )
    response = client.converse(
        modelId=MODEL,
        system=[
            {
                "text": "You prepare administrative actions for therapy practices. Call only the requested tool. "
                "For form templates, suggest 3 to 6 short, optional, nonclinical questions in English. "
                "Never ask about symptoms, diagnosis, emergencies, insurance, identity, payment cards, or consent. "
                "No HTML, links, scoring, legal or clinical advice. Do not invent personal data."
            }
        ],
        messages=[{"role": "user", "content": [{"text": json.dumps(instruction)}]}],
        toolConfig={
            "tools": [
                {
                    "toolSpec": {
                        "name": tool,
                        "description": TOOLS[tool][0],
                        "inputSchema": {"json": schema},
                    }
                }
            ],
            "toolChoice": {"tool": {"name": tool}},
        },
        inferenceConfig={"maxTokens": 1000, "temperature": 0},
    )
    content = response.get("output", {}).get("message", {}).get("content", [])
    calls = [block["toolUse"] for block in content if "toolUse" in block]
    if not calls or any(call.get("name") != tool for call in calls):
        raise ValidationError(
            ui_text("The assistant could not prepare a safe proposal. Try again.")
        )
    # Nova can repeat an identical forced tool call. Treat repetitions as one
    # proposal, never multiple actions; reject any conflicting or unsafe input.
    proposals = [validate_proposal(tool, call.get("input")) for call in calls]
    proposal = proposals[0]
    if any(item != proposal for item in proposals[1:]):
        raise ValidationError(
            ui_text("The assistant returned conflicting proposals. Try again.")
        )
    usage = response.get("usage", {})
    return (
        proposal,
        max(0, int(usage.get("inputTokens", 0))),
        max(0, int(usage.get("outputTokens", 0))),
    )


def validate_proposal(tool, proposal):
    if not isinstance(proposal, dict):
        raise ValidationError(ui_text("Invalid proposal."))
    if tool != "form":
        if proposal:
            raise ValidationError(ui_text("The assistant changed a protected field."))
        return {}
    if (
        set(proposal) != {"questions"}
        or not isinstance(proposal["questions"], list)
        or not 3 <= len(proposal["questions"]) <= 6
    ):
        raise ValidationError(ui_text("Invalid form proposal."))
    for question in proposal["questions"]:
        if (
            not isinstance(question, str)
            or not 5 <= len(question.strip()) <= 180
            or any(c in question for c in "<>")
            or "http" in question.lower()
        ):
            raise ValidationError(ui_text("Invalid form question."))
    return {"questions": [q.strip() for q in proposal["questions"]]}
