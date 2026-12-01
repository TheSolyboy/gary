"""Phase C: the Vault. Encryption round trip, wrong passphrase and lockout, auto-unlock that
fails closed, reveal always behind the passphrase, cards without a CVC, TOTP against the RFC 6238
vectors, origin matching, CSV imports from three password managers, and redaction of every
spelling of a secret. Only made-up credentials."""

from __future__ import annotations

import base64
import json
import os
import stat
from pathlib import Path
from urllib.parse import quote

import pytest

from gary.store import Store
from gary.vault import AUTO, LOCKED, UNLOCKED, Vault, VaultError, luhn_ok
from gary.vault.origin import OriginError, matches, normalise
from gary.vault.redact import REDACTOR, Redactor, forms
from gary.vault.totp import Totp, TotpError, parse

PASS = "correct horse battery"
FAKE_PASSWORD = "Fake-Pa55word-For-Tests"
FAKE_CARD = "4242424242424242"  # a well-known test number


@pytest.fixture(autouse=True)
def fresh_redactor():
    REDACTOR.clear()
    yield
    REDACTOR.clear()


@pytest.fixture
def vault(tmp_path: Path):
    store = Store(tmp_path / "gary.db")
    v = Vault(tmp_path, store.conn)
    yield v
    store.close()


def login(v: Vault, **extra) -> str:
    item = v.add(
        {
            "type": "login",
            "name": "Shop",
            "origin": "https://shop.example.com/login?x=1#y",
            "username": "anna@example.com",
            "password": FAKE_PASSWORD,
            **extra,
        }
    )
    return item.id


# keys and unlocking ------------------------------------------------------------------------


def test_setup_encrypts_items_and_they_open_again_after_a_restart(vault, tmp_path):
    vault.setup(PASS)
    item_id = login(vault)
    raw = vault.conn.execute("SELECT secret FROM vault_items").fetchone()[0]
    assert FAKE_PASSWORD.encode() not in bytes(raw)
    header = json.loads((tmp_path / "vault" / "vault.json").read_text())
    assert FAKE_PASSWORD not in json.dumps(header)
    assert stat.S_IMODE(os.stat(tmp_path / "vault").st_mode) == 0o700
    assert stat.S_IMODE(os.stat(tmp_path / "vault" / "vault.json").st_mode) == 0o600
    assert not (tmp_path / "vault" / "key").exists()  # passphrase mode keeps no key on disk

    again = Vault(tmp_path, vault.conn)  # a daemon restart
    assert again.state == LOCKED
    with pytest.raises(VaultError, match="locked"):
        again.secret_value(again.get(item_id), "password")
    again.unlock(PASS)
    assert again.state == UNLOCKED
    assert again.secret_value(again.get(item_id), "password") == FAKE_PASSWORD


def test_a_wrong_passphrase_fails_and_five_lock_it_out(vault, tmp_path):
    vault.setup(PASS)
    vault.lock()
    for _ in range(4):
        with pytest.raises(VaultError, match="isn't right"):
            vault.unlock("wrong passphrase")
    with pytest.raises(VaultError, match="isn't right"):
        vault.unlock("wrong again!")
    with pytest.raises(VaultError, match="Too many") as caught:
        vault.unlock(PASS)  # even the right one, during the lockout
    assert caught.value.status == 429
    # the lockout survives a restart
    assert Vault(tmp_path, vault.conn).status()["locked_out_until"] is not None


def test_auto_unlock_reads_the_key_file_and_fails_closed(vault, tmp_path):
    vault.setup(PASS, AUTO)
    login(vault)
    key_file = tmp_path / "vault" / "key"
    assert stat.S_IMODE(os.stat(key_file).st_mode) == 0o600
    restarted = Vault(tmp_path, vault.conn)
    assert restarted.auto_unlock() and restarted.state == UNLOCKED
    # a wrong key: stays locked, nothing overwritten
    key_file.write_text(base64.b64encode(os.urandom(32)).decode())
    os.chmod(key_file, 0o600)
    wrong = Vault(tmp_path, vault.conn)
    assert not wrong.auto_unlock() and wrong.state == LOCKED
    # a key file others can read is not trusted
    os.chmod(key_file, 0o644)
    assert not Vault(tmp_path, vault.conn).auto_unlock()


