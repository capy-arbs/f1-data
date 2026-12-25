"""Every page renders on the committed database with no exception and no
Streamlit deprecation notice.

Streamlit logs its deprecations instead of raising Python warnings, so the
pytest ``filterwarnings`` setting can't catch them. The Pi upgrades to the
newest Streamlit within the caps, so a removed argument would break prod.
"""

import shutil
from pathlib import Path

import pytest
import streamlit as st
from streamlit import deprecation_util
from streamlit.testing.v1 import AppTest

import data.loader
import db.connection

ROOT = Path(__file__).resolve().parent.parent
PAGES = sorted((ROOT / "pages").glob("*.py"))


@pytest.fixture
def notices(tmp_path, monkeypatch):
    """Run on a copy of the database, offline, and collect deprecation notices."""
    copy = tmp_path / "f1_data.db"
    shutil.copy(ROOT / "f1_data.db", copy)
    monkeypatch.setattr(db.connection, "DB_PATH", str(copy))
    monkeypatch.setattr(data.loader, "load_pit_stops_for_race", lambda *a, **k: None)
    monkeypatch.setattr(deprecation_util, "_shown_warnings", set())
    seen = []
    monkeypatch.setattr(deprecation_util._LOGGER, "warning", lambda msg, *a, **k: seen.append(str(msg)))
    st.cache_data.clear()
    st.cache_resource.clear()
    yield seen
    st.cache_data.clear()
    st.cache_resource.clear()


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.stem)
def test_page_renders_without_deprecations(page, notices):
    app = AppTest.from_file(str(page), default_timeout=60).run()
    assert not app.exception, [e.value for e in app.exception]
    assert not notices, notices[0]
