import pandas as pd

from labels import driver_codes


def _df(rows):
    return pd.DataFrame(rows, columns=["code", "family_name"])


def test_real_codes_win_and_missing_ones_derive_from_the_surname():
    out = driver_codes(_df([("HAM", "Hamilton"), ("", "Câmara"), (None, "Fangio")]))
    assert list(out) == ["HAM", "CAM", "FAN"]


def test_two_drivers_deriving_the_same_code_keep_their_names():
    df = pd.DataFrame([(None, "Peter", "Whitehead"), (None, "Graham", "Whitehead"),
                       (None, "Peter", "Whitehead"), (None, "Piero", "Taruffi"), (None, "Piero", "Tarquini")],
                      columns=["code", "given_name", "family_name"])
    assert list(driver_codes(df)) == ["P. Whitehead", "G. Whitehead", "P. Whitehead", "Taruffi", "Tarquini"]


def test_derived_code_that_clashes_keeps_the_surname():
    out = driver_codes(_df([("HAM", "Hamilton"), (None, "Hamada"), (None, "Li")]))
    assert list(out) == ["HAM", "Hamada", "Li"]