def test_reveal_always_needs_the_passphrase_even_unlocked(vault):
    vault.setup(PASS, AUTO)
    item_id = login(vault, totp="JBSWY3DPEHPK3PXP")
    with pytest.raises(VaultError):
        vault.reveal(item_id, "")
    shown = vault.reveal(item_id, PASS)
    assert shown["password"] == FAKE_PASSWORD and len(shown["code"]) == 6
    uses = vault.uses()
    assert uses[0]["kind"] == "reveal"
    vault.lock()  # a locked Vault reveals with the passphrase too, and stays locked
    assert vault.reveal(item_id, PASS)["password"] == FAKE_PASSWORD
    assert vault.state == "locked"


def test_change_passphrase_keeps_the_items(vault, tmp_path):
    vault.setup(PASS)
    item_id = login(vault)
    vault.change_passphrase(PASS, "a brand new phrase")
    v2 = Vault(tmp_path, vault.conn)
    with pytest.raises(VaultError):
        v2.unlock(PASS)
    v2.unlock("a brand new phrase")
    assert v2.secret_value(v2.get(item_id), "password") == FAKE_PASSWORD


def test_a_ciphertext_copied_to_another_item_does_not_open(vault):
    vault.setup(PASS)
    a = login(vault)
    b = vault.add({"type": "secret", "name": "API", "value": "sk-test-0000000000"}).id
    raw = vault.conn.execute("SELECT secret FROM vault_items WHERE id = ?", (a,)).fetchone()[0]
    vault.conn.execute("UPDATE vault_items SET secret = ? WHERE id = ?", (raw, b))
    with pytest.raises(VaultError, match="can't be opened"):
        vault.secret_value(vault.get(b), "value")


# items ----------------------------------------------------------------------------------


def test_metadata_never_carries_a_secret(vault):
    vault.setup(PASS)
    login(vault, totp="JBSWY3DPEHPK3PXP")
    card = vault.add(
        {
            "type": "card",
            "name": "Visa",
            "number": FAKE_CARD,
            "expiry": "8/29",
            "cardholder": "Anna Test",
        }
    )
    for item in vault.items():
        public = json.dumps(item.public())
        model = json.dumps(item.for_model())
        for value in (FAKE_PASSWORD, FAKE_CARD, "JBSWY3DPEHPK3PXP"):
            assert value not in public and value not in model
    assert card.public()["last4"] == "4242" and card.public()["expiry"] == "08/29"
    assert card.for_model() == {
        "name": "Visa",
        "type": "card",
        "brand": "Visa",
        "last4": "4242",
        "expiry": "08/29",
    }
    shop = vault.find("Shop").for_model()
    assert shop["origin"] == "https://shop.example.com" and shop["username_starts"] == "an"


def test_a_card_never_stores_a_security_code(vault):
    vault.setup(PASS)
    for key in ("cvc", "cvv", "security_code"):
        with pytest.raises(VaultError, match="never stores"):
            vault.add(
                {"type": "card", "name": "x", "number": FAKE_CARD, "expiry": "01/30", key: "123"}
            )
    with pytest.raises(VaultError, match="isn't valid"):
        vault.add({"type": "card", "name": "x", "number": "4242424242424241", "expiry": "1/30"})
    assert luhn_ok(FAKE_CARD)


def test_login_rules(vault):
    vault.setup(PASS)
    with pytest.raises(VaultError, match="https"):
        vault.add({"type": "login", "origin": "http://shop.example.com", "password": "x" * 8})
    with pytest.raises(VaultError, match="password"):
        vault.add({"type": "login", "origin": "shop.example.com"})
    with pytest.raises(VaultError, match="setup key"):
        login(vault, totp="not base32 !!")
    local = vault.add({"type": "login", "origin": "http://localhost:4310", "password": "x" * 8})
    assert local.origin == "http://localhost:4310"


# TOTP: RFC 6238 appendix B --------------------------------------------------------------


