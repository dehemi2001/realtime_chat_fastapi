import io
import re
from pathlib import Path

import aiofiles
import shortuuid
from fastapi import UploadFile
from PIL import Image, UnidentifiedImageError

from app.config import get_settings

SAFE_FILENAME_RE = re.compile(r"[^a-zA-Z0-9._-]+")


class UploadValidationError(ValueError):
    pass


def _sanitize_filename(original: str | None) -> tuple[str, str]:
    name = Path(original or "upload").name
    stem = SAFE_FILENAME_RE.sub("_", Path(name).stem).strip("._") or "file"
    suffix = SAFE_FILENAME_RE.sub("", Path(name).suffix).lower()[:16]
    return stem[:80], suffix


async def save_upload_file(
    upload: UploadFile,
    subdir: str,
    *,
    images_only: bool = False,
) -> str:
    """Validate and asynchronously persist an uploaded file under MEDIA_DIR/<subdir>."""
    settings = get_settings()
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024

    data = await upload.read()
    if not data:
        raise UploadValidationError("Uploaded file is empty.")
    if len(data) > max_bytes:
        raise UploadValidationError(
            f"File size exceeds the {settings.MAX_UPLOAD_SIZE_MB} MB limit."
        )

    if images_only:
        try:
            with Image.open(io.BytesIO(data)) as img:
                img.verify()
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            raise UploadValidationError("Please upload a valid image file.") from exc

    stem, suffix = _sanitize_filename(upload.filename)
    unique_name = f"{stem}_{shortuuid.uuid()[:8]}{suffix}"

    target_dir = settings.MEDIA_DIR / subdir
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = target_dir / unique_name

    async with aiofiles.open(target_path, "wb") as f:
        await f.write(data)

    return f"{subdir}/{unique_name}"


def delete_media_file(rel_path: str | None) -> None:
    """Safely delete a previously uploaded file from MEDIA_DIR."""
    if not rel_path:
        return
    settings = get_settings()
    media_root = settings.MEDIA_DIR.resolve()
    candidate = (media_root / rel_path).resolve()
    try:
        candidate.relative_to(media_root)
    except ValueError:
        return
    if candidate.is_file():
        candidate.unlink(missing_ok=True)
