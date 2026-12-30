import io
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from openpyxl import load_workbook
from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))
import app as carpas_app


class FakeTable:
    def __init__(self, client):
        self.client = client
        self.operation = None
        self.value = None

    def select(self, _columns):
        self.operation = "select"
        return self

    def eq(self, _column, _value):
        return self

    def limit(self, _count):
        return self

    def upsert(self, value):
        self.operation = "upsert"
        self.value = value
        return self

    def execute(self):
        if self.operation == "upsert":
            self.client.data = self.value["data"]
            return SimpleNamespace(data=[])
        if self.client.data is None:
            return SimpleNamespace(data=[])
        return SimpleNamespace(data=[{"data": self.client.data}])


class FakeBucket:
    def __init__(self, storage):
        self.storage = storage

    def upload(self, path, file, file_options):
        self.storage.files[path] = file
        self.storage.options[path] = file_options
        return {}

    def download(self, path):
        return self.storage.files[path]

    def remove(self, paths):
        for path in paths:
            self.storage.files.pop(path, None)
        return {}


class FakeStorage:
    def __init__(self):
        self.files = {}
        self.options = {}

    def from_(self, _bucket):
        return FakeBucket(self)


class FakeSupabase:
    def __init__(self):
        self.data = None
        self.storage = FakeStorage()

    def table(self, _table):
        return FakeTable(self)


class SupabaseStorageTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        temporary_root = Path(self.temporary_directory.name)
        self.original_values = (
            carpas_app.DATA_DIR,
            carpas_app.DB_PATH,
            carpas_app.UPLOAD_DIR,
            carpas_app.SUPABASE_CLIENT,
        )
        carpas_app.DATA_DIR = temporary_root / "data"
        carpas_app.DB_PATH = carpas_app.DATA_DIR / "carpas_db.json"
        carpas_app.UPLOAD_DIR = temporary_root / "uploads"
        carpas_app.SUPABASE_CLIENT = FakeSupabase()
        self.client = carpas_app.app.test_client()
        self.client.get("/").close()
        with self.client.session_transaction() as browser_session:
            self.csrf_headers = {
                "X-CSRF-Token": browser_session["_csrf_token"],
            }

    def tearDown(self):
        (
            carpas_app.DATA_DIR,
            carpas_app.DB_PATH,
            carpas_app.UPLOAD_DIR,
            carpas_app.SUPABASE_CLIENT,
        ) = self.original_values
        self.temporary_directory.cleanup()

    def test_inventory_reads_and_writes_remote_database_without_local_file(self):
        inventory = [{"id": "carpa-1", "title": "Carpa 1"}]

        carpas_app.save_data(inventory)

        self.assertEqual(carpas_app.load_data(), inventory)
        self.assertFalse(carpas_app.DB_PATH.exists())

    def test_remote_photo_is_served_and_embedded_in_export(self):
        image_bytes = io.BytesIO()
        Image.new("RGB", (20, 20), "purple").save(image_bytes, format="PNG")
        photo_content = image_bytes.getvalue()
        photo = carpas_app.save_photo("carpa-1", "foto.png", photo_content)
        carpas_app.save_data([{
            "id": "carpa-1",
            "title": "Carpa 1",
            "general": {"people": 2, "stakes": 4},
            "description": "",
            "reviews": [],
            "photos": [photo],
            "cover_photo": photo["url"],
            "markers": [],
        }])

        image_response = self.client.get(photo["url"])
        self.assertEqual(image_response.status_code, 200)
        self.assertEqual(image_response.data, photo_content)

        export_response = self.client.get("/export.xlsx")
        workbook = load_workbook(io.BytesIO(export_response.data))
        self.assertEqual(len(workbook["Carpa 1"]._images), 1)

    def test_remote_photo_removal_deletes_storage_object(self):
        image_bytes = io.BytesIO()
        Image.new("RGB", (20, 20), "orange").save(image_bytes, format="PNG")
        photo = carpas_app.save_photo("carpa-1", "foto.png", image_bytes.getvalue())

        carpas_app.remove_photo("carpa-1", photo["url"])

        self.assertEqual(carpas_app.SUPABASE_CLIENT.storage.files, {})

    def test_deleting_review_removes_its_remote_photo(self):
        image_bytes = io.BytesIO()
        Image.new("RGB", (20, 20), "teal").save(image_bytes, format="PNG")
        photo = carpas_app.save_photo(
            "carpa-1", "revision.png", image_bytes.getvalue(), source="review"
        )
        carpas_app.save_data([{
            "id": "carpa-1",
            "title": "Carpa 1",
            "reviews": [{
                "date": "2026-12-11",
                "responsible": "Responsable",
                "photos": [photo],
            }],
            "photos": [photo],
        }])

        response = self.client.delete(
            "/api/carpas/carpa-1/reviews/0",
            json={"confirm_date": "2026-12-11", "confirm_responsible": "Responsable"},
            headers=self.csrf_headers,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(carpas_app.load_data()[0]["reviews"], [])
        self.assertEqual(carpas_app.SUPABASE_CLIENT.storage.files, {})


if __name__ == "__main__":
    unittest.main()
