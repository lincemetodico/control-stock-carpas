import io
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))
import app as carpas_app


class ReviewPhotoTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        temporary_root = Path(self.temporary_directory.name)
        self.original_paths = (
            carpas_app.DATA_DIR,
            carpas_app.DB_PATH,
            carpas_app.UPLOAD_DIR,
        )
        carpas_app.DATA_DIR = temporary_root / "data"
        carpas_app.DB_PATH = carpas_app.DATA_DIR / "carpas_db.json"
        carpas_app.UPLOAD_DIR = temporary_root / "uploads"
        carpas_app.save_data([
            {
                "id": "carpa-1",
                "title": "Carpa 1",
                "general": {"stakes": 8},
                "reviews": [],
                "photos": [],
                "markers": [],
            }
        ])
        self.client = carpas_app.app.test_client()
        self.client.get("/").close()
        with self.client.session_transaction() as browser_session:
            self.csrf_headers = {
                "X-CSRF-Token": browser_session["_csrf_token"],
            }

    def tearDown(self):
        carpas_app.DATA_DIR, carpas_app.DB_PATH, carpas_app.UPLOAD_DIR = self.original_paths
        self.temporary_directory.cleanup()

    def test_review_photos_are_saved_to_review_and_carpa_gallery(self):
        image = io.BytesIO()
        Image.new("RGB", (20, 20), "green").save(image, format="PNG")
        image.seek(0)

        response = self.client.post(
            "/api/carpas/carpa-1/reviews",
            data={
                "date": "2026-12-11",
                "responsible": "Responsable",
                "stakes_has": "7",
                "observations": "Revisión con foto",
                "photos": (image, "detalle.png"),
            },
            content_type="multipart/form-data",
            headers=self.csrf_headers,
        )

        self.assertEqual(response.status_code, 201)
        saved = carpas_app.load_data()[0]
        review_photo = saved["reviews"][0]["photos"][0]
        self.assertEqual(review_photo["source"], "review")
        self.assertEqual(saved["photos"], [review_photo])
        self.assertTrue(
            (carpas_app.UPLOAD_DIR / "carpa-1" / Path(review_photo["url"]).name).is_file()
        )
        photo_response = self.client.get(review_photo["url"])
        self.assertEqual(photo_response.status_code, 200)
        photo_response.close()

    def test_invalid_review_photo_does_not_save_review_or_photo(self):
        response = self.client.post(
            "/api/carpas/carpa-1/reviews",
            data={
                "date": "2026-12-11",
                "stakes_has": "8",
                "photos": (io.BytesIO(b"not an image"), "detalle.png"),
            },
            content_type="multipart/form-data",
            headers=self.csrf_headers,
        )

        self.assertEqual(response.status_code, 400)
        saved = carpas_app.load_data()[0]
        self.assertEqual(saved["reviews"], [])
        self.assertEqual(saved["photos"], [])

    def test_json_review_payload_remains_supported(self):
        response = self.client.post(
            "/api/carpas/carpa-1/reviews",
            json={"date": "2026-12-11", "stakes_has": 8},
            headers=self.csrf_headers,
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(carpas_app.load_data()[0]["reviews"][0]["photos"], [])

    def test_delete_review_requires_confirmation_and_removes_its_photo_references(self):
        image = io.BytesIO()
        Image.new("RGB", (20, 20), "blue").save(image, format="PNG")
        review_photo = carpas_app.save_photo(
            "carpa-1", "revision.png", image.getvalue(), source="review"
        )
        general_photo = carpas_app.save_photo("carpa-1", "carpa.png", image.getvalue())
        carpa = carpas_app.load_data()[0]
        carpa.update({
            "reviews": [{
                "date": "2026-12-11",
                "responsible": "Responsable",
                "photos": [review_photo],
            }],
            "photos": [review_photo, general_photo],
            "cover_photo": review_photo["url"],
            "markers": [
                {"id": "review-marker", "photo": review_photo["url"]},
                {"id": "general-marker", "photo": general_photo["url"]},
            ],
        })
        carpas_app.save_data([carpa])
        review_path = carpas_app.UPLOAD_DIR / "carpa-1" / Path(review_photo["url"]).name

        rejected = self.client.delete(
            "/api/carpas/carpa-1/reviews/0",
            json={"confirm_date": "2026-12-10", "confirm_responsible": "Responsable"},
            headers=self.csrf_headers,
        )

        self.assertEqual(rejected.status_code, 400)
        self.assertTrue(review_path.is_file())
        self.assertEqual(len(carpas_app.load_data()[0]["reviews"]), 1)

        response = self.client.delete(
            "/api/carpas/carpa-1/reviews/0",
            json={"confirm_date": "2026-12-11", "confirm_responsible": "Responsable"},
            headers=self.csrf_headers,
        )

        self.assertEqual(response.status_code, 200)
        saved = carpas_app.load_data()[0]
        self.assertEqual(saved["reviews"], [])
        self.assertEqual(saved["photos"], [general_photo])
        self.assertIsNone(saved["cover_photo"])
        self.assertEqual(saved["markers"], [{"id": "general-marker", "photo": general_photo["url"]}])
        self.assertFalse(review_path.exists())


if __name__ == "__main__":
    unittest.main()
