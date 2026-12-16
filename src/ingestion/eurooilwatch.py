
import logging
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


# --------------------------------------------------
# PROJECT IMPORTS
# --------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SRC_ROOT = PROJECT_ROOT / "src"

if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from common.hashing import sha256_bytes, sha256_text
from common.metadata import (
    create_collection_metadata,
    normalize_url,
    write_json,
)


# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

OUTPUT_ROOT = PROJECT_ROOT / "data" / "raw" / "eurooilwatch"

SOURCE_URL = "https://eurooilwatch.com/refineries"

HEADERS = {
    "User-Agent": (
        "RefineryOutageIntelligence/1.0 "
        "(educational research)"
    )
}

TIMEOUT = 60

DATE_PATTERN = re.compile(
    r"\b\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4}\b"
)

SEVERITY_LEVELS = [
    "critical",
    "high",
    "elevated",
    "normal",
]


# --------------------------------------------------
# HELPERS
# --------------------------------------------------

def utc_now():
    return datetime.now(timezone.utc).isoformat()


def create_session():
    """Create HTTP session with retry handling."""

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


def extract_date(text):
    match = DATE_PATTERN.search(text or "")
    return match.group(0) if match else None


def get_publisher(url):
    hostname = urlparse(url).hostname or ""
    return hostname.removeprefix("www.")


def is_internal_url(url):
    hostname = urlparse(url).hostname or ""

    return (
        not hostname
        or hostname.lower() == "eurooilwatch.com"
        or hostname.lower().endswith(".eurooilwatch.com")
    )


def extract_severity(text):
    """Extract the displayed EuroOilWatch severity label."""

    for level in SEVERITY_LEVELS:
        if re.search(rf"\b{level}\b", text or "", re.I):
            return level

    return None


def find_article_container(link):
    """
    Find the closest plausible article/card container.

    Prefer semantic article/list elements or elements whose
    class/id indicates a card or article. Fall back to the
    original five-level ancestor approach.
    """

    current = link

    for _ in range(6):
        if current is None:
            break

        if getattr(current, "name", None) in ["article", "li"]:
            return current

        classes = " ".join(current.get("class", []))
        element_id = current.get("id", "")

        marker = f"{classes} {element_id}".lower()

        if any(
            term in marker
            for term in ["article", "card", "item", "headline", "story"]
        ):
            return current

        current = current.parent

    # Fallback: retain the previous collector's behaviour.
    current = link

    for _ in range(5):
        if current.parent:
            current = current.parent
        else:
            break

    return current


def extract_article_record(link, collected_at):
    """Extract one article record from an external link."""

    headline = link.get_text(" ", strip=True)

    article_url = urljoin(
        SOURCE_URL,
        link.get("href", "")
    )

    if is_internal_url(article_url):
        return None, "internal_link"

    if len(headline) < 15:
        return None, "short_headline"

    normalized_url = normalize_url(article_url)

    container = find_article_container(link)
    item_text = container.get_text(" ", strip=True)

    severity = extract_severity(item_text)

    publisher = get_publisher(article_url)

    excerpt = item_text[:3000] if item_text else None

    content_hash = sha256_text(
        f"{headline}\n{excerpt or ''}"
    )

    metadata = create_collection_metadata(
        source_name="eurooilwatch",
        source_url=article_url,
        content_hash=content_hash,
        record_type="news_article",
        identity=normalized_url
    )

    record = {
        **metadata,
        "source_page": SOURCE_URL,
        "headline": headline,
        "publisher": publisher,
        "publication_date": extract_date(item_text),
        "article_url": article_url,
        "normalized_url": normalized_url,
        "excerpt": excerpt,
        "severity": severity,
    }

    # Use one timestamp for every record in this collection run.
    record["collected_at_utc"] = collected_at

    return record, None


def save_jsonl(file_path, records):
    with file_path.open("w", encoding="utf-8") as file:
        for record in records:
            import json

            file.write(
                json.dumps(
                    record,
                    ensure_ascii=False,
                    default=str
                ) + "\n"
            )


# --------------------------------------------------
# MAIN
# --------------------------------------------------

