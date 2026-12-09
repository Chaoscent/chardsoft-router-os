"""
Password reset on the router (backend/reset_password.py).

    cd backend && ../.venv/bin/python -m unittest discover -s ../tests
"""

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

sys.path.insert(0, os.path.join(ROOT, "backend"))

SANDBOX = tempfile.mkdtemp(prefix="chardsoft-test-")

for name, folder in (("CHARDSOFT_DEFAULTS_DIR", "etc"), ("CHARDSOFT_STATE_DIR", "var"), ("CHARDSOFT_RUNTIME_DIR", "tmp")):
    os.environ.setdefault(name, os.path.join(SANDBOX, folder))
    os.makedirs(os.environ[name], exist_ok=True)

os.environ.setdefault("CHARDSOFT_SKIP_STARTUP", "1")
os.environ.setdefault("SECRET_KEY", "test-secret-key-" + "x" * 32)

from werkzeug.security import check_password_hash, generate_password_hash  # noqa: E402

from services import config, sessions  # noqa: E402

import app as appmod  # noqa: E402
import reset_password  # noqa: E402

OLD = "old-pass-1"
NEW = "new-pass-22"


def run(argv, *answers):
    out = io.StringIO()
    with mock.patch.object(reset_password.getpass, "getpass", side_effect=list(answers)), redirect_stdout(out):
        code = reset_password.main(argv)
    return code, out.getvalue()


class ResetPasswordTests(unittest.TestCase):

    def setUp(self):
        config.delete_running("users")
        users = {"admin": {"password": generate_password_hash(OLD), "totp": {"secret": "X"}}}
        config.save_persistent("users", users, secret=True)
        config.save_running("users", users, secret=True)
        sessions.remove_user("admin")

    # Other test files share the sandbox: their accounts come back afterwards.
    @classmethod
    def setUpClass(cls):
        cls.saved = (config.load_persistent("users", None), config.load_running("users", None))

    @classmethod
    def tearDownClass(cls):
        persistent, running = cls.saved
        config.save_persistent("users", persistent or {}, secret=True)
        if running is None:
            config.delete_running("users")
        else:
            config.save_running("users", running, secret=True)

    def stored(self, load):
        return load("users", None)["admin"]

    def test_new_password_in_both_layers_and_everyone_signed_out(self):
        sessions.add("admin", "192.168.1.30", "Firefox", 300, 3600)
        sessions.add("admin", "192.168.1.31", "Safari", 300, 3600)

        code, out = run([], NEW, NEW)

        self.assertEqual(code, 0, out)
        self.assertIn("2 device(s) signed out", out)

        for load in (config.load_running, config.load_persistent):
            entry = self.stored(load)
            self.assertTrue(check_password_hash(entry["password"], NEW))
            # Two-step login is left alone.
            self.assertEqual(entry["totp"], {"secret": "X"})

        self.assertEqual(sessions.remove_user("admin"), 0)

    def test_sign_in_with_the_new_password(self):
        config.save_persistent("users", {"admin": {"password": generate_password_hash(OLD)}}, secret=True)
        config.delete_running("users")

        self.assertEqual(run(["admin"], NEW, NEW)[0], 0)

        client = appmod.app.test_client()
        env = {"REMOTE_ADDR": "192.168.1.40"}
        client.get("/login", environ_base=env)

        with client.session_transaction() as s:
            token = s.get("csrf")

        def login(password):
            return client.post("/api/login", data=json.dumps({"username": "admin", "password": password}),
                               content_type="application/json", headers={"X-CSRF-Token": token}, environ_base=env)

        self.assertEqual(login(OLD).status_code, 401)
        self.assertTrue(login(NEW).get_json()["success"])

    def test_refuses_bad_input(self):
        before = self.stored(config.load_persistent)["password"]

        self.assertEqual(run([], "short", "short")[0], 1)
        self.assertEqual(run([], NEW, NEW + "x")[0], 1)
        self.assertEqual(run(["nobody"])[0], 1)

        self.assertEqual(self.stored(config.load_persistent)["password"], before)

    def test_asks_which_account_when_there_are_several(self):
        users = config.load_persistent("users", None)
        users["second"] = {"password": generate_password_hash(OLD)}
        config.save_persistent("users", users, secret=True)
        config.save_running("users", users, secret=True)

        code, out = run([])

        self.assertEqual(code, 1)
        self.assertIn("admin, second", out)

    def test_not_set_up(self):
        config.delete_running("users")
        config.save_persistent("users", {}, secret=True)

        code, out = run([])

        self.assertEqual(code, 1)
        self.assertIn("/setup", out)


if __name__ == "__main__":
    unittest.main()
