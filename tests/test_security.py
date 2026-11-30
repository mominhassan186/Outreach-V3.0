from app.security import hash_password, verify_password

def test_password_hashing():
    stored = hash_password("a-strong-test-password")
    assert stored.startswith("scrypt$")
    assert verify_password("a-strong-test-password", stored)
    assert not verify_password("not-the-password", stored)
