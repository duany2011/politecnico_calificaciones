from pathlib import Path

from flask import current_app
from vercel.blob import sync as blob
from werkzeug.security import safe_join


class PhotoStorageError(Exception):
    pass


def store_photo(filename, content):
    try:
        if current_app.config["PHOTO_STORAGE"] == "blob":
            blob.put_blob(
                f"profile_photos/{filename}", content,
                access="private", content_type="image/jpeg",
            )
        else:
            folder = Path(current_app.instance_path) / "profile_photos"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / filename).write_bytes(content)
    except (OSError, blob.BlobError) as exc:
        raise PhotoStorageError from exc


def read_photo(filename):
    folder = Path(current_app.instance_path) / "profile_photos"
    path = safe_join(folder.as_posix(), filename)
    if path is None or "/" in filename or "\\" in filename:
        raise FileNotFoundError

    try:
        if current_app.config["PHOTO_STORAGE"] == "blob":
            return blob.get_blob(f"profile_photos/{filename}", access="private").body
        return Path(path).read_bytes()
    except FileNotFoundError:
        raise
    except (OSError, blob.BlobError) as exc:
        raise PhotoStorageError from exc
