#TO Download the csv's from refinery tracker website
from pathlib import Path
from datetime import datetime, timezone
import csv
import hashlib
import json

import requests


# Project root: refinery-outage-intelligence/
PROJECT_ROOT = Path(__file__).resolve().parents[2]

OUTPUT_DIR = PROJECT_ROOT / "data" / "raw" / "refinery_tracker"

BASE_URL = "https://refinerytracker.com/data"

DATASETS = {
    "outage_events": f"{BASE_URL}/outage-events.csv",
    "refineries": f"{BASE_URL}/refineries.csv",
    "incidents": f"{BASE_URL}/incidents.csv",
}

def download_csv(session, name, url, run_dir):
    print(f"\nDownloading: {name}")

    response = session.get(url, timeout=60)
    response.raise_for_status()

    content = response.content

    if not content:
        raise ValueError(f"{name}: downloaded file is empty")

    # Catch an HTML error page returned instead of a CSV.
    beginning = content[:500].lstrip().lower()
    if beginning.startswith(b"<!doctype html") or beginning.startswith(b"<html"):
        raise ValueError(f"{name}: received HTML instead of CSV")

    # Check that the file is readable as CSV.
    text_content = content.decode("utf-8-sig")
    reader = csv.reader(text_content.splitlines())
    headers = next(reader, None)

    if not headers:
        raise ValueError(f"{name}: CSV has no header row")

    row_count = sum(1 for _ in reader)

    # Preserve the original downloaded bytes.
    output_file = run_dir / f"{name}.csv"
    output_file.write_bytes(content)

    file_hash = hashlib.sha256(content).hexdigest()

    print(f"Saved: {output_file}")
    print(f"Rows: {row_count}")
    print(f"SHA256: {file_hash}")

    return {
        "dataset": name,
        "source_url": url,
        "file_path": str(output_file.relative_to(PROJECT_ROOT)),
        "downloaded_at_utc": datetime.now(timezone.utc).isoformat(),
        "row_count": row_count,
        "columns": headers,
        "sha256": file_hash,
        "file_size_bytes": len(content),
    }


def main():
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = OUTPUT_DIR / timestamp
    run_dir.mkdir(parents=True, exist_ok=True)

    session = requests.Session()
    session.headers.update({
        "User-Agent": "RefineryOutageIntelligence/0.1 (educational project)"
    })

    results = []

    for name, url in DATASETS.items():
        try:
            metadata = download_csv(session, name, url, run_dir)
            results.append(metadata)
        except Exception as error:
            print(f"ERROR downloading {name}: {error}")

    summary = {
        "source": "Refinery Tracker",
        "source_website": "https://refinerytracker.com",
        "collected_at_utc": datetime.now(timezone.utc).isoformat(),
        "datasets_downloaded": len(results),
        "datasets_expected": len(DATASETS),
        "results": results,
    }

    summary_file = run_dir / "collection_summary.json"
    summary_file.write_text(
        json.dumps(summary, indent=4),
        encoding="utf-8"
    )

    print("\n--------------------------------")
    print("REFINERY TRACKER COLLECTION DONE")
    print("--------------------------------")
    print(f"Successful downloads: {len(results)}/{len(DATASETS)}")
    print(f"Output folder: {run_dir}")

    if len(results) != len(DATASETS):
        print("Some downloads failed. Check the errors above.")


if __name__ == "__main__":
    main()