def main():

    timestamp = datetime.now(
        timezone.utc
    ).strftime("%Y%m%d_%H%M%S")

    run_dir = OUTPUT_ROOT / timestamp
    run_dir.mkdir(parents=True, exist_ok=True)

    logging.basicConfig(
        filename=run_dir / "collection.log",
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
        encoding="utf-8"
    )

    collected_at = utc_now()

    summary = {
        "source_name": "eurooilwatch",
        "source_url": SOURCE_URL,
        "collected_at_utc": collected_at,
        "collection_status": "failed",
        "http_status": None,
        "html_sha256": None,
        "links_inspected": 0,
        "articles_extracted": 0,
        "duplicate_links": 0,
        "internal_links_skipped": 0,
        "short_headlines_skipped": 0,
        "other_links_skipped": 0,
        "warnings": [],
        "error": None,
    }

    html_file = run_dir / "refinery_page.html"
    jsonl_file = run_dir / "eurooilwatch_articles.jsonl"

    session = create_session()

    try:

        print("Fetching EuroOilWatch refinery feed...")

        response = session.get(
            SOURCE_URL,
            timeout=TIMEOUT
        )

        response.raise_for_status()

        summary["http_status"] = response.status_code

        html_content = response.content

        # Preserve original HTML snapshot.
        html_file.write_bytes(html_content)

        summary["html_sha256"] = sha256_bytes(html_content)
        summary["html_size_bytes"] = len(html_content)

        soup = BeautifulSoup(
            html_content,
            "html.parser"
        )

        records = []
        seen_urls = set()

        links = soup.find_all("a", href=True)

        summary["links_inspected"] = len(links)

        for link in links:

            record, skip_reason = extract_article_record(
                link,
                collected_at
            )

            if skip_reason == "internal_link":
                summary["internal_links_skipped"] += 1
                continue

            if skip_reason == "short_headline":
                summary["short_headlines_skipped"] += 1
                continue

            if skip_reason:
                summary["other_links_skipped"] += 1
                continue

            normalized_url = record["normalized_url"]

            if normalized_url in seen_urls:
                summary["duplicate_links"] += 1
                continue

            seen_urls.add(normalized_url)
            records.append(record)

        # Save normalized article records.
        save_jsonl(jsonl_file, records)

        summary["articles_extracted"] = len(records)
        summary["collection_status"] = "success"

        if not records:
            summary["warnings"].append(
                "No external article links were extracted. "
                "Inspect the saved HTML and review the parser."
            )

        # Record severity counts for source-level diagnostics.
        summary["severity_counts"] = {
            level: sum(
                1 for record in records
                if record["severity"] == level
            )
            for level in SEVERITY_LEVELS
        }

        # Record missing fields.
        summary["missing_publication_dates"] = sum(
            1 for record in records
            if not record["publication_date"]
        )

        summary["missing_excerpts"] = sum(
            1 for record in records
            if not record["excerpt"]
        )

        summary["outputs"] = {
            "html_snapshot": html_file.name,
            "articles": jsonl_file.name,
            "log": "collection.log",
        }

    except Exception as error:

        summary["error"] = str(error)

        logging.exception(
            "EuroOilWatch collection failed"
        )

        print(f"ERROR: {error}")

    finally:
        session.close()

        summary["completed_at_utc"] = utc_now()

        write_json(
            run_dir / "collection_summary.json",
            summary
        )

    # --------------------------------------------------
    # PRINT RESULTS
    # --------------------------------------------------

    print("\n" + "=" * 55)
    print("EUROOILWATCH COLLECTION COMPLETE")
    print("=" * 55)

    print(f"Status: {summary['collection_status']}")
    print(f"HTTP status: {summary['http_status']}")
    print(f"Links inspected: {summary['links_inspected']}")
    print(f"Articles extracted: {summary['articles_extracted']}")
    print(f"Duplicate links: {summary['duplicate_links']}")
    print(
        "Internal links skipped:",
        summary["internal_links_skipped"]
    )

    print(f"\nHTML snapshot: {html_file}")
    print(f"JSONL output: {jsonl_file}")
    print(f"Output directory: {run_dir}")

    if summary["error"]:
        print(f"\nCollection error: {summary['error']}")

    if summary["articles_extracted"]:
        print("\nSample headlines:")

        for record in records[:5]:
            print(f"- {record['headline']}")

    else:
        print(
            "\nNo external article links were detected. "
            "Inspect the saved HTML before changing the parser."
        )


if __name__ == "__main__":
    main()
