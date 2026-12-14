import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from flask import Flask
from itsdangerous import URLSafeTimedSerializer

from backend_app.modules.auth.security import configure_auth_policy
from backend_app.modules.auth.session_signing import load_session_signing_key


class WorkbenchSessionTests(unittest.TestCase):
    def test_first_start_and_process_restart_derive_same_private_key(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ, {"SAU_SECRET_KEY": ""}):
            with ThreadPoolExecutor(max_workers=4) as pool:
                keys = list(pool.map(lambda _: load_session_signing_key(tmp), range(8)))
            self.assertEqual(len(set(keys)), 1)
            self.assertEqual(load_session_signing_key(tmp), keys[0])
            if os.name != "nt":
                path = Path(tmp) / ".sunbird-session-key"
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_configured_signing_key_remains_authoritative(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ, {"SAU_SECRET_KEY": "custom-key"}):
            self.assertEqual(load_session_signing_key(tmp), "custom-key")
            self.assertFalse((Path(tmp) / ".sunbird-session-key").exists())

    def test_session_survives_restart_only_with_matching_installed_license(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ, {"SAU_SECRET_KEY": ""}):
            salt = "sau-local-auth"
            original = URLSafeTimedSerializer(load_session_signing_key(tmp), salt=salt)
            token = original.dumps({"id": "license:1"})
            restarted = URLSafeTimedSerializer(load_session_signing_key(tmp), salt=salt)

            def current_license():
                return context[0]

            context = [SimpleNamespace(payload={"credentialId": 1})]
            registry = SimpleNamespace(context=current_license)
            app = Flask(__name__)
            configure_auth_policy(app, restarted, 3600, registry)
            app.add_url_rule("/benchmark-works", view_func=lambda: {"ok": True})
            client = app.test_client()
            headers = {"Authorization": f"Bearer {token}"}
            self.assertEqual(client.get("/benchmark-works", headers=headers).status_code, 200)

            for changed in (None, SimpleNamespace(payload={"credentialId": 2})):
                context[0] = changed
                response = client.get("/benchmark-works", headers=headers)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.json["data"]["reasonCode"], "WORKBENCH_AUTH_REQUIRED")


if __name__ == "__main__":
    unittest.main()