@pytest.mark.parametrize(
    ("at", "sha1", "sha256", "sha512"),
    [
        (59, "94287082", "46119246", "90693936"),
        (1111111109, "07081804", "68084774", "25091201"),
        (1111111111, "14050471", "67062674", "99943326"),
        (1234567890, "89005924", "91819424", "93441116"),
        (2000000000, "69279037", "90698825", "38618901"),
        (20000000000, "65353130", "77737706", "47863826"),
    ],
)
def test_totp_matches_rfc_6238(at, sha1, sha256, sha512):
    assert Totp(b"12345678901234567890", 8, 30, "SHA1").code(at) == sha1
    assert Totp(b"12345678901234567890123456789012", 8, 30, "SHA256").code(at) == sha256
    seed64 = b"1234567890123456789012345678901234567890123456789012345678901234"
    assert Totp(seed64, 8, 30, "SHA512").code(at) == sha512


def test_totp_parses_uris_and_setup_keys():
    secret = base64.b32encode(b"12345678901234567890").decode().rstrip("=")
    uri = f"otpauth://totp/Shop:anna?secret={secret}&issuer=Shop&digits=8&algorithm=SHA1"
    assert parse(uri).code(59) == "94287082"
    spaced = " ".join(secret[i : i + 4] for i in range(0, len(secret), 4)).lower()
    assert parse(spaced).code(59) == "287082"  # six digits by default
    with pytest.raises(TotpError):
        parse("otpauth://hotp/x?secret=ABC")


# origins ------------------------------------------------------------------------------


def test_origins_keep_scheme_host_and_port_only():
    assert normalise("https://www.Example.com/uk/?q=1#x") == "https://www.example.com"
    assert normalise("example.com") == "https://example.com"
    assert normalise("https://example.com:443/") == "https://example.com"
    assert normalise("https://example.com:8443/a") == "https://example.com:8443"
    assert normalise("http://127.0.0.1:9000/x") == "http://127.0.0.1:9000"
    assert normalise("https://bücher.example") == "https://xn--bcher-kva.example"
    for bad in ("", "ftp://example.com", "http://example.com"):
        with pytest.raises(OriginError):
            normalise(bad)


@pytest.mark.parametrize(
    ("saved", "page", "ok"),
    [
        ("https://example.com", "https://example.com/weekly", True),
        ("https://example.com", "https://www.example.com/x", True),
        ("https://www.example.com", "https://example.com", True),
        ("https://example.com", "https://login.example.com", False),  # another subdomain
        ("https://example.com", "http://example.com", False),  # http vs https
        ("https://example.com", "https://example.com:8443", False),  # another port
        ("https://example.com", "https://www.www.example.com", False),
        ("https://example.com", "https://example.com.evil.net", False),
        ("https://paypal.com", "https://pаypal.com", False),  # Cyrillic a: punycode lookalike
        ("https://example.com", "https://xn--exmple-cua.com", False),
        ("http://127.0.0.1:4310", "http://127.0.0.1:4310/login", True),
        ("http://127.0.0.1:4310", "http://localhost:4310/login", False),
        ("https://10.0.0.1", "https://www.10.0.0.1", False),
    ],
)
def test_origin_matching(saved, page, ok):
    assert matches(saved, page) is ok


# CSV import ---------------------------------------------------------------------------

CHROME = """name,url,username,password,note
Shop,https://shop.example.com/login,anna@example.com,Fake-Chrome-1,
NoPass,https://x.example.com,bob,,
"""
ONEPASSWORD = """Title,Url,Username,Password,OTPAuth,Favorite,Archived,Tags,Notes
Bank,https://bank.example.com,anna,Fake-1p-Pass,otpauth://totp/Bank?secret=JBSWY3DPEHPK3PXP,false,false,,
Old,https://old.example.com,anna,Fake-Old-Pass,,false,true,,
"""
BITWARDEN = (
    "folder,favorite,type,name,notes,fields,reprompt,login_uri,login_username,login_password,"
    "login_totp\n"
    ",,login,Mail,,,0,https://mail.example.com,anna,Fake-Bw-Pass,JBSWY3DPEHPK3PXP\n"
    ",,note,Secret note,hello,,0,,,,\n"
    ",,login,Shop again,,,0,https://shop.example.com,anna@example.com,Fake-Bw-New,"
    "JBSWY3DPEHPK3PXP\n"
)


