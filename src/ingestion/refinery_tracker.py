
import csv
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


# --------------------------------------------------
# PROJECT IMPORTS
# --------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SRC_ROOT = PROJECT_ROOT / "src"

if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from common.hashing import sha256_bytes
from common.metadata import write_json


# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

OUTPUT_ROOT = PROJECT_ROOT / "data" / "raw" / "refinery_tracker"

BASE_URL = "https://refinerytracker.com/data"

DATASETS = {
    "outage_events": f"{BASE_URL}/outage-events.csv",
    "refineries": f"{BASE_URL}/refineries.csv",
    "incidents": f"{BASE_URL}/incidents.csv",
}

HEADERS = {
    "User-Agent": (
        "RefineryOutageIntelligence/1.0 "
        "(educational research)"
    )
}

TIMEOUT = 60


# --------------------------------------------------
# HELPERS
# --------------------------------------------------

def utc_now():
    return datetime.now(timezone.utc).isoformat()


def create_session():
    """Create an HTTP session with retry handling."""

    session = requests.Session()
    session.headers.update(HEADERS)

    retry_strategy = Retry(
        total=3,
        connect=3,
        read=3,
        backoff_factor=2,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
    )

    adapter = HTTPAdapter(max_retries=retry_strategy)

    session.mount("https://", adapter)
    session.mount("http://", adapter)

    return session


def validate_csv(content, name):
    """
    Validate downloaded CSV bytes.

    Returns:
        headers: CSV column names
        row_count: Number of data rows
    """

    if not content:
        raise ValueError(
            f"{name}: downloaded file is empty"
        )

    # Detect an HTML error page instead of CSV.
    beginning = content[:500].lstrip().lower()

    if beginning.startswith(
        (b"<!doctype html", b"<html")
    ):
        raise ValueError(
            f"{name}: received HTML instead of CSV"
        )

    # Validate UTF-8 encoding.
    try:
        text_content = content.decode("utf-8-sig")

    except UnicodeDecodeError as error:
        raise ValueError(
            f"{name}: CSV is not valid UTF-8"
        ) from error

    # Parse CSV structure.
    reader = csv.reader(text_content.splitlines())

    headers = next(reader, None)

    if not headers or not any(
        header.strip() for header in headers
    ):
        raise ValueError(
            f"{name}: CSV has no valid header row"
        )

    # Check for completely empty header names.
    if any(not header.strip() for header in headers):
        raise ValueError(
            f"{name}: CSV contains an empty column name"
        )

    row_count = sum(1 for _ in reader)

    return headers, row_count


# --------------------------------------------------
# DATASET DOWNLOAD
# --------------------------------------------------

def download_csv(session, name, url, run_dir):

    print(f"\nDownloading: {name}")

    response = session.get(
        url,
        timeout=TIMEOUT
    )

    response.raise_for_status()

    content = response.content

    # Validate before saving.
    headers, row_count = validate_csv(
        content,
        name
    )

    # Preserve original downloaded bytes.
    output_file = run_dir / f"{name}.csv"
    output_file.write_bytes(content)

    file_hash = sha256_bytes(content)

    metadata = {
        "dataset": name,
        "source_name": "refinery_tracker",
        "source_url": url,
        "file_path": str(
            output_file.relative_to(PROJECT_ROOT)
        ),
        "downloaded_at_utc": utc_now(),
        "row_count": row_count,
        "columns": headers,
        "sha256": file_hash,
        "file_size_bytes": len(content),
        "http_status": response.status_code,
    }

    print(f"Saved: {output_file}")
    print(f"Rows: {row_count}")
    print(f"SHA256: {file_hash}")

    return metadata


# --------------------------------------------------
# MAIN COLLECTION
# --------------------------------------------------

def main():

    timestamp = datetime.now(
        timezone.utc
    ).strftime("%Y%m%dT%H%M%SZ")

    run_dir = OUTPUT_ROOT / timestamp
    run_dir.mkdir(
        parents=True,
        exist_ok=True
    )

    # Configure collection logging.
    logging.basicConfig(
        filename=run_dir / "collection.log",
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
        encoding="utf-8"
    )

    collected_at = utc_now()

    summary = {
        "source_name": "refinery_tracker",
        "source_website": "https://refinerytracker.com",
        "collected_at_utc": collected_at,
        "collection_status": "failed",
        "datasets_expected": len(DATASETS),
        "datasets_downloaded": 0,
        "results": [],
        "failures": [],
    }

    session = create_session()

    try:

        print("Starting Refinery Tracker collection...")

        for name, url in DATASETS.items():

            try:

                metadata = download_csv(
                    session,
                    name,
                    url,
                    run_dir
                )

                summary["results"].append(metadata)

                logging.info(
                    "Successfully collected %s: %s rows",
                    name,
                    metadata["row_count"]
                )

            except Exception as error:

                failure = {
                    "dataset": name,
                    "source_url": url,
                    "error": str(error),
                    "failed_at_utc": utc_now(),
                }

                summary["failures"].append(failure)

                logging.exception(
                    "Failed to collect dataset: %s",
                    name
                )

                print(
                    f"ERROR downloading {name}: {error}"
                )

    finally:

        session.close()

        summary["datasets_downloaded"] = len(
            summary["results"]
        )

        if summary["datasets_downloaded"] == len(DATASETS):
            summary["collection_status"] = "success"

        elif summary["datasets_downloaded"] > 0:
            summary["collection_status"] = "partial_success"

        summary["completed_at_utc"] = utc_now()

        summary["total_rows_downloaded"] = sum(
            item["row_count"]
            for item in summary["results"]
        )

        summary["outputs"] = {
            "collection_summary": "collection_summary.json",
            "log": "collection.log",
        }

        write_json(
            run_dir / "collection_summary.json",
            summary
        )

    # --------------------------------------------------
    # RESULTS
    # --------------------------------------------------

    print("\n" + "=" * 50)
    print("REFINERY TRACKER COLLECTION COMPLETE")
    print("=" * 50)

    print(
        f"Status: {summary['collection_status']}"
    )

    print(
        f"Successful downloads: "
        f"{summary['datasets_downloaded']}/"
        f"{summary['datasets_expected']}"
    )

    print(
        f"Total rows downloaded: "
        f"{summary['total_rows_downloaded']}"
    )

    print(f"Output folder: {run_dir}")

    if summary["failures"]:
        print("\nSome datasets failed:")

        for failure in summary["failures"]:
            print(
                f"- {failure['dataset']}: "
                f"{failure['error']}"
            )


if __name__ == "__main__":
    main()
