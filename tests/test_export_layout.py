import io
import sys
import tempfile
import unittest
from pathlib import Path

from openpyxl import load_workbook
from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))
import app as carpas_app


class ExportLayoutTests(unittest.TestCase):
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

        photo_folder = carpas_app.UPLOAD_DIR / "carpa-con-revisiones"
        photo_folder.mkdir(parents=True)
        photos = []
        for name, color in (("foto-1.png", "red"), ("foto-2.png", "blue")):
            Image.new("RGB", (100, 80), color).save(photo_folder / name)
            photos.append({
                "url": "/static/uploads/carpas/carpa-con-revisiones/" + name,
            })

        carpas_app.save_data([
            {
                "id": "carpa-con-revisiones",
                "title": "Carpa con revisiones",
                "general": {"people": 4, "stakes": 8},
                "description": "Descripción de prueba",
                "reviews": [
                    {
                        "date": "2026-12-10",
                        "responsible": "Responsable reciente",
                        "stakes_has": 7,
                        "observations": "Costura con problema",
                    },
                ],
                "photos": photos,
                "cover_photo": photos[0]["url"],
                "markers": [
                    {"photo": photos[0]["url"], "x": 20, "y": 30, "description": "Marca"},
                ],
            },
            {
                "id": "carpa-sin-revisiones",
                "title": "Carpa sin revisiones",
                "general": {"people": 2, "stakes": 4},
                "description": "",
                "reviews": [],
                "photos": [],
                "cover_photo": None,
                "markers": [],
            },
        ])

    def tearDown(self):
        carpas_app.DATA_DIR, carpas_app.DB_PATH, carpas_app.UPLOAD_DIR = self.original_paths
        self.temporary_directory.cleanup()

    def test_export_keeps_only_general_data_and_empty_review_headers(self):
        response = self.client.get("/export.xlsx")

        self.assertEqual(response.status_code, 200)
        workbook = load_workbook(io.BytesIO(response.data), data_only=True)
        sheet = workbook["Carpa con revisiones"]

        self.assertEqual(sheet["A1"].value, "Datos generales")
        self.assertEqual(sheet["A2"].value, "Cantidad de personas")
        self.assertEqual(sheet["B2"].value, 4)
        self.assertEqual(sheet["A3"].value, "Estacas totales esperadas")
        self.assertEqual(sheet["B3"].value, 8)
        self.assertEqual(sheet["A4"].value, "Descripción")
        self.assertEqual(sheet["B4"].value, "Descripción de prueba")
        self.assertEqual(sheet["A11"].value, "Revisiones")
        self.assertEqual(
            [sheet.cell(12, column).value for column in range(1, 5)],
            ["Fecha", "Responsable", "Estacas que tiene", "Observaciones"],
        )
        self.assertEqual(sheet.max_row, 12)
        self.assertIsNone(sheet["A13"].value)
        self.assertEqual(sheet.freeze_panes, "A13")

    def test_all_photos_are_embedded_horizontally_from_column_e_in_frozen_rows(self):
        response = self.client.get("/export.xlsx")
        workbook = load_workbook(io.BytesIO(response.data), data_only=True)
        sheet = workbook["Carpa con revisiones"]

        self.assertEqual(len(sheet._images), 2)
        self.assertEqual(
            [(image.anchor._from.col, image.anchor._from.row) for image in sheet._images],
            [(4, 1), (5, 1)],
        )
        self.assertTrue(all(image.anchor._from.row < 12 for image in sheet._images))

    def test_export_without_reviews_or_photos_has_no_rows_below_review_headers(self):
        response = self.client.get("/export.xlsx")
        workbook = load_workbook(io.BytesIO(response.data), data_only=True)
        sheet = workbook["Carpa sin revisiones"]

        self.assertEqual(sheet["A11"].value, "Revisiones")
        self.assertEqual(
            [sheet.cell(12, column).value for column in range(1, 5)],
            ["Fecha", "Responsable", "Estacas que tiene", "Observaciones"],
        )
        self.assertEqual(sheet.max_row, 12)
        self.assertEqual(len(sheet._images), 0)


if __name__ == "__main__":
    unittest.main()
