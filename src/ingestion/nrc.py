
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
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

from common.hashing import sha256_file, sha256_text
from common.metadata import create_collection_metadata, write_json


# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

NRC_DATA_PAGE = "https://nrc.uscg.mil/Default.aspx"

NRC_WORKBOOK_URL = (
    "https://nrc.uscg.mil/FOIAFiles/CY{year:02d}.xlsx"
)

START_YEAR = 2020
END_YEAR = datetime.now(timezone.utc).year

OUTPUT_ROOT = PROJECT_ROOT / "data" / "raw" / "nrc"

HEADERS = {
    "User-Agent": "RefineryOutageIntelligence/1.0"
}

TIMEOUT = 90
PREFERRED_SHEET = "INCIDENT_COMMONS"

KEYWORDS = [
    "refinery",
    "refineries",
    "oil refinery",
    "petroleum refinery",
    "refining facility",
    "refining plant",
    "refinery unit",
    "crude distillation",
    "catalytic cracker",
    "fluid catalytic cracking",
    "hydrocracker",
    "hydrocracking",
    "coker unit",
    "distillation unit",
    "alkylation unit",
    "petroleum processing",
]


# --------------------------------------------------
# HELPERS
# --------------------------------------------------

def utc_now():
    return datetime.now(timezone.utc).isoformat()


def get_year_url(year):
    return NRC_WORKBOOK_URL.format(year=year % 100)


def create_session():
    """Create a session with retry handling."""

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


def clean_derived_dataframe(df):
    """
    Remove completely empty columns from a derived copy.

    The original downloaded Excel workbook is never modified.
    """

    cleaned = df.copy()

    # Treat cells containing only whitespace as empty.
    cleaned = cleaned.replace(
        r"^\s*$",
        pd.NA,
        regex=True
    )

    # Remove columns containing no actual values.
    cleaned = cleaned.dropna(
        axis=1,
        how="all"
    )

    return cleaned


def download_workbook(session, year, original_dir):

    url = get_year_url(year)

    print(f"\nDownloading NRC data for {year}...")

    response = session.get(
        url,
        timeout=TIMEOUT
    )

    response.raise_for_status()

    if not response.content.startswith(b"PK"):
        raise ValueError(
            "Downloaded content does not appear to be an XLSX file."
        )

    output_file = original_dir / f"CY{year}.xlsx"

    output_file.write_bytes(response.content)

    workbook_hash = sha256_file(output_file)

    print(f"  Saved original: {output_file.name}")
    print(f"  SHA256: {workbook_hash}")

    return output_file, url, workbook_hash


def read_incident_sheet(workbook_path):

    excel = pd.ExcelFile(
        workbook_path,
        engine="openpyxl"
    )

    sheet_names = excel.sheet_names

    if PREFERRED_SHEET in sheet_names:
        selected_sheet = PREFERRED_SHEET
    else:
        selected_sheet = sheet_names[0]

        print(
            "  WARNING: Preferred sheet not found. "
            f"Using {selected_sheet} instead."
        )

    print(f"  Reading worksheet: {selected_sheet}")

    df = pd.read_excel(
        workbook_path,
        sheet_name=selected_sheet,
        dtype=str,
        engine="openpyxl"
    )

    return df, selected_sheet, sheet_names


def find_matching_keywords(row):

    text = " ".join(
        str(value)
        for value in row.values
        if pd.notna(value)
    ).lower()

    return [
        keyword
        for keyword in KEYWORDS
        if keyword in text
    ]


def get_sequence_column(df):
    """Find the NRC incident sequence-number column."""

    for column in df.columns:
        if str(column).strip().upper() == "SEQNOS":
            return column

    return None