def test_imports_from_chrome_1password_and_bitwarden(vault):
    vault.setup(PASS)
    assert vault.import_csv(CHROME) == {"added": 1, "updated": 0, "skipped": 1}
    assert vault.import_csv(ONEPASSWORD) == {"added": 1, "updated": 0, "skipped": 1}
    # Bitwarden: a new login, a note skipped, and the Chrome login updated with its key
    assert vault.import_csv(BITWARDEN, "bitwarden") == {"added": 1, "updated": 1, "skipped": 1}
    names = sorted(i.name for i in vault.items())
    assert names == ["Bank", "Mail", "Shop"]
    shop = vault.find("Shop")
    assert shop.meta["has_totp"] is True
    assert vault.secret_value(shop, "password") == "Fake-Bw-New"
    with pytest.raises(VaultError, match="doesn't look like"):
        vault.import_csv("a,b,c\n1,2,3\n")
    with pytest.raises(VaultError, match="not chrome"):
        vault.import_csv(BITWARDEN, "chrome")


# redaction ----------------------------------------------------------------------------


def test_every_spelling_of_a_secret_is_redacted():
    r = Redactor()
    r.add("Shop", "p@ss word/1+2")
    value = "p@ss word/1+2"
    text = " ".join(
        [
            value,
            quote(value, safe=""),
            base64.b64encode(value.encode()).decode(),
            base64.urlsafe_b64encode(value.encode()).decode().rstrip("="),
            value.encode().hex(),
        ]
    )
    out = r.redact(f"before {text} after")
    assert out.count("[vault:Shop]") == 5 and "p@ss" not in out
    assert out.startswith("before ") and out.endswith(" after")
    assert r.redact("short ok") == "short ok"
    r.add("Tiny", "12345")  # under 6 characters: never redacted (it would eat ordinary text)
    assert r.redact("12345") == "12345"
    assert {"abcdef", "YWJjZGVm", "616263646566"} <= forms("abcdef")


def test_unlocking_fills_the_redactor_and_locking_keeps_only_what_was_used(vault):
    vault.setup(PASS)
    login(vault)
    secret = vault.add({"type": "secret", "name": "API", "value": "sk-test-1234567890"})
    assert REDACTOR.redact(FAKE_PASSWORD) == "[vault:Shop]"
    vault.secret_value(secret, "value")  # used by a command
    vault.lock()
    assert REDACTOR.redact("sk-test-1234567890") == "[vault:API]"
    assert REDACTOR.redact(FAKE_PASSWORD) == FAKE_PASSWORD  # not used: dropped from memory


def test_export_is_encrypted_and_needs_the_passphrase(vault):
    vault.setup(PASS)
    login(vault)
    with pytest.raises(VaultError):
        vault.export("nope nope nope")
    exported = vault.export(PASS)
    assert exported["items"] == 1 and FAKE_PASSWORD not in json.dumps(exported)


def test_an_interrupted_use_is_marked_at_start_and_never_repeated(vault):
    vault.setup(PASS)
    item = vault.get(login(vault))
    use = vault.claim(item, "fill_login", "s1")
    assert vault.interrupted_at_start() == 1
    assert vault.uses()[0]["id"] == use and vault.uses()[0]["state"] == "interrupted"


def test_pieces_of_a_secret_withhold_the_output():
    from gary.vault.redact import Redactor

    r = Redactor()
    secret = "sk-test-9f3Kq7Lm2Xv8Rt4Wz"
    r.add("api", secret)
    assert r.redact(f"key={secret}") == "key=[vault:api]"
    for leak in (
        secret[::-1],
        secret[:12],
        " ".join(secret),
        "\n".join(secret[5:20]),
        secret.upper()[3:15],
    ):
        assert "withheld" in r.redact(f"out: {leak} done"), leak
    assert r.redact("all good, 3 files changed") == "all good, 3 files changed"


def test_a_word_inside_a_password_does_not_hide_ordinary_output():
    from gary.vault.redact import Redactor

    r = Redactor()
    r.add("site", "Password123!")
    assert r.redact("Enter your password below") == "Enter your password below"
    assert "withheld" in r.redact("!321drowssaP")
