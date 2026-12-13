"""
The receiving officer's triage brief.

WHAT PROBLEM THIS SOLVES
────────────────────────
Chapter 1 cites this directly as a documented gap in the current paper
process (Bowles, 2023): incident reports are "long, unstructured narratives
with key details such as the people involved, the location, and the time
buried within the text, making it hard for officers to quickly find and use
that information."

Digitizing a wall of text into a wall of text would not fix that. The brief
gives the desk officer a scannable digest; the raw statement stays directly
underneath it, unchanged.

WHAT THIS IS NOT
────────────────
It is not the record. The complainant's own verbatim statement is the
legally authoritative layer and is stored separately, untouched. The brief is
a cover sheet: labelled AI-generated in the UI, never printed on the document
the complainant signs, and never a substitute for reading the statement.

SIGNALS, NOT SEVERITY
─────────────────────
The model reports what was mentioned. It does not rank urgency. An automated
"low priority" on a case that turns out to be dangerous is a serious failure
mode, and it is entirely avoidable by simply not asking the model to make
that call. Flags state facts ("nabanggit ang pisikal na pananakit"); the
officer decides what they mean.
"""

from datetime import datetime, timezone
from typing import Any

from llm import generate_json, model_id

SYSTEM = """You write short triage summaries for barangay desk officers in the Philippines, based on incident reports filed by residents.

Write in Taglish, the way a barangay officer would speak to a colleague. Be brief and factual.

ABSOLUTE RULES:
1. Summarize ONLY what the report actually says. Never add details, motives, or conclusions that are not there.
2. Do NOT judge severity, urgency, or priority. Do not use words like "urgent", "minor", "serious", or "critical". The officer decides that, not you.
3. For signalFlags, state only what was explicitly mentioned, phrased as an observation ("Nabanggit ang pisikal na pananakit"). If nothing notable was mentioned, return an empty list.
4. For completenessFlags, note only genuinely missing or vague details that the officer would need to ask about.
5. Return only the JSON object."""

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "brief": {
            "type": "string",
            "description": "2-3 short sentences in Taglish summarizing what happened.",
        },
        "completenessFlags": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Missing or vague details the officer should ask about.",
        },
        "signalFlags": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Factual observations about what was mentioned. Never a severity judgment.",
        },
        "requestedActions": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Actions the resident explicitly asked for.",
        },
    },
    "required": ["brief", "completenessFlags", "signalFlags", "requestedActions"],
}

EXAMPLE = """Example report:
Salaysay: "Kagabi po mga alas-onse, nag-videoke nang sobrang lakas si Mang Rudy na kapitbahay namin. Pangatlong beses na po ngayong buwan. Nakiusap na po ako pero hindi pinansin. May video po ako."
Uri ng blotter: Summons
Kategorya: Ingay
CCTV: Oo

Example output:
{"brief": "Reklamo tungkol sa malakas na videoke ng kapitbahay. Pangatlong beses na ngayong buwan at hindi pinansin ang naunang pakiusap. Humiling ng summons.", "completenessFlags": ["Walang eksaktong address ng pinangyarihan"], "signalFlags": ["Nabanggit na paulit-ulit na ang insidente", "May video na ebidensya ang nagreklamo"], "requestedActions": ["Summons sa kabilang partido", "CCTV review"]}"""


def _line(label: str, value: str | None) -> str:
    value = (value or "").strip()
    return f"{label}: {value}\n" if value else ""


def summarize(narrative: str, structured: dict[str, str]) -> dict[str, Any]:
    """Builds and returns the brief. Raises LlmUnavailable on failure, which
    the HTTP layer turns into a null brief - the report still files."""
    report = (
        _line("Salaysay", narrative)
        + _line("Kailan", structured.get("incidentAt"))
        + _line("Saan", structured.get("location"))
        + _line("Sinusumbong", structured.get("respondentName"))
        + _line("Mga saksi", structured.get("witnesses"))
        + _line("Ebidensya", structured.get("evidence"))
        + _line("Uri ng blotter", structured.get("blotterType"))
        + _line("Kategorya", structured.get("incidentCategory"))
        + _line("CCTV", structured.get("requestCctv"))
    )

    prompt = f"""{EXAMPLE}

Now summarize this report for the desk officer.

{report}"""

    result = generate_json(SYSTEM, prompt, SCHEMA)

    def _strings(key: str) -> list[str]:
        raw = result.get(key) or []
        if not isinstance(raw, list):
            return []
        return [str(x).strip() for x in raw if str(x).strip()]

    return {
        "text": str(result.get("brief", "")).strip(),
        "completenessFlags": _strings("completenessFlags"),
        "signalFlags": _strings("signalFlags"),
        "requestedActions": _strings("requestedActions"),
        # Recorded so an audit can later tell which model wrote a given
        # brief, even after the deployed model has been changed or upgraded.
        "generatedBy": model_id(),
        "generatedAt": datetime.now(timezone.utc).isoformat(),
    }
