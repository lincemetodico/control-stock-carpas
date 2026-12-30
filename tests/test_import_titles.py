import io
import re
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook
from openpyxl.drawing.image import Image as ExcelImage
from PIL import Image as PillowImage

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
        self.client.get("/").close()
        with self.client.session_transaction() as browser_session:
            self.csrf_headers = {
                "X-CSRF-Token": browser_session["_csrf_token"],
            }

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
            headers=self.csrf_headers,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/api/carpas").json[0]["title"], "Carpa 12")

    def test_import_reports_embedded_photo_size_limit_without_saving_carpa(self):
        workbook = Workbook()
        workbook.active.title = "Carpa 12"
        file_content = io.BytesIO()
        workbook.save(file_content)
        file_content.seek(0)
        large_photo = b"x" * (carpas_app.MAX_PHOTO_BYTES + 1)

        with patch.object(
            carpas_app,
            "iter_embedded_images",
            return_value=[("carpa-12", ".png", large_photo)],
        ):
            response = self.client.post(
                "/api/import",
                data={"file": (file_content, "inventario.xlsx")},
                content_type="multipart/form-data",
                headers=self.csrf_headers,
            )

        self.assertEqual(response.status_code, 400)
        self.assertIn("12 MB", response.json["error"])
        self.assertEqual(self.client.get("/api/carpas").json, [])

    def test_import_streams_embedded_photos_from_read_only_workbook(self):
        workbook = Workbook()
        workbook.active.title = "Carpa 12"
        image_bytes = io.BytesIO()
        PillowImage.new("RGB", (4, 4), "green").save(image_bytes, format="PNG")
        image_bytes.seek(0)
        workbook.active.add_image(ExcelImage(image_bytes), "A1")
        file_content = io.BytesIO()
        workbook.save(file_content)
        file_content.seek(0)

        response = self.client.post(
            "/api/import",
            data={"file": (file_content, "inventario.xlsx")},
            content_type="multipart/form-data",
            headers=self.csrf_headers,
        )

        self.assertEqual(response.status_code, 200)
        imported_carpa = self.client.get("/api/carpas").json[0]
        self.assertEqual(imported_carpa["title"], "Carpa 12")
        self.assertEqual(len(imported_carpa["photos"]), 1)
        photo_response = self.client.get(imported_carpa["photos"][0]["url"])
        self.assertEqual(photo_response.status_code, 200)
        photo_response.close()

    def test_import_handles_worksheet_without_dimension_metadata(self):
        workbook = Workbook()
        workbook.active.title = "Carpa 12"
        workbook.active["A1"] = "Rama"
        workbook.active["A2"] = "Scout"
        original_file = io.BytesIO()
        workbook.save(original_file)
        original_file.seek(0)
        file_content = io.BytesIO()
        with zipfile.ZipFile(original_file) as source, zipfile.ZipFile(
            file_content, "w"
        ) as target:
            for name in source.namelist():
                contents = source.read(name)
                if name == "xl/worksheets/sheet1.xml":
                    contents = re.sub(rb"<dimension[^>]*/>", b"", contents)
                target.writestr(name, contents)
        file_content.seek(0)

        response = self.client.post(
            "/api/import",
            data={"file": (file_content, "inventario.xlsx")},
            content_type="multipart/form-data",
            headers=self.csrf_headers,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            self.client.get("/api/carpas").json[0]["general"]["rama"], "Scout"
        )

    def test_import_rejects_a_second_workbook_while_one_is_processing(self):
        with carpas_app.IMPORT_LOCK:
            response = self.client.post("/api/import", headers=self.csrf_headers)

        self.assertEqual(response.status_code, 409)
        self.assertIn("Ya se está procesando", response.json["error"])

    def test_import_title_only_trims_surrounding_whitespace(self):
        self.assertEqual(carpas_app.normalized_sheet_title("  Carpa 12  "), "Carpa 12")
        self.assertEqual(
            carpas_app.normalized_sheet_title("Carpa Iglú 12"),
            "Carpa Iglú 12",
        )


if __name__ == "__main__":
    unittest.main()
