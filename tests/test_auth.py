from routes.auth import validate_password


def test_password_policy_rejects_short_password():
    assert validate_password("Ab1") is not None
    assert validate_password("") is not None


def test_password_policy_requires_letter_and_number():
    assert validate_password("abcdefgh") is not None
    assert validate_password("12345678") is not None


def test_password_policy_accepts_valid_password():
    assert validate_password("ProbePass123") is None
    assert validate_password("abcd1234") is None
