import hmac
import json
import hashlib
import io
import mimetypes
import os
import posixpath
import re
import secrets
from threading import Lock
import unicodedata
import uuid
import zipfile
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlparse
from xml.etree import ElementTree

from gotrue.errors import AuthApiError, AuthRetryableError
from flask import (
    Flask,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    send_from_directory,
    session,
    url_for,
)
from openpyxl import Workbook, load_workbook
from openpyxl.drawing.image import Image as ExcelImage
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException
from PIL import Image as PillowImage, UnidentifiedImageError
from supabase import create_client
from storage3.exceptions import StorageApiError
from waitress import serve
from werkzeug.utils import secure_filename


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("CARPAS_DATA_DIR") or BASE_DIR / "data").resolve()
DB_PATH = DATA_DIR / "carpas_db.json"
UPLOAD_DIR = Path(
    os.environ.get("CARPAS_UPLOAD_DIR") or BASE_DIR / "static" / "uploads" / "carpas"
).resolve()
MAX_UPLOAD_BYTES = 50 * 1024 * 1024
MAX_PHOTO_BYTES = 12 * 1024 * 1024
APP_ENV = os.environ.get("APP_ENV", "development").lower()
SECRET_KEY = os.environ.get("SECRET_KEY")
SUPABASE_URL = os.environ.get("SUPABASE_URL", "").strip()
SUPABASE_SERVICE_ROLE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
SUPABASE_AUTH_KEY = os.environ.get("SUPABASE_AUTH_KEY", "").strip()
SUPABASE_BUCKET = os.environ.get("SUPABASE_BUCKET", "carpa-photos").strip()
AUTH_ENABLED = bool(SUPABASE_AUTH_KEY)
IS_PRODUCTION = APP_ENV == "production"

if bool(SUPABASE_URL) != bool(SUPABASE_SERVICE_ROLE_KEY):
    raise RuntimeError("Configura SUPABASE_URL y SUPABASE_SERVICE_ROLE_KEY juntos.")
if bool(SUPABASE_URL) != bool(SUPABASE_AUTH_KEY):
    raise RuntimeError("Configura SUPABASE_URL y SUPABASE_AUTH_KEY juntos.")
if IS_PRODUCTION and not SECRET_KEY:
    raise RuntimeError("Configura SECRET_KEY para proteger las sesiones.")
if IS_PRODUCTION and not SUPABASE_URL:
    raise RuntimeError("Configura Supabase para conservar los datos en el alojamiento gratuito.")
if IS_PRODUCTION and not SUPABASE_AUTH_KEY:
    raise RuntimeError("Configura SUPABASE_AUTH_KEY para exigir inicio de sesión.")

SUPABASE_CLIENT = (
    create_client(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY) if SUPABASE_URL else None
)

ALLOWED_PHOTO_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}
IMAGE_EXTENSIONS = {
    "JPEG": ".jpg", "PNG": ".png", "GIF": ".gif", "WEBP": ".webp", "BMP": ".bmp"
}
EXCLUDED_COVER_IMAGE_SIZE = (391, 370)
EXCLUDED_COVER_IMAGE_PIXEL_SHA256 = "3f683b03e6108ecea2c312d4f7e6abc3fa0a609d910694709179b1afda6b16cd"

app = Flask(__name__)
IMPORT_LOCK = Lock()
app.config.update(
    SECRET_KEY=SECRET_KEY or secrets.token_hex(32),
    MAX_CONTENT_LENGTH=MAX_UPLOAD_BYTES,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=IS_PRODUCTION,
)


def csrf_token():
    token = session.get("_csrf_token")
    if token is None:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


app.jinja_env.globals["csrf_token"] = csrf_token


@app.before_request
def require_authentication():
    if request.endpoint in {
        "health_check",
        "service_worker",
    } or (request.endpoint in {"login", "signup"} and request.method == "GET"):
        return None
    if request.endpoint == "static" and not request.path.startswith(
        "/static/uploads/carpas/"
    ):
        return None
    if (
        AUTH_ENABLED
        and request.endpoint not in {"login", "signup"}
        and not session.get("authenticated")
    ):
        if request.path.startswith("/api/"):
            return jsonify(error="Inicia sesión para continuar."), 401
        return redirect(url_for("login", next=request.full_path))
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        expected = session.get("_csrf_token", "")
        supplied = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token", "")
        if not expected or not supplied or not hmac.compare_digest(supplied, expected):
            return jsonify(error="La solicitud no superó la validación de seguridad."), 400
    return None


def load_data():
    if SUPABASE_CLIENT:
        response = (
            SUPABASE_CLIENT.table("carpa_inventory")
            .select("data")
            .eq("id", 1)
            .limit(1)
            .execute()
        )
        rows = response.data
        value = rows[0]["data"] if rows else []
        if not isinstance(value, list):
            raise ValueError("La base remota no contiene una lista de carpas.")
        return value
    if not DB_PATH.exists():
        return []
    with DB_PATH.open("r", encoding="utf-8") as file:
        value = json.load(file)
    if not isinstance(value, list):
        raise ValueError("El archivo de datos no contiene una lista de carpas.")
    return value


def save_data(carpas):
    if SUPABASE_CLIENT:
        SUPABASE_CLIENT.table("carpa_inventory").upsert(
            {"id": 1, "data": carpas}
        ).execute()
        return
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    temporary_path = DB_PATH.with_suffix(".tmp")
    with temporary_path.open("w", encoding="utf-8") as file:
        json.dump(carpas, file, ensure_ascii=False, indent=2)
    os.replace(temporary_path, DB_PATH)


