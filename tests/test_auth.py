import json
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))
import app as carpas_app


class AuthenticationTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        temporary_root = Path(self.temporary_directory.name)
        self.original_values = (
            carpas_app.AUTH_ENABLED,
            carpas_app.APP_PASSWORD,
            carpas_app.app.config["SECRET_KEY"],
            carpas_app.app.config["SESSION_COOKIE_SECURE"],
            carpas_app.DATA_DIR,
            carpas_app.DB_PATH,
            carpas_app.UPLOAD_DIR,
        )
        carpas_app.AUTH_ENABLED = True
        carpas_app.APP_PASSWORD = "test-password"
        carpas_app.app.config.update(SECRET_KEY="test-secret", SESSION_COOKIE_SECURE=False)
        carpas_app.DATA_DIR = temporary_root / "data"
        carpas_app.DB_PATH = carpas_app.DATA_DIR / "carpas_db.json"
        carpas_app.UPLOAD_DIR = temporary_root / "uploads"
        self.client = carpas_app.app.test_client()

    def tearDown(self):
        (
            carpas_app.AUTH_ENABLED,
            carpas_app.APP_PASSWORD,
            carpas_app.app.config["SECRET_KEY"],
            carpas_app.app.config["SESSION_COOKIE_SECURE"],
            carpas_app.DATA_DIR,
            carpas_app.DB_PATH,
            carpas_app.UPLOAD_DIR,
        ) = self.original_values
        self.temporary_directory.cleanup()

    def test_unauthenticated_pages_and_api_require_login(self):
        page_response = self.client.get("/")
        self.assertEqual(page_response.status_code, 302)
        self.assertIn("/login", page_response.headers["Location"])
        page_response.close()

        login_response = self.client.get("/login")
        self.assertEqual(login_response.status_code, 200)
        self.assertIn(b'data-install-app', login_response.data)
        self.assertIn(b'id="installHelpDialog"', login_response.data)
        login_response.close()

        api_response = self.client.get("/api/carpas")
        self.assertEqual(api_response.status_code, 401)
        api_response.close()

        static_response = self.client.get("/static/css/style.css")
        self.assertEqual(static_response.status_code, 200)
        static_response.close()

        worker_response = self.client.get("/sw.js")
        self.assertEqual(worker_response.status_code, 200)
        self.assertEqual(
            worker_response.headers["Service-Worker-Allowed"], "/"
        )
        self.assertEqual(worker_response.headers["Cache-Control"], "no-cache")
        worker_response.close()

        manifest_response = self.client.get("/static/manifest.webmanifest")
        self.assertEqual(manifest_response.status_code, 200)
        self.assertIn("application/manifest+json", manifest_response.content_type)
        manifest = json.loads(manifest_response.get_data(as_text=True))
        self.assertEqual(manifest["start_url"], "/")
        self.assertEqual(manifest["scope"], "/")
        manifest_response.close()

        for icon in manifest["icons"]:
            icon_response = self.client.get(icon["src"])
            self.assertEqual(icon_response.status_code, 200)
            icon_response.close()

        offline_response = self.client.get("/static/offline.html")
        self.assertEqual(offline_response.status_code, 200)
        offline_response.close()

        photo_response = self.client.get(
            "/static/uploads/carpas/carpa-1/foto.png"
        )
        self.assertEqual(photo_response.status_code, 302)
        photo_response.close()

    def test_login_requires_password_and_mutations_require_csrf(self):
        rejected = self.client.post("/login", data={"password": "incorrecta"})
        self.assertEqual(rejected.status_code, 401)

        accepted = self.client.post("/login", data={"password": "test-password"})
        self.assertEqual(accepted.status_code, 302)
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'data-install-app', page.data)
        self.assertIn(b'id="installHelpDialog"', page.data)

        with self.client.session_transaction() as browser_session:
            csrf_token = browser_session["_csrf_token"]

        payload = {"date": "2026-12-11", "stakes_has": 1}
        rejected_change = self.client.post(
            "/api/carpas/no-existe/reviews",
            json=payload,
        )
        self.assertEqual(rejected_change.status_code, 400)

        accepted_change = self.client.post(
            "/api/carpas/no-existe/reviews",
            json=payload,
            headers={"X-CSRF-Token": csrf_token},
        )
        self.assertEqual(accepted_change.status_code, 404)

    def test_public_inventory_without_password_still_requires_csrf(self):
        carpas_app.AUTH_ENABLED = False
        carpas_app.APP_PASSWORD = None

        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'data-install-app', page.data)

        login_page = self.client.get("/login")
        self.assertEqual(login_page.status_code, 302)
        self.assertEqual(login_page.headers["Location"], "/")

        rejected_change = self.client.post(
            "/api/carpas/no-existe/reviews",
            json={"date": "2026-12-11", "stakes_has": 1},
        )
        self.assertEqual(rejected_change.status_code, 400)

        with self.client.session_transaction() as browser_session:
            csrf_token = browser_session["_csrf_token"]

        accepted_change = self.client.post(
            "/api/carpas/no-existe/reviews",
            json={"date": "2026-12-11", "stakes_has": 1},
            headers={"X-CSRF-Token": csrf_token},
        )
        self.assertEqual(accepted_change.status_code, 404)


if __name__ == "__main__":
    unittest.main()
