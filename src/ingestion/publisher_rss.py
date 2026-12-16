
import json
import logging
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import feedparser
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

from common.hashing import sha256_bytes, sha256_text
from common.metadata import (
    create_collection_metadata,
    normalize_url,
    write_json,
)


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
REQUEST_DELAY = 1

# Keep a log file for debugging collection problems.
LOG_FILE_NAME = "collection.log"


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


def clean_text(value):
    if value is None:
        return None

    value = str(value).strip()

    return value if value else None


def parse_published_date(entry):
    """Parse RSS publication or update date."""

    parsed = (
        entry.get("published_parsed")
        or entry.get("updated_parsed")
    )

    if not parsed:
        return None

    return datetime(
        *parsed[:6],
        tzinfo=timezone.utc
    ).isoformat()


def extract_tags(entry):
    """Extract available RSS categories/tags."""

    tags = []

    for tag in entry.get("tags", []):
        term = clean_text(tag.get("term"))

        if term:
            tags.append(term)

    return list(dict.fromkeys(tags))


def extract_feed_metadata(feed):
    """Capture metadata describing the RSS feed itself."""

    feed_info = feed.get("feed", {})

    return {
        "feed_title": clean_text(feed_info.get("title")),
        "feed_link": clean_text(feed_info.get("link")),
        "feed_description": clean_text(
            feed_info.get("subtitle")
        ),
        "feed_language": clean_text(
            feed_info.get("language")
        ),
        "feed_updated": clean_text(
            feed_info.get("updated")
        ),
        "feed_version": clean_text(
            feed.get("version")
        ),
    }


def extract_article(source_name, feed_url, entry, feed_metadata,
                    feed_hash, collected_at):
    """Convert one RSS entry into a normalized observation."""

    article_url = clean_text(entry.get("link"))
    guid = clean_text(entry.get("id"))

    if not article_url and not guid:
        return None

    title = clean_text(entry.get("title"))
    summary = clean_text(entry.get("summary"))

    author = clean_text(entry.get("author"))

    if not author:
        authors = entry.get("authors", [])

        if authors:
            author = clean_text(
                authors[0].get("name")
            )

    # Preserve available RSS content separately from the summary.
    content_blocks = []

    for content_item in entry.get("content", []):
        value = clean_text(content_item.get("value"))

        if value:
            content_blocks.append(value)

    content_text = "\n".join(content_blocks) or None

    normalized_url = normalize_url(article_url)

    # Content hash is a supporting signal, not the primary
    # deduplication key.
    content_for_hash = json.dumps(
        {
            "title": title,
            "summary": summary,
            "content": content_text,
        },
        sort_keys=True,
        ensure_ascii=False
    )

    content_hash = sha256_text(content_for_hash)

    return {
        "source_name": source_name,
        "feed_url": feed_url,
        "feed_metadata": feed_metadata,
        "title": title,
        "article_url": article_url,
        "normalized_url": normalized_url,
        "published_at": parse_published_date(entry),
        "updated_at": clean_text(entry.get("updated")),
        "summary": summary,
        "content": content_text,
        "author": author,
        "guid": guid,
        "tags": extract_tags(entry),
        "collected_at_utc": collected_at,
        "feed_sha256": feed_hash,
        "content_hash": content_hash,
    }


# --------------------------------------------------
# COLLECT ONE RSS FEED
# --------------------------------------------------