def add_incident_metadata(df, year, workbook_url):
    """
    Add common metadata to each NRC incident.

    SEQNOS is used as the source record identifier when available.
    A deterministic content-based identity is used as a fallback.
    """

    result = df.copy()

    sequence_column = get_sequence_column(result)

    document_ids = []
    source_record_ids = []
    content_hashes = []
    source_urls = []
    collected_times = []
    source_names = []
    record_types = []

    collection_time = utc_now()

    for row in result.to_dict(orient="records"):

        # Hash the source record before adding our metadata.
        canonical_record = json.dumps(
            row,
            sort_keys=True,
            ensure_ascii=False,
            default=str
        )

        record_hash = sha256_text(canonical_record)

        if sequence_column:
            raw_id = row.get(sequence_column)

            if raw_id is not None and str(raw_id).strip():
                source_record_id = str(raw_id).strip()
            else:
                source_record_id = None
        else:
            source_record_id = None

        # Use the year and source record ID for a stable identity.
        # Fall back to the record hash if NRC has no sequence number.
        metadata = create_collection_metadata(
            source_name="nrc",
            source_record_id=(
                f"{year}:{source_record_id}"
                if source_record_id
                else None
            ),
            source_url=workbook_url,
            content_hash=record_hash,
            record_type="nrc_incident",
            identity=f"{year}:{record_hash}"
        )

        document_ids.append(metadata["document_id"])
        source_record_ids.append(source_record_id)
        content_hashes.append(record_hash)
        source_urls.append(workbook_url)
        collected_times.append(collection_time)
        source_names.append("nrc")
        record_types.append("nrc_incident")

    result["document_id"] = document_ids
    result["source_name"] = source_names
    result["source_record_id"] = source_record_ids
    result["source_url"] = source_urls
    result["collected_at_utc"] = collected_times
    result["content_hash"] = content_hashes
    result["record_type"] = record_types
    result["nrc_report_year"] = year

    return result


# --------------------------------------------------
# PROCESS ONE YEAR
# --------------------------------------------------

def process_year(session, year, original_dir, cleaned_dir):

    result = {
        "year": year,
        "status": "failed",
        "workbook_url": get_year_url(year),
        "workbook_sha256": None,
        "worksheet": None,
        "available_sheets": [],
        "original_columns": 0,
        "cleaned_columns": 0,
        "total_rows": 0,
        "matching_rows": 0,
        "error": None,
    }

    try:

        workbook_path, workbook_url, workbook_hash = (
            download_workbook(
                session,
                year,
                original_dir
            )
        )

        df, selected_sheet, sheet_names = read_incident_sheet(
            workbook_path
        )

        result["workbook_url"] = workbook_url
        result["workbook_sha256"] = workbook_hash
        result["worksheet"] = selected_sheet
        result["available_sheets"] = sheet_names
        result["original_columns"] = len(df.columns)
        result["total_rows"] = len(df)

        # Create a cleaned derived copy.
        clean_df = clean_derived_dataframe(df)

        result["cleaned_columns"] = len(clean_df.columns)

        # Add metadata to every incident, not just candidates.
        all_incidents_df = add_incident_metadata(
            clean_df,
            year,
            workbook_url
        )

        # Save all incidents for this year.
        all_incidents_file = (
            cleaned_dir / f"nrc_all_incidents_{year}.csv"
        )

        all_incidents_df.to_csv(
            all_incidents_file,
            index=False,
            encoding="utf-8-sig"
        )

        # Screen all incidents for refinery-related keywords.
        matches = clean_df.apply(
            find_matching_keywords,
            axis=1
        )

        candidate_mask = matches.map(bool)

        candidate_df = all_incidents_df.loc[
            candidate_mask
        ].copy()

        candidate_df["screening_keywords"] = [
            "; ".join(keywords)
            for keywords in matches.loc[candidate_mask]
        ]

        result["matching_rows"] = len(candidate_df)
        result["status"] = "success"

        # Save refinery candidates for this year.
        candidate_file = (
            cleaned_dir /
            f"nrc_refinery_candidates_{year}.csv"
        )

        candidate_df.to_csv(
            candidate_file,
            index=False,
            encoding="utf-8-sig"
        )

        print(f"  Total incidents: {len(df)}")
        print(f"  Cleaned columns: {len(clean_df.columns)}")
        print(f"  Refinery candidates: {len(candidate_df)}")

        return all_incidents_df, candidate_df, result

    except Exception as error:

        result["error"] = str(error)

        print(f"  ERROR for {year}: {error}")

        return pd.DataFrame(), pd.DataFrame(), result


