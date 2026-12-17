"""Безопасная обработка изображений чата."""

from __future__ import annotations

import base64
import binascii
import io
import re
import uuid
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

BASE_DIR = Path(__file__).resolve().parent.parent
UPLOAD_ROOT = BASE_DIR / "static" / "upload" / "chat"
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_IMAGE_PIXELS = 25_000_000
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP", "GIF"}

# Ограничение Pillow от decompression bomb. Ниже дополнительно проверяем размер.
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS


def update_file(user: int | str, file_data: str) -> str:
    """Сохраняет Base64-картинку и возвращает URL для <img src>."""
    if not isinstance(file_data, str) or not file_data:
        raise ValueError("Изображение не передано")

    # Поддерживаем как чистый Base64, так и data:image/...;base64,...
    if file_data.startswith("data:"):
        header, separator, file_data = file_data.partition(",")
        if not separator or ";base64" not in header:
            raise ValueError("Некорректный Data URL")

    # Раннее ограничение длины защищает от огромных строк до декодирования.
    if len(file_data) > ((MAX_IMAGE_BYTES + 2) // 3) * 4 + 8:
        raise ValueError("Изображение превышает 5 МБ")
    try:
        raw = base64.b64decode(file_data, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("Некорректные данные Base64") from exc

    if not raw or len(raw) > MAX_IMAGE_BYTES:
        raise ValueError("Размер изображения должен быть от 1 байта до 5 МБ")

    try:
        with Image.open(io.BytesIO(raw)) as source:
            if source.format not in ALLOWED_FORMATS:
                raise ValueError("Разрешены только JPEG, PNG, WEBP и GIF")
            if source.width * source.height > MAX_IMAGE_PIXELS:
                raise ValueError("Слишком большое разрешение изображения")
            source.verify()

        # Повторно открываем после verify(), нормализуем ориентацию и формат.
        with Image.open(io.BytesIO(raw)) as source:
            source.seek(0)  # Для GIF сохраняем первый кадр.
            image = ImageOps.exif_transpose(source).convert("RGB")
            image.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
            safe_user = re.sub(r"[^A-Za-z0-9_-]", "_", str(user))[:64] or "user"
            directory = UPLOAD_ROOT / safe_user
            directory.mkdir(parents=True, exist_ok=True)
            filename = f"{uuid.uuid4().hex}.webp"
            destination = directory / filename
            image.save(destination, format="WEBP", quality=85, method=6)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError("Файл не является корректным изображением") from exc

    # Статика смонтирована как /static в main.py.
    return f"/static/upload/chat/{safe_user}/{filename}"