def normalize_text(value):
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def is_nomenclature_token(value):
    return bool(re.fullmatch(r"(?:[A-Z]\.){2,}[A-Z]\.?", str(value or "").strip().upper()))


def normalized_sheet_title(value):
    title = str(value or "").strip()
    return title or "Carpa sin nombre"


def make_id(title, existing_ids):
    normalized_title = normalize_text(title)
    numeric_title = re.fullmatch(r"carpa(?:\s+iglu)?\s+(\d+)", normalized_title)
    base = (
        "carpa-" + numeric_title.group(1)
        if numeric_title
        else re.sub(r"[^a-z0-9]+", "-", normalized_title).strip("-") or "carpa"
    )
    candidate = base
    suffix = 2
    while candidate in existing_ids:
        candidate = "{}-{}".format(base, suffix)
        suffix += 1
    return candidate


def cell_text(value):
    if value is None:
        return ""
    if isinstance(value, (datetime, date)):
        return value.strftime("%Y-%m-%d")
    return str(value).strip()


def is_valid_review_date(value):
    try:
        date.fromisoformat(str(value or "").strip())
        return True
    except ValueError:
        return False


def normalized_review_date(value):
    if isinstance(value, (datetime, date)):
        return cell_text(value)
    text = str(value or "").strip()
    if is_valid_review_date(text):
        return text
    for date_format in ("%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(text, date_format).date().isoformat()
        except ValueError:
            continue
    return ""


FIELD_ALIASES = {
    "rama": ("rama",),
    "color": ("color es", "colores", "color"),
    "people": ("cant de per", "cant per", "cantidad de personas", "personas"),
    "stakes": ("estacas",),
    "guylines": ("vientos",),
    "poles": ("parantes", "varillas"),
    "accessories": ("accesorios",),
    "nomenclature": ("nomenclatura", "tipo", "modelo"),
}
CONTROL_LABELS = {
    "fecha", "responsable", "tiene", "faltan", "sobran", "observaciones", "observacion"
}
GENERAL_LABELS = CONTROL_LABELS | {
    normalize_text(alias) for aliases in FIELD_ALIASES.values() for alias in aliases
}


def label_value(sheet, aliases):
    normalized_aliases = {normalize_text(alias) for alias in aliases}
    is_nomenclature_field = "nomenclatura" in normalized_aliases
    for row in sheet.iter_rows():
        for column_index, cell in enumerate(row):
            text = normalize_text(cell.value)
            label = next((alias for alias in normalized_aliases if text == alias), None)
            if label is None:
                continue
            for offset in range(1, 4):
                candidate_column = column_index + offset
                if candidate_column >= len(row):
                    break
                candidate = row[candidate_column]
                if candidate.value not in (None, ""):
                    if normalize_text(candidate.value) in GENERAL_LABELS:
                        break
                    if not is_nomenclature_field and is_nomenclature_token(candidate.value):
                        continue
                    return cell_text(candidate.value)
            if sheet.max_row is None or cell.row < sheet.max_row:
                below = sheet.cell(cell.row + 1, cell.column).value
                if (below not in (None, "") and normalize_text(below) not in GENERAL_LABELS
                        and (is_nomenclature_field or not is_nomenclature_token(below))):
                    return cell_text(below)
    return ""


def number_value(value):
    match = re.search(r"-?\d+(?:[.,]\d+)?", str(value or ""))
    if not match:
        return 0
    try:
        number = float(match.group(0).replace(",", "."))
        return int(number) if number.is_integer() else number
    except ValueError:
        return 0


def find_labeled_value(row, aliases):
    wanted = {normalize_text(alias) for alias in aliases}
    for index, cell in enumerate(row):
        if normalize_text(cell.value) in wanted:
            for candidate in row[index + 1:index + 4]:
                if candidate.value not in (None, ""):
                    if normalize_text(candidate.value) in GENERAL_LABELS:
                        break
                    return cell_text(candidate.value)
    return ""


def extract_reviews(sheet):
    reviews = []
    rows = list(sheet.iter_rows())

    # Read review tables whose column headers contain Fecha and Responsable.
    for row_index, row in enumerate(rows):
        headers = [normalize_text(cell.value) for cell in row]
        date_columns = [index for index, value in enumerate(headers) if value == "fecha"]
        responsible_columns = [index for index, value in enumerate(headers) if value == "responsable"]
        if not date_columns or not responsible_columns:
            continue

        date_column = date_columns[0]
        next_header = next(
            (index for index in range(row_index + 1, len(rows))
             if any(normalize_text(cell.value) == "fecha" for cell in rows[index])),
            len(rows),
        )
        data_start = row_index + 1
        table_headers = headers
        groups = [""] * len(headers)
        current_group = ""
        for column_index, header in enumerate(headers):
            if header in ("estacas", "parantes", "vientos"):
                current_group = header
            if current_group:
                groups[column_index] = current_group
        if data_start < len(rows):
            child_headers = [normalize_text(cell.value) for cell in rows[data_start]]
            if any(value in ("tiene", "faltan", "sobran") for value in child_headers):
                table_headers = [
                    child or (headers[index] if index < len(headers) else "")
                    for index, child in enumerate(child_headers)
                ]
                data_start += 1
        for data_row in rows[data_start:next_header]:
            if date_column >= len(data_row):
                continue
            review_date = normalized_review_date(data_row[date_column].value)
            if not review_date:
                continue
            values = {}
            for column_index, header in enumerate(table_headers):
                group = groups[column_index] if column_index < len(groups) else ""
                label = header or group
                if "tiene" in label:
                    label = "tiene"
                elif "faltan" in label:
                    label = "faltan"
                elif "sobran" in label:
                    label = "sobran"
                if column_index >= len(data_row):
                    continue
                value = cell_text(data_row[column_index].value)
                if not value:
                    continue
                if label == "responsable":
                    values["responsible"] = value
                elif label in ("observaciones", "observacion"):
                    values["observations"] = value
                elif label == "tiene":
                    if group == "estacas":
                        values["stakes_has"] = number_value(value)
                    elif group == "parantes":
                        values["poles_has"] = number_value(value)
                    elif group == "vientos":
                        values["guylines_has"] = number_value(value)
                elif label == "faltan":
                    if group == "estacas":
                        values["stakes_missing"] = number_value(value)
                    elif group == "parantes":
                        values["poles_missing"] = number_value(value)
                    elif group == "vientos":
                        values["guylines_missing"] = number_value(value)
                elif label == "sobran" and group == "estacas":
                    values["stakes_extra"] = number_value(value)
            review = {
                "date": review_date,
                "responsible": values.get("responsible", ""),
                "stakes_has": values.get("stakes_has", 0),
                "stakes_missing": values.get("stakes_missing", 0),
                "stakes_extra": values.get("stakes_extra", 0),
                "poles_has": values.get("poles_has", 0),
                "poles_missing": values.get("poles_missing", 0),
                "guylines_has": values.get("guylines_has", 0),
                "guylines_missing": values.get("guylines_missing", 0),
                "observations": values.get("observations", ""),
            }
            reviews.append(review)

    # Also support worksheets laid out as labeled blocks rather than tables.
    if not reviews:
        date_cells = []
        for row_index, row in enumerate(rows):
            for column_index, cell in enumerate(row):
                if normalize_text(cell.value) == "fecha":
                    date_cells.append((row_index, column_index))
        for start_index, (row_index, column_index) in enumerate(date_cells):
            end_row = date_cells[start_index + 1][0] if start_index + 1 < len(date_cells) else len(rows)
            section = rows[row_index:end_row]
            date_value = ""
            if column_index + 1 < len(rows[row_index]):
                date_value = normalized_review_date(rows[row_index][column_index + 1].value)
            if not date_value and row_index + 1 < len(rows):
                date_value = normalized_review_date(rows[row_index + 1][column_index].value)
            if not date_value:
                continue
            values = {}
            for row in section:
                for name, aliases in (
                    ("responsible", ("responsable",)),
                    ("observations", ("observaciones", "observacion")),
                    ("stakes_has", ("tiene estacas",)),
                    ("stakes_missing", ("faltan estacas",)),
                    ("stakes_extra", ("sobran estacas",)),
                    ("poles_has", ("tiene parantes",)),
                    ("poles_missing", ("faltan parantes",)),
                    ("guylines_has", ("tiene vientos",)),
                    ("guylines_missing", ("faltan vientos",)),
                ):
                    value = find_labeled_value(row, aliases)
                    if value:
                        values[name] = number_value(value) if name.endswith(("_has", "_missing", "_extra")) else value
            reviews.append({
                "date": date_value,
                "responsible": values.get("responsible", ""),
                "stakes_has": values.get("stakes_has", 0),
                "stakes_missing": values.get("stakes_missing", 0),
                "stakes_extra": values.get("stakes_extra", 0),
                "poles_has": values.get("poles_has", 0),
                "poles_missing": values.get("poles_missing", 0),
                "guylines_has": values.get("guylines_has", 0),
                "guylines_missing": values.get("guylines_missing", 0),
                "observations": values.get("observations", ""),
            })
    return reviews


def relationship_map(archive, rels_path):
    if rels_path not in archive.namelist():
        return {}
    root = ElementTree.fromstring(archive.read(rels_path))
    namespace = {"r": "http://schemas.openxmlformats.org/package/2006/relationships"}
    return {
        relationship.attrib["Id"]: relationship.attrib["Target"]
        for relationship in root.findall("r:Relationship", namespace)
    }


def package_path(base_path, target):
    if target.startswith("/"):
        return posixpath.normpath(target.lstrip("/"))
    return posixpath.normpath(posixpath.join(posixpath.dirname(base_path), target))


def iter_embedded_images(file_bytes, sheet_titles, carpa_ids):
    workbook_ns = {
        "main": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
        "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    }
    drawing_ns = {
        "xdr": "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing",
        "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
        "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    }
    with zipfile.ZipFile(file_bytes) as archive:
        workbook_root = ElementTree.fromstring(archive.read("xl/workbook.xml"))
        workbook_rels = relationship_map(archive, "xl/_rels/workbook.xml.rels")
        sheet_paths = {}
        for sheet in workbook_root.findall("main:sheets/main:sheet", workbook_ns):
            target = workbook_rels.get(sheet.attrib.get("{" + workbook_ns["r"] + "}id"))
            if target:
                sheet_paths[sheet.attrib["name"]] = package_path("xl/workbook.xml", target)

        for sheet_title, carpa_id in zip(sheet_titles, carpa_ids):
            worksheet_path = sheet_paths.get(sheet_title)
            if not worksheet_path:
                continue
            worksheet_root = ElementTree.fromstring(archive.read(worksheet_path))
            drawing = worksheet_root.find("main:drawing", workbook_ns)
            if drawing is None:
                continue
            drawing_target = relationship_map(
                archive,
                posixpath.join(posixpath.dirname(worksheet_path), "_rels",
                               posixpath.basename(worksheet_path) + ".rels"),
            ).get(drawing.attrib.get("{" + workbook_ns["r"] + "}id"))
            if not drawing_target:
                continue
            drawing_path = package_path(worksheet_path, drawing_target)
            drawing_root = ElementTree.fromstring(archive.read(drawing_path))
            image_rels = relationship_map(
                archive,
                posixpath.join(posixpath.dirname(drawing_path), "_rels",
                               posixpath.basename(drawing_path) + ".rels"),
            )
            for blip in drawing_root.findall(".//a:blip", drawing_ns):
                target = image_rels.get(blip.attrib.get("{" + drawing_ns["r"] + "}embed"))
                if not target:
                    continue
                image_path = package_path(drawing_path, target)
                extension = Path(image_path).suffix.lower()
                if extension not in ALLOWED_PHOTO_EXTENSIONS or image_path not in archive.namelist():
                    continue
                yield carpa_id, extension, archive.read(image_path)


def is_excluded_cover_image(image_bytes):
    with PillowImage.open(io.BytesIO(image_bytes)) as image:
        if image.size != EXCLUDED_COVER_IMAGE_SIZE:
            return False
        rgb_image = image.convert("RGB")
        image_hash = hashlib.sha256(rgb_image.tobytes()).hexdigest()
    return image_hash == EXCLUDED_COVER_IMAGE_PIXEL_SHA256


def photo_storage_path(carpa_id, photo_url):
    photo_path = urlparse(photo_url or "").path
    expected_prefix = "/static/uploads/carpas/{}/".format(carpa_id)
    if not photo_path.startswith(expected_prefix):
        return None
    filename = posixpath.basename(photo_path)
    if not filename or filename in {".", ".."}:
        return None
    return "{}/{}".format(carpa_id, filename)


def remove_photo(carpa_id, photo_url):
    storage_path = photo_storage_path(carpa_id, photo_url)
    if not storage_path:
        return
    if SUPABASE_CLIENT:
        SUPABASE_CLIENT.storage.from_(SUPABASE_BUCKET).remove([storage_path])
    else:
        (UPLOAD_DIR / carpa_id / Path(storage_path).name).unlink(missing_ok=True)


def remove_imported_photos(photos):
    for carpa_id, photo in photos:
        try:
            remove_photo(carpa_id, photo["url"])
        except (OSError, StorageApiError):
            app.logger.exception("No se pudo limpiar una foto de una importación fallida.")


def save_photo(carpa_id, filename, content, source="upload"):
    extension = Path(filename or "").suffix.lower()
    if extension not in ALLOWED_PHOTO_EXTENSIONS:
        raise ValueError("Formato de imagen no permitido. Usa JPG, PNG, GIF, WEBP o BMP.")
    if len(content) > MAX_PHOTO_BYTES:
        raise ValueError("Cada imagen debe pesar 12 MB o menos.")
    try:
        with PillowImage.open(io.BytesIO(content)) as image:
            if image.width * image.height > 40_000_000:
                raise ValueError("La imagen supera el límite de resolución permitido.")
            image_format = image.format
            image.verify()
    except (UnidentifiedImageError, OSError) as error:
        raise ValueError("El archivo seleccionado no es una imagen válida.") from error
    extension = IMAGE_EXTENSIONS.get(image_format)
    if not extension:
        raise ValueError("El formato real de la imagen no es compatible.")
    safe_name = secure_filename(Path(filename).stem)[:48] or "foto"
    stored_name = "{}-{}{}".format(safe_name, uuid.uuid4().hex[:8], extension)
    storage_path = "{}/{}".format(carpa_id, stored_name)
    if SUPABASE_CLIENT:
        SUPABASE_CLIENT.storage.from_(SUPABASE_BUCKET).upload(
            path=storage_path,
            file=content,
            file_options={
                "content-type": mimetypes.guess_type(stored_name)[0] or "application/octet-stream",
                "upsert": "false",
            },
        )
    else:
        folder = UPLOAD_DIR / carpa_id
        folder.mkdir(parents=True, exist_ok=True)
        (folder / stored_name).write_bytes(content)
    return {
        "name": Path(filename).name,
        "url": "/static/uploads/carpas/{}/{}".format(carpa_id, stored_name),
        "source": source,
    }


def parse_nonnegative(value, field_name):
    text = str(value or "").strip()
    if not text:
        return 0
    try:
        number = int(text)
    except ValueError as error:
        raise ValueError("{} debe ser un número entero.".format(field_name)) from error
    if number < 0:
        raise ValueError("{} no puede ser negativo.".format(field_name))
    return number


def build_carpa_from_sheet(sheet, carpa_id):
    title = normalized_sheet_title(sheet.title)
    general = {}
    for key, aliases in FIELD_ALIASES.items():
        value = label_value(sheet, aliases)
        general[key] = number_value(value) if key in {"people", "stakes", "guylines", "poles", "accessories"} else value
    if not general["nomenclature"]:
        for row in sheet.iter_rows():
            for cell in row:
                match = re.search(r"(?<![A-Z])(?:[A-Z]\.){2,}[A-Z]\.?(?![A-Z])",
                                  str(cell.value or "").upper())
                if match:
                    general["nomenclature"] = match.group(0)
                    break
            if general["nomenclature"]:
                break
    return {
        "id": carpa_id,
        "title": title,
        "general": general,
        "description": "",
        "reviews": extract_reviews(sheet),
        "photos": [],
        "cover_photo": None,
        "markers": [],
    }


@app.get("/")
def index():
    return render_template(
        "index.html",
        auth_enabled=AUTH_ENABLED,
        storage_label="Datos guardados en Supabase" if SUPABASE_CLIENT
        else "Datos guardados localmente",
    )


@app.get("/healthz")
def health_check():
    return "ok"


@app.get("/sw.js")
def service_worker():
    response = send_from_directory(
        app.static_folder, "sw.js", mimetype="application/javascript"
    )
    response.headers["Cache-Control"] = "no-cache"
    response.headers["Service-Worker-Allowed"] = "/"
    return response


@app.route("/login", methods=["GET", "POST"])
def login():
    if not AUTH_ENABLED:
        return redirect(url_for("index"))
    if session.get("authenticated"):
        return redirect(url_for("index"))

    next_url = request.values.get("next", "")
    parsed_next = urlparse(next_url)
    if (
        not next_url.startswith("/")
        or next_url.startswith("//")
        or parsed_next.scheme
        or parsed_next.netloc
        or "\\" in next_url
    ):
        next_url = url_for("index")

    error = None
    status_code = 200
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        try:
            auth_response = create_client(
                SUPABASE_URL, SUPABASE_AUTH_KEY
            ).auth.sign_in_with_password({"email": email, "password": password})
        except AuthApiError:
            error = "No se pudo iniciar sesión. Revisa tu correo y contraseña."
            status_code = 401
        except AuthRetryableError:
            app.logger.exception("Supabase Auth no está disponible para iniciar sesión.")
            error = "El servicio de acceso no está disponible. Intenta de nuevo."
            status_code = 503
        else:
            if auth_response.user is None:
                app.logger.error("Supabase Auth respondió sin un usuario.")
                error = "No se pudo completar el inicio de sesión. Intenta de nuevo."
                status_code = 502
            else:
                session.clear()
                session["authenticated"] = True
                session["user_id"] = auth_response.user.id
                session["_csrf_token"] = secrets.token_urlsafe(32)
                return redirect(next_url)

    return render_template("login.html", error=error, next_url=next_url), status_code


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if not AUTH_ENABLED:
        return redirect(url_for("index"))
    if session.get("authenticated"):
        return redirect(url_for("index"))

    error = None
    message = None
    status_code = 200
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        if len(password) < 8:
            error = "La contraseña debe tener al menos 8 caracteres."
            status_code = 400
        else:
            try:
                auth_response = create_client(
                    SUPABASE_URL, SUPABASE_AUTH_KEY
                ).auth.sign_up({"email": email, "password": password})
            except AuthApiError:
                error = "No se pudo crear la cuenta. Revisa el correo y vuelve a intentarlo."
                status_code = 400
            except AuthRetryableError:
                app.logger.exception("Supabase Auth no está disponible para registrarse.")
                error = "El servicio de registro no está disponible. Intenta de nuevo."
                status_code = 503
            else:
                if auth_response.user is None:
                    app.logger.error("Supabase Auth respondió sin un usuario al registrarse.")
                    error = "No se pudo completar el registro. Intenta de nuevo."
                    status_code = 502
                elif auth_response.session is None:
                    message = (
                        "La cuenta fue creada. Revisa tu correo para confirmar la dirección; "
                        "después podrás iniciar sesión."
                    )
                else:
                    session.clear()
                    session["authenticated"] = True
                    session["user_id"] = auth_response.user.id
                    session["_csrf_token"] = secrets.token_urlsafe(32)
                    return redirect(url_for("index"))

    return render_template("signup.html", error=error, message=message), status_code


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login") if AUTH_ENABLED else url_for("index"))


@app.get("/static/uploads/carpas/<path:filename>")
def uploaded_photo(filename):
    if SUPABASE_CLIENT:
        parts = filename.split("/")
        if len(parts) != 2 or any(part in {"", ".", ".."} for part in parts):
            return jsonify(error="No se encontró la foto solicitada."), 404
        content = SUPABASE_CLIENT.storage.from_(SUPABASE_BUCKET).download(filename)
        mimetype = mimetypes.guess_type(parts[-1])[0] or "application/octet-stream"
        return send_file(io.BytesIO(content), mimetype=mimetype, download_name=parts[-1])
    return send_from_directory(UPLOAD_DIR, filename)


@app.get("/api/carpas")
def list_carpas():
    return jsonify(load_data())


@app.delete("/api/carpas/<carpa_id>")
def delete_carpa(carpa_id):
    carpas = load_data()
    carpa = next((item for item in carpas if item["id"] == carpa_id), None)
    if carpa is None:
        return jsonify(error="No se encontró la carpa solicitada."), 404

    payload = request.get_json(silent=True) or {}
    if payload.get("confirm_title") != carpa.get("title"):
        return jsonify(error="La confirmación no coincide con el título de la carpa."), 400

    upload_root = UPLOAD_DIR.resolve()
    carpa_folder = (UPLOAD_DIR / carpa_id).resolve()
    if carpa_folder.parent != upload_root:
        return jsonify(error="La ubicación de las fotos de esta carpa no es válida."), 400

    expected_prefix = "/static/uploads/carpas/{}/".format(carpa_id)
    photo_paths = set()
    for photo in carpa.get("photos", []):
        url_path = urlparse(photo.get("url", "")).path
        if not url_path.startswith(expected_prefix):
            continue
        filename = url_path.rsplit("/", 1)[-1]
        if not filename:
            continue
        photo_path = carpa_folder / filename
        if photo_path.parent.resolve() != carpa_folder:
            return jsonify(error="La ubicación de una foto de esta carpa no es válida."), 400
        photo_paths.add(photo_path)

    failed_photos = []
    if SUPABASE_CLIENT and photo_paths:
        SUPABASE_CLIENT.storage.from_(SUPABASE_BUCKET).remove(
            ["{}/{}".format(carpa_id, path.name) for path in photo_paths]
        )
    else:
        for photo_path in photo_paths:
            try:
                if photo_path.is_file() or photo_path.is_symlink():
                    photo_path.unlink()
            except OSError:
                failed_photos.append(photo_path.name)
    save_data([item for item in carpas if item["id"] != carpa_id])

    result = {"message": "La carpa se eliminó correctamente."}
    if failed_photos:
        result["warning"] = (
            "La carpa se eliminó, pero no se pudieron borrar estas fotos: "
            + ", ".join(failed_photos)
        )
    return jsonify(result)


@app.post("/api/import")
def import_workbook():
    if not IMPORT_LOCK.acquire(blocking=False):
        return jsonify(error="Ya se está procesando un Excel. Espera a que termine."), 409
    try:
        return process_import_workbook()
    finally:
        IMPORT_LOCK.release()


def process_import_workbook():
    uploaded = request.files.get("file")
    if uploaded is None or not uploaded.filename:
        return jsonify(error="Selecciona un archivo .xlsx para importar."), 400
    if Path(uploaded.filename).suffix.lower() != ".xlsx":
        return jsonify(error="El archivo debe tener formato .xlsx."), 400
    content = uploaded.read()
    if not content:
        return jsonify(error="El archivo seleccionado está vacío."), 400
    try:
        workbook = load_workbook(
            filename=io.BytesIO(content), data_only=True, read_only=True
        )
    except (ValueError, zipfile.BadZipFile, KeyError, InvalidFileException) as error:
        return jsonify(error="No se pudo leer el Excel: {}".format(error)), 400

    existing = load_data()
    used_ids = {carpa["id"] for carpa in existing}
    new_carpas = []
    sheet_titles = []
    carpa_ids = []
    try:
        for sheet in workbook.worksheets:
            carpa_id = make_id(normalized_sheet_title(sheet.title), used_ids)
            used_ids.add(carpa_id)
            carpa = build_carpa_from_sheet(sheet, carpa_id)
            new_carpas.append(carpa)
            sheet_titles.append(sheet.title)
            carpa_ids.append(carpa_id)
    finally:
        workbook.close()

    carpas_by_id = {carpa["id"]: carpa for carpa in new_carpas}
    photo_counts = {carpa["id"]: 0 for carpa in new_carpas}
    imported_photos = []
    try:
        for carpa_id, extension, image_bytes in iter_embedded_images(
            io.BytesIO(content), sheet_titles, carpa_ids
        ):
            carpa = carpas_by_id[carpa_id]
            photo_counts[carpa_id] += 1
            photo = save_photo(
                carpa_id,
                "excel-{}{}".format(photo_counts[carpa_id], extension),
                image_bytes,
                source="excel",
            )
            imported_photos.append((carpa_id, photo))
            carpa["photos"].append(photo)
            if carpa["cover_photo"] is None and not is_excluded_cover_image(image_bytes):
                carpa["cover_photo"] = photo["url"]
        save_data(existing + new_carpas)
    except (KeyError, zipfile.BadZipFile, ElementTree.ParseError) as error:
        remove_imported_photos(imported_photos)
        return jsonify(error="No se pudieron procesar las imágenes del Excel: {}".format(error)), 400
    except ValueError as error:
        remove_imported_photos(imported_photos)
        return jsonify(error="No se pudo importar el Excel: {}".format(error)), 400
    except StorageApiError:
        remove_imported_photos(imported_photos)
        app.logger.exception("Falló el almacenamiento remoto durante la importación del Excel.")
        return jsonify(
            error="No se pudieron guardar las fotos del Excel en Supabase Storage. "
            "Verifica el bucket y vuelve a intentar."
        ), 502
    imported_count = len(new_carpas)
    message = (
        "Se agregó 1 carpa nueva."
        if imported_count == 1
        else "Se agregaron {} carpas nuevas.".format(imported_count)
    )
    return jsonify(
        message=message,
        imported=imported_count,
        photos=sum(len(carpa["photos"]) for carpa in new_carpas),
    )


@app.post("/api/carpas")
def create_carpa():
    title = str(request.form.get("title") or "").strip()
    if not title:
        return jsonify(error="Indica un nombre o número para la carpa."), 400
    carpas = load_data()
    carpa_id = make_id(title, {carpa["id"] for carpa in carpas})
    try:
        general = {
            "people": parse_nonnegative(request.form.get("people"), "Cantidad de personas"),
            "stakes": parse_nonnegative(request.form.get("stakes"), "Estacas"),
        }
        review_stakes_has = parse_nonnegative(
            request.form.get("review_stakes_has"), "Estacas que tiene"
        )
    except ValueError as error:
        return jsonify(error=str(error)), 400
    observations = request.form.get("observations", "").strip()
    reviews = []
    if (observations or request.form.get("review_date") or request.form.get("responsible")
            or request.form.get("review_stakes_has")):
        review_date = request.form.get("review_date", "").strip() or date.today().isoformat()
        if not is_valid_review_date(review_date):
            return jsonify(error="La fecha de revisión no es válida."), 400
        reviews.append({
            "date": review_date,
            "responsible": request.form.get("responsible", "").strip(),
            "stakes_has": review_stakes_has,
            "stakes_missing": max(0, general["stakes"] - review_stakes_has),
            "observations": observations,
        })
    carpa = {
        "id": carpa_id,
        "title": title,
        "general": general,
        "description": request.form.get("description", "").strip(),
        "reviews": reviews,
        "photos": [],
        "cover_photo": None,
        "markers": [],
    }
    try:
        for photo in request.files.getlist("photos"):
            if photo and photo.filename:
                carpa["photos"].append(save_photo(carpa_id, photo.filename, photo.read()))
    except ValueError as error:
        for saved_photo in carpa["photos"]:
            remove_photo(carpa_id, saved_photo["url"])
        return jsonify(error=str(error)), 400
    carpas.append(carpa)
    save_data(carpas)
    return jsonify(carpa), 201


@app.put("/api/carpas/<carpa_id>/cover")
def update_cover_photo(carpa_id):
    carpas = load_data()
    carpa = next((item for item in carpas if item["id"] == carpa_id), None)
    if carpa is None:
        return jsonify(error="No se encontró la carpa solicitada."), 404
    payload = request.get_json(silent=True) or {}
    photo_url = payload.get("photo_url")
    if photo_url is not None and photo_url not in {
        photo.get("url") for photo in carpa.get("photos", [])
    }:
        return jsonify(error="Selecciona una foto asociada a esta carpa."), 400
    carpa["cover_photo"] = photo_url
    save_data(carpas)
    return jsonify(carpa)


@app.patch("/api/carpas/<carpa_id>")
def update_carpa(carpa_id):
    carpas = load_data()
    carpa = next((item for item in carpas if item["id"] == carpa_id), None)
    if carpa is None:
        return jsonify(error="No se encontró la carpa solicitada."), 404
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict) or not payload:
        return jsonify(error="Indica los datos que quieres actualizar."), 400
    if not {"title", "general", "description"}.intersection(payload):
        return jsonify(error="No hay campos compatibles para actualizar."), 400

    if "title" in payload:
        title = str(payload.get("title") or "").strip()
        if not title:
            return jsonify(error="El título de la carpa no puede quedar vacío."), 400
        carpa["title"] = title

    if "general" in payload:
        incoming_general = payload["general"]
        if (not isinstance(incoming_general, dict)
                or not {"people", "stakes"}.intersection(incoming_general)):
            return jsonify(error="Indica la cantidad de personas o las estacas esperadas."), 400
        general = dict(carpa.get("general") or {})
        try:
            for key, label in (("people", "Cantidad de personas"), ("stakes", "Estacas esperadas")):
                if key in incoming_general:
                    general[key] = parse_nonnegative(incoming_general[key], label)
        except ValueError as error:
            return jsonify(error=str(error)), 400
        carpa["general"] = general

    if "description" in payload:
        if not isinstance(payload["description"], str):
            return jsonify(error="La descripción debe ser texto."), 400
        carpa["description"] = payload["description"].strip()

    save_data(carpas)
    return jsonify(carpa)


@app.post("/api/carpas/<carpa_id>/reviews")
def add_review(carpa_id):
    carpas = load_data()
    carpa = next((item for item in carpas if item["id"] == carpa_id), None)
    if carpa is None:
        return jsonify(error="No se encontró la carpa solicitada."), 404
    payload = request.get_json(silent=True)
    if payload is None:
        payload = request.form
    review_date = str(payload.get("date") or date.today().isoformat()).strip()
    if not is_valid_review_date(review_date):
        return jsonify(error="La fecha de revisión no es válida."), 400
    review = {
        "date": review_date,
        "responsible": str(payload.get("responsible") or "").strip(),
        "stakes_has": 0, "stakes_missing": 0,
        "observations": str(payload.get("observations") or "").strip(),
    }
    try:
        review["stakes_has"] = parse_nonnegative(
            payload.get("stakes_has"), "Estacas que tiene"
        )
    except ValueError as error:
        return jsonify(error=str(error)), 400
    review["stakes_missing"] = max(
        0, number_value(carpa.get("general", {}).get("stakes")) - review["stakes_has"]
    )
    saved_photos = []
    try:
        for uploaded in request.files.getlist("photos"):
            if uploaded and uploaded.filename:
                saved_photos.append(
                    save_photo(carpa_id, uploaded.filename, uploaded.read(), source="review")
                )
    except ValueError as error:
        for photo in saved_photos:
            remove_photo(carpa_id, photo["url"])
        return jsonify(error=str(error)), 400
    review["photos"] = saved_photos
    carpa.setdefault("reviews", []).append(review)
    carpa.setdefault("photos", []).extend(saved_photos)
    save_data(carpas)
    return jsonify(review), 201


@app.delete("/api/carpas/<carpa_id>/reviews/<int:review_index>")
def delete_review(carpa_id, review_index):
    carpas = load_data()
    carpa = next((item for item in carpas if item["id"] == carpa_id), None)
    if carpa is None:
        return jsonify(error="No se encontró la carpa solicitada."), 404

    reviews = carpa.get("reviews", [])
    if review_index >= len(reviews):
        return jsonify(error="No se encontró la revisión solicitada."), 404

    review = reviews[review_index]
    payload = request.get_json(silent=True) or {}
    if (payload.get("confirm_date") != review.get("date")
            or payload.get("confirm_responsible") != (review.get("responsible") or "")):
        return jsonify(error="La confirmación no coincide con la revisión."), 400

    review_photos = review.get("photos", [])
    photo_urls = {
        photo["url"] for photo in review_photos
        if isinstance(photo, dict) and isinstance(photo.get("url"), str)
    }
    remaining_photo_urls = {
        photo["url"]
        for index, other_review in enumerate(reviews)
        if index != review_index
        for photo in other_review.get("photos", [])
        if isinstance(photo, dict) and isinstance(photo.get("url"), str)
    }
    removed_photo_urls = photo_urls - remaining_photo_urls

    carpa["reviews"].pop(review_index)
    carpa["photos"] = [
        photo for photo in carpa.get("photos", [])
        if photo.get("url") not in removed_photo_urls
    ]
    if carpa.get("cover_photo") in removed_photo_urls:
        carpa["cover_photo"] = None
    carpa["markers"] = [
        marker for marker in carpa.get("markers", [])
        if marker.get("photo") not in removed_photo_urls
    ]
    save_data(carpas)

    failed_photos = []
    for photo_url in removed_photo_urls:
        try:
            remove_photo(carpa_id, photo_url)
        except (OSError, StorageApiError):
            app.logger.exception("No se pudo borrar una foto de revisión.")
            failed_photos.append(photo_url.rsplit("/", 1)[-1])

    result = {"message": "La revisión se eliminó correctamente."}
    if failed_photos:
        result["warning"] = (
            "La revisión se eliminó, pero no se pudieron borrar estas fotos: "
            + ", ".join(failed_photos)
        )
    return jsonify(result)


@app.post("/api/carpas/<carpa_id>/markers")
def save_marker(carpa_id):
    carpas = load_data()
    carpa = next((item for item in carpas if item["id"] == carpa_id), None)
    if carpa is None:
        return jsonify(error="No se encontró la carpa solicitada."), 404
    payload = request.get_json(silent=True) or {}
    marker_id = str(payload.get("id") or "")
    markers = carpa.setdefault("markers", [])
    if payload.get("delete"):
        carpa["markers"] = [marker for marker in markers if marker["id"] != marker_id]
        save_data(carpas)
        return jsonify(ok=True)
    try:
        x = float(payload.get("x"))
        y = float(payload.get("y"))
    except (TypeError, ValueError):
        return jsonify(error="Las coordenadas del marcador no son válidas."), 400
    description = str(payload.get("description") or "").strip()
    if not description:
        return jsonify(error="Escribe una descripción para el marcador."), 400
    if not 0 <= x <= 100 or not 0 <= y <= 100:
        return jsonify(error="Las coordenadas deben estar entre 0 y 100."), 400
    photo = str(payload.get("photo") or "")
    expected_prefix = "/static/uploads/carpas/{}/".format(carpa_id)
    if photo and not urlparse(photo).path.startswith(expected_prefix):
        return jsonify(error="La foto del marcador no pertenece a esta carpa."), 400
    marker = next((item for item in markers if item["id"] == marker_id), None)
    if marker is None:
        marker = {
            "id": uuid.uuid4().hex, "x": x, "y": y, "description": description, "photo": photo
        }
        markers.append(marker)
    else:
        marker.update({"x": x, "y": y, "description": description, "photo": photo or marker.get("photo", "")})
    save_data(carpas)
    return jsonify(marker)


@app.get("/export.xlsx")
def export_workbook():
    carpas = load_data()
    workbook = Workbook()
    workbook.remove(workbook.active)
    used_titles = set()
    for carpa in carpas:
        title = re.sub(r"[\[\]:*?/\\]", "-", carpa.get("title", "Carpa"))[:31].strip("' ") or "Carpa"
        base_title = title
        suffix = 2
        while title.lower() in used_titles:
            ending = "-{}".format(suffix)
            title = base_title[:31 - len(ending)] + ending
            suffix += 1
        used_titles.add(title.lower())
        sheet = workbook.create_sheet(title)
        sheet.append(["Datos generales", ""])
        for key, label in (
            ("people", "Cantidad de personas"),
            ("stakes", "Estacas totales esperadas"),
        ):
            sheet.append([label, carpa.get("general", {}).get(key, "")])
        sheet.append(["Descripción", carpa.get("description", "")])
        for _ in range(6):
            sheet.append([])
        sheet.append(["Revisiones"])
        review_headers = ["Fecha", "Responsable", "Estacas que tiene", "Observaciones"]
        sheet.append(review_headers)
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="173B37")
        for row in sheet.iter_rows():
            for cell in row:
                cell.alignment = Alignment(vertical="top", wrap_text=True)
        for column, width in {"A": 28, "B": 28, "C": 24, "D": 28}.items():
            sheet.column_dimensions[column].width = width
        photo_prefix = "/static/uploads/carpas/{}/".format(carpa.get("id", ""))
        image_index = 0
        for photo in carpa.get("photos", []):
            photo_url = urlparse(photo.get("url", "")).path
            if not photo_url.startswith(photo_prefix):
                continue
            if SUPABASE_CLIENT:
                storage_path = photo_storage_path(carpa.get("id", ""), photo_url)
                if not storage_path:
                    continue
                image_source = io.BytesIO(
                    SUPABASE_CLIENT.storage.from_(SUPABASE_BUCKET).download(storage_path)
                )
            else:
                photo_path = UPLOAD_DIR / carpa.get("id", "") / Path(photo_url).name
                if not photo_path.is_file():
                    continue
                image_source = str(photo_path)
            image = ExcelImage(image_source)
            scale = min(1, 220 / image.width, 170 / image.height)
            image.width = int(image.width * scale)
            image.height = int(image.height * scale)
            column = get_column_letter(5 + image_index)
            sheet.column_dimensions[column].width = 32
            image.anchor = "{}2".format(column)
            sheet.add_image(image)
            image_index += 1
        sheet.freeze_panes = "A13"

    output = io.BytesIO()
    workbook.save(output)
    output.seek(0)
    return send_file(
        output,
        as_attachment=True,
        download_name="Carpas_Iglu_actualizadas.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@app.errorhandler(413)
def file_too_large(_error):
    return jsonify(error="El archivo supera el límite de 50 MB."), 413


if __name__ == "__main__":
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    host = "0.0.0.0" if IS_PRODUCTION else "127.0.0.1"
    port = int(os.environ.get("PORT", "5000"))
    serve(app, host=host, port=port, threads=2)
