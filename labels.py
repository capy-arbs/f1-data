"""Driver labels for charts and tables."""

from __future__ import annotations

import unicodedata

import pandas as pd


def _derived_code(family_name: str) -> str:
    letters = "".join(c for c in unicodedata.normalize("NFKD", str(family_name)) if c.isalpha() and c.isascii())
    return letters[:3].upper()


def driver_codes(df: pd.DataFrame) -> pd.Series:
    """Three-letter code per row. Jolpica has no code for some drivers (2026
    stand-in Rafael Camara; most pre-2000s drivers), so derive one from the
    surname ("CAM"), keeping the surname where that would clash with a real
    code in the same frame."""
    has_code = df["code"].notna() & (df["code"].astype(str).str.strip() != "")
    taken = set(df.loc[has_code, "code"])
    derived = df["family_name"].map(_derived_code)
    usable = (derived.str.len() == 3) & ~derived.isin(taken)
    fallback = derived.where(usable, df["family_name"])
    return df["code"].where(has_code, fallback)
