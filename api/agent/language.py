"""Tell Spanish from English in a short message, so the agent can be told which language to answer in.

v0 only asked for it in the system prompt and answered 7 of 20 English questions in Spanish, so the agent now
repeats the instruction in code next to the user's message. Common-word counts are enough for these two languages.
"""

import re

SPANISH_WORDS = {"el", "la", "los", "las", "que", "qué", "para", "con", "una", "del", "por", "es", "está", "su", "al",
                 "y", "si", "cuánto", "cuántos", "cuál", "cómo", "de", "en", "sube", "baja", "precio"}
ENGLISH_WORDS = {"the", "of", "and", "to", "is", "for", "with", "are", "that", "this", "it", "can", "be", "what",
                 "how", "which", "if", "much", "many", "rises", "price", "in", "does"}
NAMES = {"es": "Spanish", "en": "English"}


def detect(text: str) -> str | None:
    """'es', 'en', or None when the text gives no clue (e.g. just a product name)."""
    if "¿" in text or "¡" in text:
        return "es"
    words = re.findall(r"[a-záéíóúüñ]+", text.lower())
    es = sum(w in SPANISH_WORDS for w in words)
    en = sum(w in ENGLISH_WORDS for w in words)
    if es == en:
        return None
    return "es" if es > en else "en"
