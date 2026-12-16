import hashlib
import json
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def normalize_url(url):
    """Normalize URLs for comparison without removing meaningful query parameters."""
    if not url:
        return None

    parts = urlsplit(url.strip())

    return urlunsplit((
        parts.scheme.lower(),
        parts.netloc.lower(),
        parts.path.rstrip("/"),
        parts.query,
        ""  # Remove fragment
    ))


def generate_document_id(source_name, source_record_id=None, identity=None):
    """
    Generate a deterministic ID.

    Prefer the publisher/source's own record ID.
    Otherwise use a stable identity such as a normalized URL.
    """
    if source_record_id:
        identity_value = str(source_record_id)
    elif identity:
        identity_value = str(identity)
    else:
        raise ValueError(
            "A source_record_id or stable identity is required"
        )

    raw_value = f"{source_name}:{identity_value}"

    return hashlib.sha256(
        raw_value.encode("utf-8")
    ).hexdigest()


def create_collection_metadata(
    source_name,
    source_record_id=None,
    source_url=None,
    content_hash=None,
    record_type=None,
    identity=None
):
    """Create the common metadata envelope."""

    return {
        "document_id": generate_document_id(
            source_name=source_name,
            source_record_id=source_record_id,
            identity=identity or normalize_url(source_url)
        ),
        "source_name": source_name,
        "source_record_id": (
            str(source_record_id) if source_record_id is not None else None
        ),
        "source_url": normalize_url(source_url),
        "collected_at_utc": utc_now(),
        "content_hash": content_hash,
        "record_type": record_type
    }


def write_json(path, data):
    """Write JSON with UTF-8 encoding."""
    from pathlib import Path

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    with path.open("w", encoding="utf-8") as file:
        json.dump(data, file, indent=2, ensure_ascii=False, default=str)
