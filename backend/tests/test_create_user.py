from scripts.create_user import check_email, check_password


def test_email_check():
    assert check_email("a.b@company.com") is None
    assert check_email("nope") is not None and check_email("a@b") is not None


def test_password_policy():
    assert check_password("short1A") is not None                 # too short
    assert check_password("alllowercase123") is not None         # no upper case
    assert check_password("ALLUPPERCASE123") is not None         # no lower case
    assert check_password("NoDigitsHereAtAll") is not None
    assert check_password("a" * 40 + "A1" + "é" * 20) is not None  # more than 72 bytes
    assert check_password("Correct-Horse-Battery-9") is None