def collect_feed(session, source_name, feed_url, run_dir):

    print(f"\nCollecting: {source_name}")

    result = {
        "source_name": source_name,
        "feed_url": feed_url,
        "status": "failed",
        "feed_title": None,
        "feed_sha256": None,
        "entries_returned": 0,
        "entries_extracted": 0,
        "entries_skipped": 0,
        "error": None,
    }

    try:

        response = session.get(
            feed_url,
            timeout=TIMEOUT
        )

        response.raise_for_status()

        raw_content = response.content

        # Preserve original RSS/XML response.
        raw_file = run_dir / f"{source_name}.xml"
        raw_file.write_bytes(raw_content)

        feed_hash = sha256_bytes(raw_content)

        feed = feedparser.parse(raw_content)

        feed_metadata = extract_feed_metadata(feed)

        result["feed_title"] = feed_metadata["feed_title"]
        result["feed_sha256"] = feed_hash
        result["entries_returned"] = len(feed.entries)

        # A valid empty feed is not necessarily a collection failure.
        if not feed.entries:
            result["status"] = "success"
            result["warning"] = "Feed returned zero entries."

            print("  No entries returned.")

            return [], result

        if feed.get("bozo"):
            result["warning"] = str(
                getattr(feed, "bozo_exception", "Feed parsing warning")
            )

        articles = []
        skipped = 0
        collected_at = utc_now()

        for entry in feed.entries:

            article = extract_article(
                source_name=source_name,
                feed_url=feed_url,
                entry=entry,
                feed_metadata=feed_metadata,
                feed_hash=feed_hash,
                collected_at=collected_at
            )

            if article is None:
                skipped += 1
                continue

            articles.append(article)

        result["status"] = "success"
        result["entries_extracted"] = len(articles)
        result["entries_skipped"] = skipped

        print(f"  Entries returned: {len(feed.entries)}")
        print(f"  Articles extracted: {len(articles)}")
        print(f"  Entries skipped: {skipped}")

        return articles, result

    except Exception as error:

        result["error"] = str(error)

        logging.exception(
            "Failed to collect feed %s",
            source_name
        )

        print(f"  ERROR: {error}")

        return [], result


# --------------------------------------------------
# DEDUPLICATION
# --------------------------------------------------

def deduplicate_articles(feed_observations):
    """
    Deduplicate by normalized URL.

    If URL is unavailable, use a GUID scoped to its publisher feed.
    Preserve every original feed observation.
    """

    unique_articles = {}
    guid_fallbacks = {}

    for observation in feed_observations:

        normalized_url = observation["normalized_url"]
        guid = observation["guid"]
        source_name = observation["source_name"]

        if normalized_url:
            key = f"url:{normalized_url}"

        elif guid:
            key = f"guid:{source_name}:{guid}"

        else:
            # Should not normally happen because entries without
            # both URL and GUID are skipped during extraction.
            continue

        if key not in unique_articles:

            unique_articles[key] = {
                "title": observation["title"],
                "article_url": observation["article_url"],
                "normalized_url": normalized_url,
                "published_at": observation["published_at"],
                "updated_at": observation["updated_at"],
                "summary": observation["summary"],
                "content": observation["content"],
                "author": observation["author"],
                "content_hash": observation["content_hash"],
                "feed_sources": [],
                "feed_observations": [],
            }

        article = unique_articles[key]

        # Preserve all feed observations, even when the article
        # was found in more than one publisher feed.
        article["feed_observations"].append({
            "source_name": source_name,
            "feed_url": observation["feed_url"],
            "feed_title": (
                observation["feed_metadata"].get("feed_title")
            ),
            "guid": guid,
            "feed_sha256": observation["feed_sha256"],
            "collected_at_utc": observation["collected_at_utc"],
        })

        if source_name not in article["feed_sources"]:
            article["feed_sources"].append(source_name)

        # Preserve a useful summary/content if the first feed
        # had missing information.
        for field in ["title", "summary", "content", "author",
                      "published_at", "updated_at"]:

            if not article.get(field) and observation.get(field):
                article[field] = observation[field]

        if not article.get("article_url") and observation.get("article_url"):
            article["article_url"] = observation["article_url"]

    final_articles = []

    for key, article in unique_articles.items():

        # Use URL as the stable cross-feed identity where possible.
        identity = article["normalized_url"]

        if not identity:
            first_observation = article["feed_observations"][0]

            identity = (
                f"{first_observation['source_name']}:"
                f"{first_observation['guid']}"
            )

        metadata = create_collection_metadata(
            source_name="publisher_rss",
            source_url=article["article_url"],
            content_hash=article["content_hash"],
            record_type="news_article",
            identity=identity
        )

        article.update(metadata)

        final_articles.append(article)

    return final_articles


