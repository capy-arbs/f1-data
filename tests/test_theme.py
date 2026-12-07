"""The site and Box-Box Live share one set of design tokens
(live_web/src/tokens.css). config.toml can't read CSS variables, so it holds
copies; these tests fail when they drift."""

import os
import re
import tomllib

import plotly.io as pio

from theme import PLOTLY_TEMPLATE, TOKENS, TOKENS_CSS, read_tokens, root_css

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(ROOT, ".streamlit", "config.toml"), "rb") as f:
    CONFIG = tomllib.load(f)
THEME = CONFIG["theme"]


def _families(stack: str) -> list[str]:
    return [f.strip().strip('"') for f in stack.split(",")]


def test_streamlit_theme_matches_tokens():
    assert THEME["primaryColor"] == TOKENS["red"]
    assert THEME["backgroundColor"] == TOKENS["bg"]
    assert THEME["secondaryBackgroundColor"] == TOKENS["surface"]
    assert THEME["textColor"] == TOKENS["text"]
    assert THEME["borderColor"] == TOKENS["line"]
    assert THEME["baseRadius"] == TOKENS["radius"]
    assert _families(THEME["font"]) == _families(THEME["headingFont"]) == _families(TOKENS["font-ui"])
    assert _families(THEME["codeFont"]) == _families(TOKENS["font-mono"])


def test_both_apps_load_the_same_font_files():
    streamlit_files = {face["url"].removeprefix("app/static/") for face in THEME["fontFaces"]}
    assert CONFIG["server"]["enableStaticServing"]
    with open(TOKENS_CSS, encoding="utf-8") as f:
        live_files = {u.removeprefix("../../static/") for u in re.findall(r'url\("([^"]+)"\)', f.read())}
    assert streamlit_files == live_files
    for rel in streamlit_files:
        assert os.path.isfile(os.path.join(ROOT, "static", rel)), rel
    assert {face["family"] for face in THEME["fontFaces"]} == {
        _families(TOKENS["font-ui"])[0], _families(TOKENS["font-mono"])[0]}


def test_tokens_parse_from_the_first_root_block(tmp_path):
    css = tmp_path / "t.css"
    css.write_text(':root {\n  --bg: #000; /* note */\n  --font-ui: "A", sans-serif;\n}\n'
                   "@media (prefers-reduced-motion: reduce) { :root { --bg: #fff; } }\n")
    assert read_tokens(str(css)) == {"bg": "#000", "font-ui": '"A", sans-serif'}
    assert root_css().startswith(":root{--bg:#0a0b0f;")


def test_plotly_template_uses_tokens():
    layout = pio.templates[PLOTLY_TEMPLATE].layout
    assert layout.paper_bgcolor == layout.plot_bgcolor == TOKENS["bg"]
    assert layout.hoverlabel.bgcolor == TOKENS["surface"]
    assert layout.hoverlabel.font.color == TOKENS["text"]
    assert layout.hoverlabel.font.size >= 14
    assert layout.xaxis.gridcolor == TOKENS["line"]
