"""Live Session: Box-Box Live embedded in the site.

The live view is its own app (``live/``, ``f1-live.service``). In production
it is at ``/live/`` on this hostname (a Cloudflare path rule), so the frame is
same-origin. Locally, run ``python -m live.server --live <dir>`` and set
``BOXBOX_LIVE_URL=http://localhost:8502/``.
"""

import os

import streamlit as st

LIVE_URL = os.environ.get("BOXBOX_LIVE_URL", "/live/")

# The frame takes the whole content area, so the page doesn't scroll and the
# live view scrolls inside its own frame (one scroll area, also on phones).
st.markdown(
    """
    <style>
    .block-container { padding-top: 0.75rem !important; padding-bottom: 0 !important; max-width: none !important; }
    /* Streamlit pins the frame's wrapper (flex-basis) at the height passed to
       st.iframe; size it to the viewport, minus the header and link row above
       it, and let the frame fill it. */
    [data-testid="stElementContainer"]:has(> iframe[title="st.iframe"]) {
        flex: 0 0 calc(100dvh - 5.5rem) !important; height: calc(100dvh - 5.5rem) !important;
    }
    iframe[title="st.iframe"] {
        height: 100% !important; border: 1px solid #2a2d38; border-radius: 0.375rem;
    }
    .live-fullscreen { text-align: right; font-size: 0.8125rem; margin: 0 0 0.375rem; }
    </style>
    """,
    unsafe_allow_html=True,
)
st.markdown(
    f'<p class="live-fullscreen"><a href="{LIVE_URL}" target="_blank" rel="noopener">Open Live full screen</a></p>',
    unsafe_allow_html=True,
)
st.iframe(LIVE_URL, height=900)
