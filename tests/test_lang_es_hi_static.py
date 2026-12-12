"""Static checks for Spanish/Hindi in the page scripts (docs/handoff/lang-es-hi.md items 3-6)."""
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "static"


def src(name: str) -> str:
    return (STATIC / name).read_text(encoding="utf-8")


def test_login_keeps_es_hi_ui_lang():
    assert '["zh", "es", "hi"].includes(s.uiLang) ? s.uiLang : "en"' in src("login.js")


def test_clock_es_hi_lang_and_locales():
    s = src("clock.js")
    assert '["zh", "es", "hi"].includes(l) ? l : "en"' in s
    assert '"hi-IN"' in s and '"es-ES"' in s


def test_app_wake_line_pairs_es_hi_with_english():
    assert 'part(lang === "en" ? "zh" : "en")' in src("app.js")


def test_panel_tab_second_language_is_english_for_es_hi():
    assert 'other = L === "en" ? "zh" : "en"' in src("panel.js")


def test_sections_es_hi():
    s = src("sections.js")
    assert '["zh", "es", "hi"].includes(l) ? l : "en"' in s
    assert 'function otherLang(l) { return l === "en" ? "zh" : "en"; }' in s
    assert '(l === "es" || l === "hi" ? l : "en")' in s   # html lang attribute
    assert '"zh" ? "en" : "zh"' not in s                  # no en/zh-only pairing left
    assert "s[lang] || s.en" in s
