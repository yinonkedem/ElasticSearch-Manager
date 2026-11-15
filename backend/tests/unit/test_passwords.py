from esm.auth.passwords import hash_password, password_problem, verify_password


def test_hash_and_verify() -> None:
    hashed = hash_password("a-long-enough-password")
    assert hashed.startswith("$argon2")
    assert verify_password(hashed, "a-long-enough-password")
    assert not verify_password(hashed, "wrong-password")


def test_missing_or_corrupt_hash_never_verifies() -> None:
    assert not verify_password(None, "anything")
    assert not verify_password("not-a-hash", "anything")


def test_password_policy() -> None:
    assert password_problem("short", 12) is not None
    assert password_problem(" padded-password ", 12) is not None
    assert password_problem("long-enough-password", 12) is None
