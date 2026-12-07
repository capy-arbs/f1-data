import pandas as pd

from labels import driver_codes


def _df(rows):
    return pd.DataFrame(rows, columns=["code", "family_name"])


def test_real_codes_win_and_missing_ones_derive_from_the_surname():
    out = driver_codes(_df([("HAM", "Hamilton"), (None, "Camara"), ("", "Câmara"), (None, "Fangio")]))
    assert list(out) == ["HAM", "CAM", "CAM", "FAN"]


def test_derived_code_that_clashes_keeps_the_surname():
    out = driver_codes(_df([("HAM", "Hamilton"), (None, "Hamada"), (None, "Li")]))
    assert list(out) == ["HAM", "Hamada", "Li"]
