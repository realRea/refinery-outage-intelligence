import hashlib
from pathlib import Path


def sha256_bytes(data: bytes) -> str:
    """Return the SHA256 hash of bytes."""
    return hashlib.sha256(data).hexdigest()


def sha256_file(file_path: str | Path) -> str:
    """Calculate SHA256 without loading the entire file into memory."""
    digest = hashlib.sha256()

    with open(file_path, "rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)

    return digest.hexdigest()


def sha256_text(text: str) -> str:
    """Calculate SHA256 of UTF-8 text."""
    return sha256_bytes(text.encode("utf-8"))
