"""Live Session: Box-Box Live embedded in the site.

The live view is its own app (``live/``, ``f1-live.service``), served at
``BOXBOX_LIVE_URL``: ``/live/`` in production, a Cloudflare path rule on the
same hostname, so the frame is same-origin. ``app.py`` routes the Live
Session entry here only when that variable is set; otherwise the old
Streamlit page (``pages/14_Live_Race.py``) still serves it.
"""

import os

import streamlit as st

LIVE_URL = os.environ["BOXBOX_LIVE_URL"]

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
