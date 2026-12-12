"""Static checks for the phone / iPhone work (ui-mobile): script order, safe areas, keyboard, music list, memory caps."""
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "static"


def read(name: str) -> str:
    return (STATIC / name).read_text(encoding="utf-8")


def test_mobile_js_loads_before_app_js():
    html = read("index.html")
    assert "viewport-fit=cover" in html
    assert 0 < html.index("/static/mobile.js") < html.index("/static/app.js")


def test_safe_area_and_keyboard_css():
    css = read("style.css")
    for v in ("safe-area-inset-top", "safe-area-inset-bottom", "safe-area-inset-left", "safe-area-inset-right"):
        assert v in css
    assert ".settings { padding: var(--safe-t)" in css
    assert "body.kb-open .text-form" in css and "var(--kb)" in css
    assert "font-size: 16px" in css  # no iOS zoom into the text field


def test_phone_music_list_css():
    css = read("music.css")
    phone = css[css.index("phone music list (B1"):]
    assert ".msg:has(> .music-card) { width: 100%" in phone
    assert ".mc-qrow { min-height: 48px" in phone
    assert "-webkit-line-clamp: 2" in phone
    assert ".mc-queue.is-sheet" in phone and "position: fixed" in phone
    assert ".music-card.is-list .mc-media { position: sticky" in phone


def test_queue_rows_have_own_classes():
    js = read("music.js")
    for cls in ("mc-qtext", "mc-qtitle", "mc-qsub", "is-sheet", "mc-scrim"):
        assert cls in js


def test_app_releases_chat_media():
    js = read("app.js")
    assert "photoCap.push({ url: thumb" in js
    assert "replayCap.push({ btn: b, buffers })" in js
    assert "URL.revokeObjectURL(x.url)" in js
    assert "releaseChatMedia();" in js
    assert "visualViewport" in js


def test_server_serves_mobile_js():
    src = (STATIC.parent / "vv" / "server.py").read_text(encoding="utf-8")
    assert 'PRIVATE_STATIC |= {"mobile.js"}' in src
