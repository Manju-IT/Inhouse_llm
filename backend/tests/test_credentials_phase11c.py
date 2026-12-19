import unittest
from unittest.mock import patch
from app.integrations.credentials import CredentialStore
from app.integrations.contracts import TokenBundle
from app.integrations.errors import IntegrationError

class LimitedKeyring:
    """Model the Windows 2560 byte limit with UTF-16 encoding."""
    def __init__(self):
        self.values = {}
        self.fail = None
    def get_password(self, service, username):
        return self.values.get((service, username))
    def set_password(self, service, username, password):
        if len(password.encode("utf-16-le")) > 2560:
            raise OSError(1783, "oversized")
        if self.fail and self.fail(service):
            raise OSError(5, "test injected failure")
        self.values[service, username] = password
    def delete_password(self, service, username):
        del self.values[service, username]

class CredentialTests(unittest.TestCase):
    def setUp(self):
        self.backend = LimitedKeyring()
        self.store = CredentialStore(service_prefix="test")
        self.a = patch("app.integrations.credentials.keyring", self.backend)
        self.b = patch("app.integrations.credentials._KEYRING_AVAILABLE", True)
        self.a.start(); self.b.start()
        self.addCleanup(self.a.stop); self.addCleanup(self.b.stop)

    def token(self, value):
        return TokenBundle(access_token=value, refresh_token="refresh", token_type="Bearer",
                           scopes=("mail.read",), expires_at=None, extra={"id_token":"unused"*500})

    def save(self, value, provider="gmail", account="a"):
        self.store.save_tokens(provider=provider, account_key=account, tokens=self.token(value))

    def load(self, provider="gmail", account="a"):
        return self.store.load_tokens(provider=provider, account_key=account)

    def test_large_and_rotation(self):
        self.save("x"*9500)
        self.assertEqual(self.load().access_token, "x"*9500)
        self.assertNotIn("id_token",self.load().extra)
        count = len(self.backend.values)
        self.save("y"*9500)
        self.assertEqual(len(self.backend.values),count)
        self.assertEqual(self.load().access_token, "y"*9500)
        self.save("short")
        self.assertEqual(len(self.backend.values),1)
        self.assertEqual(self.load().access_token,"short")

    def test_large_per_account_and_provider(self):
        self.save("x"*4000)
        self.save("y"*4000,account="b")
        self.save("z"*4000,provider="outlook")
        self.store.delete_tokens(provider="gmail", account_key="a")
        self.assertIsNone(self.load())
        self.assertEqual(self.load(account="b").access_token,"y"*4000)
        self.assertEqual(self.load(provider="outlook").access_token,"z"*4000)

    def test_failed_chunk_preserves_old(self):
        self.save("x"*3000)
        snapshot = self.backend.values.copy()
        self.backend.fail = lambda s: ".bundle." in s and s.endswith(".1")
        with self.assertRaisesRegex(IntegrationError,"Windows error 5"):
            self.save("y"*4000)
        self.assertEqual(self.backend.values,snapshot)
        self.assertEqual(self.load().access_token,"x"*3000)

    def test_failed_pointer_preserves_old(self):
        self.save("old")
        snapshot = self.backend.values.copy()
        self.backend.fail = lambda s: s=="test.gmail"
        with self.assertRaises(IntegrationError):
            self.save("new"*3000)
        self.assertEqual(self.backend.values,snapshot)
        self.assertEqual(self.load().access_token,"old")

    def test_legacy_roundtrip_and_disconnect(self):
        self.backend.set_password("test.gmail","a",'{"access_token":"legacy","refresh_token":"r","token_type":"Bearer","scopes":[]}')
        self.assertEqual(self.load().access_token,"legacy")
        self.save("large"*2000)
        self.store.delete_tokens(provider="gmail",account_key="a")
        self.store.delete_tokens(provider="gmail",account_key="a")
        self.assertEqual(self.backend.values,{})

    def test_corrupted_part_fails_closed(self):
        self.save("x"*4000)
        key=next(k for k in self.backend.values if ".bundle." in k[0])
        self.backend.values[key]="damaged"
        with self.assertRaises(IntegrationError):
            self.load()
        self.store.delete_tokens(provider="gmail",account_key="a")
        self.assertFalse(self.backend.values)

    def test_availability_checks_large_payload_and_cleans_probe(self):
        self.assertEqual(self.store.is_available(),(True,None))
        self.assertFalse(self.backend.values)
