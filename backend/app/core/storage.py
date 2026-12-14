from pathlib import Path
import re
from fastapi import HTTPException
from app.core.config import settings

def stored_file_path(storage_key: str | None) -> str:
    if not storage_key or not re.fullmatch(r"[0-9a-f-]{36}\.[a-z0-9]+", storage_key):
        raise HTTPException(409, "Original file cannot be identified safely; upload this document again")
    root = Path(settings.upload_dir).resolve()
    path = (root / storage_key).resolve()
    if not path.is_relative_to(root):
        raise HTTPException(400, "Invalid document storage path")
    return str(path)


def remove_stored_file(storage_key: str | None) -> None:
    if storage_key:
        Path(stored_file_path(storage_key)).unlink(missing_ok=True)
