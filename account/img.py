import re
import shutil
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

from PIL import Image, UnidentifiedImageError
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException

from config.settings import BASE_DIR


UPLOAD_ROOT = (BASE_DIR / "static" / "upload").resolve()
ALLOWED_MODELS = frozenset({"user", "item", "rent", "service"})
ALLOWED_EXT = frozenset({".png", ".jpg", ".jpeg"})
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
# Глобальный предел Pillow: обрывает decompression bomb до decode.
Image.MAX_IMAGE_PIXELS = 25_000_000

_SEGMENT_RE = re.compile(r"^[a-z0-9][a-z0-9@._+-]{0,120}$")


def _safe_segment(value: str, label: str) -> str:
    text = str(value or "").strip().lower()
    if text in {".", ".."} or "/" in text or "\\" in text or not _SEGMENT_RE.fullmatch(text):
        raise HTTPException(400, f"Некорректное значение: {label}")
    return text


def _safe_id(id_fle) -> str:
    try:
        value = int(id_fle)
    except (TypeError, ValueError):
        raise HTTPException(400, "Некорректный id") from None
    if value < 0:
        raise HTTPException(400, "Некорректный id")
    return str(value)


def _contained(path: Path) -> Path:
    resolved = path.resolve()
    if not resolved.is_relative_to(UPLOAD_ROOT):
        raise HTTPException(400, "Некорректный путь к файлу")
    return resolved


def _web_path(path: Path) -> str:
    rel = path.resolve().relative_to(UPLOAD_ROOT)
    return "/static/upload/" + rel.as_posix()


async def _read_limited(upload) -> bytes:
    size = getattr(upload, "size", None)
    if isinstance(size, int) and size > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Файл слишком большой")
    # UploadFile.read — async API Starlette. file.file.read() блокирует loop
    # и зависит от внутреннего SpooledTemporaryFile.
    data = await upload.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Файл слишком большой")
    if not data:
        raise HTTPException(400, "Пустой файл")
    return data


def _write_image(data: bytes, dest: Path, basewidth: int, ext: str) -> None:
    if not 16 <= basewidth <= 4096:
        raise ValueError("width")
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        with Image.open(BytesIO(data)) as probe:
            probe.verify()
        with Image.open(BytesIO(data)) as img:
            img.load()
            detected = (img.format or "").upper()
            if detected == "PNG" and ext != ".png":
                raise ValueError("format")
            if detected == "JPEG" and ext not in {".jpg", ".jpeg"}:
                raise ValueError("format")
            if detected not in {"PNG", "JPEG"}:
                raise ValueError("format")
            width_px, height_px = img.size
            if width_px <= 0 or height_px <= 0:
                raise ValueError("size")
            height = max(1, round(height_px * (basewidth / width_px)))
            if height > 8000:
                raise ValueError("size")
            resized = img.resize((basewidth, height), Image.Resampling.LANCZOS)
            if ext in {".jpg", ".jpeg"}:
                if resized.mode != "RGB":
                    resized = resized.convert("RGB")
                resized.save(dest, format="JPEG", quality=85, optimize=True)
            else:
                resized.save(dest, format="PNG", optimize=True)
    except Exception:
        dest.unlink(missing_ok=True)
        raise


def _stamp_name(ext: str) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    return f"{stamp}{ext}"


async def _store(data: bytes, directory: Path, ext: str, basewidth: int) -> str:
    directory = _contained(directory)
    file_path = _contained(directory / _stamp_name(ext))
    try:
        await run_in_threadpool(_write_image, data, file_path, basewidth, ext)
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise HTTPException(400, "Файл не является корректным png/jpg") from None
    return _web_path(file_path)


def _ext_of(upload) -> str:
    from pathlib import PurePosixPath

    ext = PurePosixPath(str(getattr(upload, "filename", "") or "")).suffix.lower()
    if ext not in ALLOWED_EXT:
        raise HTTPException(400, "Допустимы только png, jpg, jpeg")
    return ext


async def img_creat(request, file, mdl, id_fle, basewidth):
    """Web-путь /static/upload/{mdl}/{email}/{id}/..."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        raise HTTPException(401, "Требуется авторизация")
    email = _safe_segment(getattr(user, "email", ""), "email")
    model = _safe_segment(str(mdl), "mdl")
    if model not in ALLOWED_MODELS:
        raise HTTPException(400, "Некорректный раздел")
    ext = _ext_of(file)
    data = await _read_limited(file)
    directory = UPLOAD_ROOT / model / email / _safe_id(id_fle)
    return await _store(data, directory, ext, int(basewidth))


async def user_img_creat(file, email: str, basewidth: int) -> str:
    """Аватар. Каталог совпадает с тем, что ждёт шаблон: /static/upload/user/<email>/."""
    safe_email = _safe_segment(email, "email")
    ext = _ext_of(file)
    data = await _read_limited(file)
    directory = UPLOAD_ROOT / "user" / safe_email
    return await _store(data, directory, ext, int(basewidth))


async def del_user(email: str) -> None:
    """Удаляет загрузки и в новой раскладке, и в старой (item/img.py: upload/<email>)."""
    safe_email = _safe_segment(email, "email")
    targets = [
        UPLOAD_ROOT / "user" / safe_email,
        UPLOAD_ROOT / "item" / safe_email,
        UPLOAD_ROOT / "rent" / safe_email,
        UPLOAD_ROOT / "service" / safe_email,
        UPLOAD_ROOT / safe_email,
    ]

    def _remove() -> None:
        for target in targets:
            try:
                resolved = target.resolve()
            except OSError:
                continue
            if not resolved.is_relative_to(UPLOAD_ROOT) or resolved == UPLOAD_ROOT:
                continue
            if resolved.exists():
                shutil.rmtree(resolved, ignore_errors=True)

    await run_in_threadpool(_remove)


async def id_fle_delete(request) -> None:
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        raise HTTPException(401, "Требуется авторизация")
    await del_user(user.email)
