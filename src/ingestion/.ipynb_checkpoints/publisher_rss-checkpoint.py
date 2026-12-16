import csv
import hashlib
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

import feedparser
import requests


# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

FEEDS = {
    "gcaptain": "https://gcaptain.com/feed/",
    "splash247": "https://splash247.com/feed/",
    "maritime_executive": "https://www.maritime-executive.com/articles.rss",
    "hellenic_shipping_news": "https://www.hellenicshippingnews.com/feed/",
    "oilprice": "https://oilprice.com/rss/main",
    "world_oil": "https://www.worldoil.com/rss?feed=news",
}

PROJECT_ROOT = Path(__file__).resolve().parents[2]

OUTPUT_ROOT = PROJECT_ROOT / "data" / "raw" / "publisher_rss"

HEADERS = {
    "User-Agent": "RefineryOutageIntelligence/1.0"
}

TIMEOUT = 30


# --------------------------------------------------
# HELPERS
# --------------------------------------------------

def utc_now():
    return datetime.now(timezone.utc).isoformat()


def sha256_hash(content):
    return hashlib.sha256(content).hexdigest()


def parse_published_date(entry):
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")

    if not parsed:
        return None

    return datetime(
        *parsed[:6],
        tzinfo=timezone.utc
    ).isoformat()


def clean_text(value):
    if not value:
        return None

    return str(value).strip()


# --------------------------------------------------
# COLLECT ONE RSS FEED
# --------------------------------------------------

def collect_feed(session, source_name, feed_url, run_dir):

    print(f"\nCollecting: {source_name}")

    result = {
        "source": source_name,
        "feed_url": feed_url,
        "status": "failed",
        "articles_found": 0,
        "error": None,
    }

    try:
        response = session.get(
            feed_url,
            timeout=TIMEOUT
        )

        response.raise_for_status()

        raw_content = response.content

        # Preserve original RSS/XML response
        raw_file = run_dir / f"{source_name}.xml"
        raw_file.write_bytes(raw_content)

        feed_hash = sha256_hash(raw_content)

        # Parse RSS content
        feed = feedparser.parse(raw_content)

        if not feed.entries:
            raise ValueError(
                "Feed returned no entries."
            )

        articles = []

        for entry in feed.entries:

            article = {
                "source_name": source_name,
                "feed_url": feed_url,
                "title": clean_text(entry.get("title")),
                "article_url": clean_text(entry.get("link")),
                "published_at": parse_published_date(entry),
                "summary": clean_text(entry.get("summary")),
                "author": clean_text(entry.get("author")),
                "guid": clean_text(entry.get("id")),
                "collected_at_utc": utc_now(),
                "feed_sha256": feed_hash,
            }

            # Ignore entries without a usable article URL
            if article["article_url"]:
                articles.append(article)

        result["status"] = "success"
        result["articles_found"] = len(articles)

        print(f"  Articles found: {len(articles)}")

        return articles, result

    except Exception as error:

        result["error"] = str(error)

        print(f"  ERROR: {error}")

        return [], result


# --------------------------------------------------
# MAIN
# --------------------------------------------------

def main():

    timestamp = datetime.now(
        timezone.utc
    ).strftime("%Y%m%d_%H%M%S")

    run_dir = OUTPUT_ROOT / timestamp
    run_dir.mkdir(parents=True, exist_ok=True)

    session = requests.Session()
    session.headers.update(HEADERS)

    all_articles = []
    feed_results = []

    try:
        for source_name, feed_url in FEEDS.items():

            articles, result = collect_feed(
                session,
                source_name,
                feed_url,
                run_dir
            )

            all_articles.extend(articles)
            feed_results.append(result)

    finally:
        session.close()

    # --------------------------------------------------
    # DEDUPLICATION
    # --------------------------------------------------

    unique_articles = {}
    
    for article in all_articles:

        url = article["article_url"].split("#")[0]

        if url not in unique_articles:
            unique_articles[url] = article
        else:
            # Retain information about all feeds
            existing = unique_articles[url]

            if article["source_name"] not in existing.get(
                "also_found_in", []
            ):
                existing.setdefault(
                    "also_found_in", []
                ).append(article["source_name"])

    final_articles = list(unique_articles.values())

    # --------------------------------------------------
    # SAVE NORMALIZED JSONL
    # --------------------------------------------------

    jsonl_file = run_dir / "articles.jsonl"

    with jsonl_file.open(
        "w",
        encoding="utf-8"
    ) as file:

        for article in final_articles:
            file.write(
                json.dumps(
                    article,
                    ensure_ascii=False
                ) + "\n"
            )

    # --------------------------------------------------
    # SAVE COLLECTION SUMMARY
    # --------------------------------------------------

    summary = {
        "collection_timestamp": utc_now(),
        "feeds_configured": len(FEEDS),
        "feeds_successful": sum(
            1 for item in feed_results
            if item["status"] == "success"
        ),
        "feeds_failed": sum(
            1 for item in feed_results
            if item["status"] == "failed"
        ),
        "total_entries_before_deduplication": len(all_articles),
        "unique_articles": len(final_articles),
        "feed_results": feed_results,
    }

    summary_file = run_dir / "collection_summary.json"

    summary_file.write_text(
        json.dumps(summary, indent=4),
        encoding="utf-8"
    )

    print("\n" + "=" * 50)
    print("RSS COLLECTION COMPLETE")
    print("=" * 50)

    print(f"Feeds configured: {len(FEEDS)}")
    print(f"Feeds successful: {summary['feeds_successful']}")
    print(f"Feeds failed: {summary['feeds_failed']}")

    print(
        "Entries before deduplication:",
        len(all_articles)
    )

    print(
        "Unique articles:",
        len(final_articles)
    )

    print(f"\nOutput directory: {run_dir}")


if __name__ == "__main__":
    main()
