"""Masking sanity checks with the real Presidio engine (skipped if it or the spaCy model is missing)."""
import pytest

pytest.importorskip("presidio_analyzer")

from app.guardrails.presidio_service import PresidioService  # noqa: E402


@pytest.fixture(scope="module")
def svc():
    s = PresidioService()
    try:
        s.warm()
    except OSError:
        pytest.skip("spaCy model not installed")
    return s


def test_valid_looking_ssn_is_masked(svc):
    masked, types = svc.mask("The employee's SSN on file is 512-34-6789.")
    assert "512-34-6789" not in masked and "US_SSN" in types


def test_ssn_shaped_number_the_builtin_validator_rejects_is_still_masked(svc):
    masked, _ = svc.mask("The employee's SSN on file is 078-05-1120.")
    assert "078-05-1120" not in masked


def test_email_and_phone_are_masked_and_plain_text_is_not(svc):
    masked, types = svc.mask("Contact jane.doe@acme-example.com or +1 415 555 0142 about 24 days of leave.")
    assert "jane.doe@acme-example.com" not in masked and "415 555 0142" not in masked
    assert "24 days of leave" in masked
    assert {"EMAIL_ADDRESS", "PHONE_NUMBER"} <= set(types)
