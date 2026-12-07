"""Driver labels for charts and tables."""

from __future__ import annotations

import unicodedata

import pandas as pd

POINTS_SCORED_NOTE = (
    "Points scored adds up every race and sprint result. Until 1990 the championship only "
    "counted each driver's best results, so it can be higher than the official totals."
)


def _derived_code(family_name: str) -> str:
    letters = "".join(c for c in unicodedata.normalize("NFKD", str(family_name)) if c.isalpha() and c.isascii())
    return letters[:3].upper()


def driver_codes(df: pd.DataFrame) -> pd.Series:
    """Three-letter code per row. Jolpica has no code for some drivers (2026
    stand-in Rafael Camara; most pre-2000s drivers), so derive one from the
    surname ("CAM"). Where that would clash with a real code, or two different
    drivers would derive the same one (Peter and Graham Whitehead), those rows
    keep the surname, with an initial if the surname is shared too."""
    has_code = df["code"].notna() & (df["code"].astype(str).str.strip() != "")
    taken = set(df.loc[has_code, "code"])
    derived = df["family_name"].map(_derived_code)
    who = (df["given_name"] + " " + df["family_name"]) if "given_name" in df else df["family_name"]
    owners = who[~has_code].groupby(derived[~has_code]).nunique()
    shared = derived.map(owners).fillna(0) > 1
    usable = (derived.str.len() == 3) & ~derived.isin(taken) & ~shared
    surname = df["family_name"]
    if "given_name" in df:
        surnames = who[~has_code].groupby(surname[~has_code]).nunique()
        initial = df["given_name"].str[0] + ". " + surname
        surname = initial.where(surname.map(surnames).fillna(0) > 1, surname)
    return df["code"].where(has_code, derived.where(usable, surname))
