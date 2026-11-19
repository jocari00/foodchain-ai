"""OFF taxonomy names → (kind, id, lang, name) rows for en/es, with the fallback rule (#81)."""

import off_taxonomy


def test_both_languages_and_fallback_never_raw_text():
    taxonomy = {
        "en:sugar": {"name": {"en": "sugar", "es": "azúcar", "fr": "sucre"}},
        "en:hazelnut": {"name": {"en": "hazelnut", "fr": "noisette"}},       # no Spanish
        "es:turron": {"name": {"es": "turrón"}},                              # no English
        "fr:only-french": {"name": {"fr": "uniquement"}},                     # neither: left out
        "en:blank": {"name": {"en": "  ", "es": ""}},                         # empty names: left out
    }
    rows = {(r["id"], r["lang"]): (r["name"], r["is_fallback"]) for r in off_taxonomy.names("ingredient", taxonomy)}
    assert rows[("en:sugar", "es")] == ("azúcar", False)
    assert rows[("en:hazelnut", "es")] == ("hazelnut", True)
    assert rows[("es:turron", "en")] == ("turrón", True)
    assert not any(i in ("fr:only-french", "en:blank") for i, _ in rows)
    assert len(rows) == 6
