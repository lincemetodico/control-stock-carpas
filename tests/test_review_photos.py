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
        )

        self.assertEqual(response.status_code, 400)
        saved = carpas_app.load_data()[0]
        self.assertEqual(saved["reviews"], [])
        self.assertEqual(saved["photos"], [])

    def test_json_review_payload_remains_supported(self):
        response = self.client.post(
            "/api/carpas/carpa-1/reviews",
            json={"date": "2026-12-11", "stakes_has": 8},
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(carpas_app.load_data()[0]["reviews"][0]["photos"], [])


if __name__ == "__main__":
    unittest.main()
