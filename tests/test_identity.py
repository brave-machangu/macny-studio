import base64

from app.core.identity import KeyStore, fingerprint, verify


def test_sign_and_verify_roundtrip(tmp_path):
    ks = KeyStore(tmp_path / "keys")
    pub = ks.create("ALPHA")
    sig = ks.sign("ALPHA", b"hello")
    assert verify(pub, b"hello", sig)


def test_tampered_message_fails(tmp_path):
    ks = KeyStore(tmp_path / "keys")
    pub = ks.create("ALPHA")
    sig = ks.sign("ALPHA", b"hello")
    assert not verify(pub, b"hellO", sig)


def test_signature_from_other_key_fails(tmp_path):
    ks = KeyStore(tmp_path / "keys")
    pub_a = ks.create("ALPHA")
    ks.create("BETA")
    assert not verify(pub_a, b"hello", ks.sign("BETA", b"hello"))


def test_malformed_signature_is_rejected_not_raised(tmp_path):
    ks = KeyStore(tmp_path / "keys")
    pub = ks.create("ALPHA")
    assert not verify(pub, b"hello", "not-base64!!")
    assert not verify(pub, b"hello", base64.b64encode(b"short").decode())


def test_create_never_overwrites_existing_key(tmp_path):
    ks = KeyStore(tmp_path / "keys")
    pub = ks.create("ALPHA")
    try:
        ks.create("ALPHA")
        raised = False
    except FileExistsError:
        raised = True
    assert raised and ks.public_key("ALPHA") == pub


def test_fingerprint_is_stable_and_distinct(tmp_path):
    ks = KeyStore(tmp_path / "keys")
    a, b = ks.create("A1"), ks.create("B1")
    assert fingerprint(a) == fingerprint(a) != fingerprint(b)


def test_keystore_repr_does_not_expose_keys(tmp_path):
    ks = KeyStore(tmp_path / "keys")
    ks.create("ALPHA")
    assert "PRIVATE" not in repr(ks)
