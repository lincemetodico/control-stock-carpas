import io
import sys
import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))
import app as carpas_app


class ImportTitleTests(unittest.TestCase):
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
        self.client = carpas_app.app.test_client()

    def tearDown(self):
        carpas_app.DATA_DIR, carpas_app.DB_PATH, carpas_app.UPLOAD_DIR = self.original_paths
        self.temporary_directory.cleanup()

    def test_import_preserves_sheet_name_without_adding_iglu(self):
        workbook = Workbook()
        workbook.active.title = "Carpa 12"
        file_content = io.BytesIO()
        workbook.save(file_content)
        file_content.seek(0)

        response = self.client.post(
            "/api/import",
            data={"file": (file_content, "inventario.xlsx")},
            content_type="multipart/form-data",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/api/carpas").json[0]["title"], "Carpa 12")

    def test_import_title_only_trims_surrounding_whitespace(self):
        self.assertEqual(carpas_app.normalized_sheet_title("  Carpa 12  "), "Carpa 12")
        self.assertEqual(
            carpas_app.normalized_sheet_title("Carpa Iglú 12"),
            "Carpa Iglú 12",
        )


if __name__ == "__main__":
    unittest.main()
