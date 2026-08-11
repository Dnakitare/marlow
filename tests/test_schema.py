"""Schema utilities: NPI checksums and flexible column resolution."""
import pandas as pd

from marlow import schema
from marlow.schema import find_column, make_npi, validate_npi


def test_make_npi_produces_valid_checksummed_npis():
    for base in (1, 12_345, 100_000_000, 999_999_999):
        npi = make_npi(base)
        assert len(npi) == 10 and npi.isdigit()
        assert validate_npi(npi)


def test_validate_npi_rejects_malformed_and_bad_checksums():
    assert not validate_npi("123")
    assert not validate_npi("abcdefghij")
    good = make_npi(123_456_789)
    bad = good[:9] + str((int(good[9]) + 1) % 10)
    assert not validate_npi(bad)


def test_find_column_resolves_known_aliases():
    df = pd.DataFrame(columns=["rndrng_npi", "HCPCS_Cd", "Tot_Benes"])
    assert find_column(df, schema.PS_NPI, schema.PS_ALIASES) == "rndrng_npi"
    assert find_column(df, schema.PS_HCPCS, schema.PS_ALIASES) == "HCPCS_Cd"
    assert find_column(df, schema.PS_ALLOWED, schema.PS_ALIASES) is None