# --------------------------------------------------
# MAIN
# --------------------------------------------------

def main():

    timestamp = datetime.now(
        timezone.utc
    ).strftime("%Y%m%d_%H%M%S")

    run_dir = OUTPUT_ROOT / timestamp

    original_dir = run_dir / "original"
    cleaned_dir = run_dir / "cleaned"

    original_dir.mkdir(parents=True, exist_ok=True)
    cleaned_dir.mkdir(parents=True, exist_ok=True)

    all_incidents = []
    all_candidates = []
    yearly_results = []

    session = create_session()

    try:

        for year in range(START_YEAR, END_YEAR + 1):

            incidents_df, candidate_df, result = process_year(
                session,
                year,
                original_dir,
                cleaned_dir
            )

            if not incidents_df.empty:
                all_incidents.append(incidents_df)

            if not candidate_df.empty:
                all_candidates.append(candidate_df)

            yearly_results.append(result)

            # Be considerate to the source server.
            time.sleep(1)

    finally:
        session.close()

    # --------------------------------------------------
    # COMBINE ALL INCIDENTS
    # --------------------------------------------------

    if all_incidents:
        combined_incidents = pd.concat(
            all_incidents,
            ignore_index=True
        )
    else:
        combined_incidents = pd.DataFrame()

    all_incidents_file = (
        cleaned_dir / "nrc_all_incidents_all_years.csv"
    )

    combined_incidents.to_csv(
        all_incidents_file,
        index=False,
        encoding="utf-8-sig"
    )

    # --------------------------------------------------
    # COMBINE REFINERY CANDIDATES
    # --------------------------------------------------

    if all_candidates:
        combined_candidates = pd.concat(
            all_candidates,
            ignore_index=True
        )
    else:
        combined_candidates = pd.DataFrame()

    candidates_file = (
        cleaned_dir / "nrc_refinery_candidates_all_years.csv"
    )

    combined_candidates.to_csv(
        candidates_file,
        index=False,
        encoding="utf-8-sig"
    )

    # --------------------------------------------------
    # COLLECTION SUMMARY
    # --------------------------------------------------

    summary = {
        "collection_timestamp": utc_now(),
        "source": "US Coast Guard National Response Center",
        "source_name": "nrc",
        "source_page": NRC_DATA_PAGE,
        "start_year": START_YEAR,
        "end_year": END_YEAR,
        "years_attempted": len(yearly_results),
        "years_successful": sum(
            1 for item in yearly_results
            if item["status"] == "success"
        ),
        "years_failed": sum(
            1 for item in yearly_results
            if item["status"] == "failed"
        ),
        "total_incidents": len(combined_incidents),
        "total_refinery_candidates": len(combined_candidates),
        "screening_keywords": KEYWORDS,
        "outputs": {
            "all_incidents": str(all_incidents_file.relative_to(run_dir)),
            "refinery_candidates": str(candidates_file.relative_to(run_dir)),
        },
        "important_note": (
            "NRC records are initial incident reports. "
            "Keyword matches are candidates, not confirmed "
            "refinery outages."
        ),
        "yearly_results": yearly_results,
    }

    summary_file = run_dir / "collection_summary.json"

    write_json(summary_file, summary)

    # --------------------------------------------------
    # PRINT RESULTS
    # --------------------------------------------------

    print("\n" + "=" * 55)
    print("NRC COLLECTION COMPLETE")
    print("=" * 55)

    print(f"Years attempted: {summary['years_attempted']}")
    print(f"Years successful: {summary['years_successful']}")
    print(f"Years failed: {summary['years_failed']}")

    print(f"Total incidents: {summary['total_incidents']}")
    print(
        "Refinery candidates:",
        summary["total_refinery_candidates"]
    )

    print(f"\nOutput directory: {run_dir}")

    if summary["years_failed"]:
        print("\nWARNING: Some years failed. Check collection_summary.json.")


if __name__ == "__main__":
    main()
