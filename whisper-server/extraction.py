"""
Structured field extraction from a chunk transcript.

THE ONE RULE THAT MATTERS HERE
──────────────────────────────
Extract only what was explicitly said. Return null for everything else.

This output lands on a legal document. A hallucinated respondent name in a
blotter entry is the worst failure this system can produce - worse than
extracting nothing at all, because "nothing" is visibly incomplete and gets
corrected, while a plausible invented name may well be believed. The prompts
below are written to make refusal the easy path, and the resident confirms
every value before it is submitted regardless.

Chunk 1 carries a wide schema because a narrative may contain any of the
fields. Chunks 2 and 3 are deliberately narrow: fewer target fields means
less opportunity for a small model to put an answer in the wrong slot.
"""

from typing import Any

from llm import generate_json, LlmUnavailable

SYSTEM = """You extract structured fields from barangay incident reports spoken in Taglish (mixed Tagalog and English) by residents of the Philippines.

ABSOLUTE RULES:
1. Only extract information that is EXPLICITLY stated in the transcript.
2. If something is not stated, return null for that field. Never guess, infer, or invent.
3. Never translate names. Copy them exactly as spoken, including nicknames like "Mang Rudy" or "Aling Nena".
4. Copy time and place expressions in the resident's own words ("kagabi mga alas-onse", "sa tapat ng bahay namin"). Do not convert them to formal dates or addresses.
5. Return only the JSON object. No explanation."""


def _field(description: str) -> dict[str, Any]:
    # Every field is nullable at the schema level, not just by convention -
    # so "I found nothing" is always a structurally valid answer and the
    # model is never cornered into inventing something to satisfy the type.
    return {"type": ["string", "null"], "description": description}


WIDE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "incidentAt": _field("When the incident happened, in the speaker's own words."),
        "location": _field("Where the incident happened, in the speaker's own words."),
        "respondentName": _field("Name of the person being complained about."),
        "witnesses": _field("Names of any witnesses mentioned."),
        "evidence": _field("Any photos, video, receipts, or other evidence mentioned."),
        "incidentCategory": {
            "type": ["string", "null"],
            "enum": [
                "theft",
                "physical_abuse",
                "noise",
                "property_damage",
                "threats_harassment",
                "others",
                None,
            ],
            "description": "Best-fitting category, or null if unclear.",
        },
    },
    "required": [
        "incidentAt",
        "location",
        "respondentName",
        "witnesses",
        "evidence",
        "incidentCategory",
    ],
}

WHEN_WHERE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "incidentAt": _field("When the incident happened, in the speaker's own words."),
        "location": _field("Where the incident happened, in the speaker's own words."),
    },
    "required": ["incidentAt", "location"],
}

WHO_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "respondentName": _field("Name of the person being complained about."),
        "witnesses": _field("Names of any witnesses mentioned."),
    },
    "required": ["respondentName", "witnesses"],
}

CHUNK_SCHEMAS = {
    "ano": WIDE_SCHEMA,
    "kailanSaan": WHEN_WHERE_SCHEMA,
    "sino": WHO_SCHEMA,
}

# Few-shot examples written in real Taglish rather than English, because the
# code-switching pattern itself is part of what the model has to handle -
# an English example would demonstrate the task but not the language.
CHUNK_EXAMPLES = {
    "ano": """Example transcript:
"Kagabi po mga alas-onse ng gabi, yung kapitbahay namin si Mang Rudy nag-videoke ng sobrang lakas. Pangatlong beses na po ito ngayong buwan. May video po ako sa cellphone. Nakita rin po ni Aling Nena."

Example output:
{"incidentAt": "Kagabi mga alas-onse ng gabi", "location": null, "respondentName": "Mang Rudy", "witnesses": "Aling Nena", "evidence": "May video sa cellphone", "incidentCategory": "noise"}""",
    "kailanSaan": """Example transcript:
"Nangyari po yun kahapon ng hapon, doon sa tapat ng basketball court sa Purok 3."

Example output:
{"incidentAt": "Kahapon ng hapon", "location": "Tapat ng basketball court sa Purok 3"}""",
    "sino": """Example transcript:
"Si Mang Rudy po yung sinusumbong ko. Wala po akong ibang saksi."

Example output:
{"respondentName": "Mang Rudy", "witnesses": null}""",
}


def extract(transcript: str, chunk: str) -> dict[str, Any]:
    """
    Returns the extracted fields for one chunk.

    Raises LlmUnavailable so the caller can decide - the HTTP layer turns
    that into an empty result rather than an error status, because the
    mobile app treats "nothing extracted" and "extractor down" identically
    on purpose: both mean the next chunk falls back to a recording.
    """
    schema = CHUNK_SCHEMAS.get(chunk)
    if schema is None:
        raise LlmUnavailable(f"Unknown chunk: {chunk}")

    example = CHUNK_EXAMPLES.get(chunk, "")
    prompt = f"""{example}

Now extract from this transcript. Remember: null for anything not explicitly stated.

Transcript:
"{transcript.strip()}"
"""

    result = generate_json(SYSTEM, prompt, schema)

    # Defensive normalization. Constrained decoding guarantees the shape, but
    # not that the model didn't emit the literal string "null" or an empty
    # string where it meant nothing - both must become a real null so the
    # app's "did we find this?" check stays a simple truthiness test.
    cleaned: dict[str, Any] = {}
    for key in schema["properties"]:
        value = result.get(key)
        if isinstance(value, str):
            value = value.strip()
            if not value or value.lower() in {"null", "none", "wala", "n/a"}:
                value = None
        cleaned[key] = value
    return cleaned
