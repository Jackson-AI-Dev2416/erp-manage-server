import io
import uuid
from datetime import datetime
from pathlib import Path

from PIL import Image

from app.core.config import Settings

THUMB_LONG_EDGE = 280
THUMB_JPEG_QUALITY = 55


def resolve_base(settings: Settings) -> Path:
    return Path(settings.screen_capture_dir)


def relative_paths(user_id: uuid.UUID, captured_at: datetime, capture_id: uuid.UUID) -> tuple[str, str]:
    y, m, d = captured_at.year, captured_at.month, captured_at.day
    rel_dir = f"{user_id}/{y:04d}/{m:02d}/{d:02d}"
    base = f"{rel_dir}/{capture_id}"
    return f"{base}.jpg", f"{base}.thumb.jpg"


def save_jpeg_with_thumb(
    settings: Settings,
    jpeg_bytes: bytes,
    rel_file: str,
    rel_thumb: str,
) -> tuple[int, int]:
    base = resolve_base(settings)
    full_path = base / rel_file
    thumb_path = base / rel_thumb
    full_path.parent.mkdir(parents=True, exist_ok=True)

    full_path.write_bytes(jpeg_bytes)

    with Image.open(io.BytesIO(jpeg_bytes)) as img:
        img = img.convert("RGB")
        w, h = img.size
        thumb = img.copy()
        thumb.thumbnail((THUMB_LONG_EDGE, THUMB_LONG_EDGE), Image.Resampling.LANCZOS)
        thumb_path.parent.mkdir(parents=True, exist_ok=True)
        thumb.save(thumb_path, format="JPEG", quality=THUMB_JPEG_QUALITY, optimize=True)
    return w, h


def safe_resolve(settings: Settings, relative: str) -> Path | None:
    base = resolve_base(settings).resolve()
    target = (base / relative).resolve()
    if not str(target).startswith(str(base)):
        return None
    if not target.is_file():
        return None
    return target


def delete_files(settings: Settings, *relative_paths: str) -> None:
    base = resolve_base(settings)
    for rel in relative_paths:
        path = base / rel
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
