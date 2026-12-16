from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urlparse
import hashlib
import json
import re

import requests
from bs4 import BeautifulSoup


PROJECT_ROOT = Path(__file__).resolve().parents[2]

OUTPUT_DIR = PROJECT_ROOT / "data" / "raw" / "eurooilwatch"

SOURCE_URL = "https://eurooilwatch.com/refineries"

HEADERS = {
    "User-Agent": "RefineryOutageIntelligence/0.1 (educational research)"
}

DATE_PATTERN = re.compile(
    r"\b\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4}\b"
)


def sha256(content):
    return hashlib.sha256(content).hexdigest()


def extract_date(text):
    match = DATE_PATTERN.search(text)
    return match.group(0) if match else None


def get_publisher(url):
    hostname = urlparse(url).hostname or ""
    return hostname.removeprefix("www.")


def main():
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    run_dir = OUTPUT_DIR / timestamp
    run_dir.mkdir(parents=True, exist_ok=True)

    print("Fetching EuroOilWatch refinery feed...")

    response = requests.get(
        SOURCE_URL,
        headers=HEADERS,
        timeout=60
    )
    response.raise_for_status()

    html_content = response.content

    # Preserve the original source page.
    html_file = run_dir / "refinery_feed.html"
    html_file.write_bytes(html_content)

    soup = BeautifulSoup(html_content, "html.parser")

    records = []
    seen_urls = set()

    for link in soup.find_all("a", href=True):

        headline = link.get_text(" ", strip=True)
        article_url = requests.compat.urljoin(
            SOURCE_URL,
            link["href"]
        )

        hostname = urlparse(article_url).hostname or ""

        # Ignore navigation and internal EuroOilWatch links.
        if not hostname or hostname.endswith("eurooilwatch.com"):
            continue

        if len(headline) < 15:
            continue

        if article_url in seen_urls:
            continue

        seen_urls.add(article_url)

        # Walk up the HTML tree to collect the item's surrounding text.
        container = link

        for _ in range(5):
            if container.parent:
                container = container.parent

        item_text = container.get_text(" ", strip=True)

        # Capture any visible severity label.
        severity = None

        for level in ["critical", "high", "elevated", "normal"]:
            if re.search(rf"\b{level}\b", item_text, re.I):
                severity = level
                break

        record = {
            "source_name": "EuroOilWatch",
            "source_page": SOURCE_URL,
            "headline": headline,
            "publisher": get_publisher(article_url),
            "publication_date": extract_date(item_text),
            "article_url": article_url,
            "excerpt": item_text[:3000],
            "severity": severity,
            "collected_at_utc": datetime.now(
                timezone.utc
            ).isoformat(),
        }

        records.append(record)

    # Save normalized records as JSON Lines.
    jsonl_file = run_dir / "eurooilwatch_articles.jsonl"

    with jsonl_file.open("w", encoding="utf-8") as file:
        for record in records:
            file.write(json.dumps(record, ensure_ascii=False) + "\n")

    summary = {
        "source": "EuroOilWatch",
        "source_url": SOURCE_URL,
        "collected_at_utc": datetime.now(timezone.utc).isoformat(),
        "article_count": len(records),
        "html_file": html_file.name,
        "html_sha256": sha256(html_content),
        "jsonl_file": jsonl_file.name,
    }

    summary_file = run_dir / "collection_summary.json"

    summary_file.write_text(
        json.dumps(summary, indent=4),
        encoding="utf-8"
    )

    print("\n--------------------------------")
    print("EUROOILWATCH COLLECTION COMPLETE")
    print("--------------------------------")
    print(f"Articles extracted: {len(records)}")
    print(f"HTML snapshot: {html_file}")
    print(f"JSONL output: {jsonl_file}")

    if records:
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
