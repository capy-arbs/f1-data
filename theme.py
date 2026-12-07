"""Box-Box design tokens on the Streamlit side.

``live_web/src/tokens.css`` is the single source: this module reads its
``:root`` block, so the site and Box-Box Live can't drift apart. Importing it
registers the ``boxbox`` Plotly template. ``.streamlit/config.toml`` can't
read variables, so ``tests/test_theme.py`` checks it against these values.
"""

from __future__ import annotations

import os
import re

import plotly.graph_objects as go
import plotly.io as pio

TOKENS_CSS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "live_web", "src", "tokens.css")


def read_tokens(path: str = TOKENS_CSS) -> dict[str, str]:
    """``{"bg": "#0a0b0f", "font-ui": '"Titillium Web", ...', ...}`` from the
    first ``:root`` block (the reduced-motion override comes later)."""
    with open(path, encoding="utf-8") as f:
        css = re.sub(r"/\*.*?\*/", "", f.read(), flags=re.S)
    root = re.search(r":root\s*\{(.*?)\}", css, flags=re.S)
    return {m[1]: m[2].strip() for m in re.finditer(r"--([\w-]+)\s*:\s*([^;]+);", root[1])}


TOKENS = read_tokens()


def root_css() -> str:
    """The tokens as a ``:root`` rule, for inlining into the page's CSS."""
    return ":root{" + "".join(f"--{k}:{v};" for k, v in TOKENS.items()) + "}"


PLOTLY_TEMPLATE = "boxbox"

# Streamlit's chart theme merges over the template's layout (faint 12px hover
# text), so app.py also applies this on each figure's own layout.
HOVERLABEL = dict(bgcolor=TOKENS["surface"], bordercolor=TOKENS["line"],
                  font=dict(family=TOKENS["font-ui"], color=TOKENS["text"], size=14))

_template = go.layout.Template(pio.templates["plotly_dark"])
_axis = dict(gridcolor=TOKENS["line"], zerolinecolor=TOKENS["line"], linecolor=TOKENS["line"])
_template.layout.update(
    paper_bgcolor=TOKENS["bg"],
    plot_bgcolor=TOKENS["bg"],
    font=dict(family=TOKENS["font-ui"], color=TOKENS["text"]),
    xaxis=_axis,
    yaxis=_axis,
    polar=dict(bgcolor=TOKENS["bg"], angularaxis=dict(gridcolor=TOKENS["line"]),
               radialaxis=dict(gridcolor=TOKENS["line"])),
    hoverlabel=HOVERLABEL,
    legend=dict(bgcolor="rgba(0,0,0,0)"),
)
pio.templates[PLOTLY_TEMPLATE] = _template