# --------------------------------------------------
# SAVE JSONL
# --------------------------------------------------

def save_jsonl(file_path, records):

    with file_path.open(
        "w",
        encoding="utf-8"
    ) as file:

        for record in records:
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

    # Set up logging.
    logging.basicConfig(
        filename=run_dir / LOG_FILE_NAME,
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
        encoding="utf-8"
    )

    session = create_session()

    all_observations = []
    feed_results = []

    try:

        for source_name, feed_url in FEEDS.items():

            observations, result = collect_feed(
                session,
                source_name,
                feed_url,
                run_dir
            )

            all_observations.extend(observations)
            feed_results.append(result)

            logging.info(
                "Feed %s completed with status %s",
                source_name,
                result["status"]
            )

            time.sleep(REQUEST_DELAY)

    finally:
        session.close()

    # --------------------------------------------------
    # DEDUPLICATION
    # --------------------------------------------------

    final_articles = deduplicate_articles(all_observations)

    # --------------------------------------------------
    # ADD OBSERVATION METADATA
    # --------------------------------------------------

    # Each occurrence is preserved as an individual record.
    observation_records = []

    for observation in all_observations:

        metadata = create_collection_metadata(
            source_name="publisher_rss",
            source_record_id=(
                f"{observation['source_name']}:"
                f"{observation['guid']}"
                if observation["guid"]
                else None
            ),
            source_url=observation["article_url"],
            content_hash=observation["content_hash"],
            record_type="rss_feed_observation",
            identity=(
                f"{observation['source_name']}:"
                f"{observation['normalized_url']}"
                if observation["normalized_url"]
                else (
                    f"{observation['source_name']}:"
                    f"{observation['guid']}"
                )
            )
        )

        observation_records.append({
            **observation,
            **metadata
        })

    # --------------------------------------------------
    # SAVE OUTPUTS
    # --------------------------------------------------

    articles_file = run_dir / "articles.jsonl"

    save_jsonl(
        articles_file,
        final_articles
    )

    observations_file = run_dir / "feed_entries.jsonl"

    save_jsonl(
        observations_file,
        observation_records
    )

    # --------------------------------------------------
    # COLLECTION SUMMARY
    # --------------------------------------------------

    summary = {
        "collection_timestamp": utc_now(),
        "source_name": "publisher_rss",
        "feeds_configured": len(FEEDS),
        "feeds_successful": sum(
            1 for item in feed_results
            if item["status"] == "success"
        ),
        "feeds_failed": sum(
            1 for item in feed_results
            if item["status"] == "failed"
        ),
        "total_entries_extracted": len(all_observations),
        "unique_articles": len(final_articles),
        "duplicate_entries_removed": (
            len(all_observations) - len(final_articles)
        ),
        "total_feed_observations_saved": len(observation_records),
        "outputs": {
            "articles": "articles.jsonl",
            "feed_observations": "feed_entries.jsonl",
            "log": LOG_FILE_NAME,
        },
        "feed_results": feed_results,
    }

    summary_file = run_dir / "collection_summary.json"

    write_json(summary_file, summary)

    # --------------------------------------------------
    # PRINT RESULTS
    # --------------------------------------------------

    print("\n" + "=" * 55)
    print("RSS COLLECTION COMPLETE")
    print("=" * 55)

    print(f"Feeds configured: {summary['feeds_configured']}")
    print(f"Feeds successful: {summary['feeds_successful']}")
    print(f"Feeds failed: {summary['feeds_failed']}")

    print(
        "Feed entries extracted:",
        summary["total_entries_extracted"]
    )

    print(
        "Unique articles:",
        summary["unique_articles"]
    )

    print(
        "Duplicate entries removed:",
        summary["duplicate_entries_removed"]
    )

    print(f"\nOutput directory: {run_dir}")


if __name__ == "__main__":
    main()
