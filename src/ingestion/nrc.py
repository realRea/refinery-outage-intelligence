import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests


# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

NRC_DATA_PAGE = "https://nrc.uscg.mil/Default.aspx"

# NRC annual workbook URL pattern
NRC_WORKBOOK_URL = "https://nrc.uscg.mil/FOIAFiles/CY{year:02d}.xlsx"

# Initial collection period
START_YEAR = 2020
END_YEAR = datetime.now(timezone.utc).year

PROJECT_ROOT = Path(__file__).resolve().parents[2]

OUTPUT_ROOT = PROJECT_ROOT / "data" / "raw" / "nrc"

HEADERS = {
    "User-Agent": "RefineryOutageIntelligence/1.0"
}

TIMEOUT = 90

# Preferred NRC worksheet
PREFERRED_SHEET = "INCIDENT_COMMONS"

# Search terms used to identify potential refinery-related incidents.
# These are screening terms, not proof of a refinery outage.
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
    short_year = year % 100
    return NRC_WORKBOOK_URL.format(year=short_year)


def download_workbook(session, year, run_dir):

    url = get_year_url(year)

    print(f"\nDownloading NRC data for {year}...")

    response = session.get(
        url,
        timeout=TIMEOUT
    )

    response.raise_for_status()

    # Basic check that the response looks like an Excel file
    if not response.content.startswith(b"PK"):
        raise ValueError(
            "Downloaded content does not appear to be an XLSX file."
        )

    output_file = run_dir / f"CY{year}.xlsx"
    output_file.write_bytes(response.content)

    print(f"  Saved: {output_file.name}")

    return output_file, url


def find_matching_keywords(row):

    # Combine row values into searchable text
    text = " ".join(
        str(value)
        for value in row.values
        if pd.notna(value)
    ).lower()

    matches = [
        keyword
        for keyword in KEYWORDS
        if keyword in text
    ]

    return matches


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


# --------------------------------------------------
# PROCESS ONE YEAR
# --------------------------------------------------

def process_year(session, year, run_dir):

    result = {
        "year": year,
        "status": "failed",
        "workbook_url": get_year_url(year),
        "worksheet": None,
        "available_sheets": [],
        "total_rows": 0,
        "matching_rows": 0,
        "error": None,
    }

    try:

        workbook_path, workbook_url = download_workbook(
            session,
            year,
            run_dir
        )

        df, selected_sheet, sheet_names = read_incident_sheet(
            workbook_path
        )

        result["workbook_url"] = workbook_url
        result["worksheet"] = selected_sheet
        result["available_sheets"] = sheet_names
        result["total_rows"] = len(df)

        # Find refinery-related candidate incidents
        matches = df.apply(
            find_matching_keywords,
            axis=1
        )

        candidate_df = df.loc[
            matches.map(bool)
        ].copy()

        candidate_df["screening_keywords"] = [
            "; ".join(keywords)
            for keywords in matches.loc[
                matches.map(bool)
            ]
        ]

        candidate_df["nrc_report_year"] = year
        candidate_df["nrc_source_url"] = workbook_url
        candidate_df["collected_at_utc"] = utc_now()

        result["matching_rows"] = len(candidate_df)
        result["status"] = "success"

        # Save candidates for this year
        candidate_file = (
            run_dir / f"nrc_refinery_candidates_{year}.csv"
        )

        candidate_df.to_csv(
            candidate_file,
            index=False,
            encoding="utf-8-sig"
        )

        print(f"  Total incidents: {len(df)}")
        print(f"  Refinery candidates: {len(candidate_df)}")

        return candidate_df, result

    except Exception as error:

        result["error"] = str(error)

        print(f"  ERROR for {year}: {error}")

        return pd.DataFrame(), result


# --------------------------------------------------
# MAIN
# --------------------------------------------------

def main():

    timestamp = datetime.now(
        timezone.utc
    ).strftime("%Y%m%d_%H%M%S")

    run_dir = OUTPUT_ROOT / timestamp
    run_dir.mkdir(parents=True, exist_ok=True)

    all_candidates = []
    yearly_results = []

    session = requests.Session()
    session.headers.update(HEADERS)

    try:

        for year in range(START_YEAR, END_YEAR + 1):

            candidate_df, result = process_year(
                session,
                year,
                run_dir
            )

            if not candidate_df.empty:
                all_candidates.append(candidate_df)

            yearly_results.append(result)

            # Be considerate to the source server
            time.sleep(1)

    finally:
        session.close()

    # --------------------------------------------------
    # COMBINE CANDIDATES
    # --------------------------------------------------

    if all_candidates:

        combined_df = pd.concat(
            all_candidates,
            ignore_index=True
        )

    else:

        combined_df = pd.DataFrame()

    combined_file = (
        run_dir / "nrc_refinery_candidates_all_years.csv"
    )

    combined_df.to_csv(
        combined_file,
        index=False,
        encoding="utf-8-sig"
    )

    # --------------------------------------------------
    # COLLECTION SUMMARY
    # --------------------------------------------------

    summary = {
        "collection_timestamp": utc_now(),
        "source": "US Coast Guard National Response Center",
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
        "total_incidents": sum(
            item["total_rows"]
            for item in yearly_results
        ),
        "total_refinery_candidates": len(combined_df),
        "screening_keywords": KEYWORDS,
        "important_note": (
            "NRC records are initial incident reports. "
            "Keyword matches are candidates, not confirmed "
            "refinery outages."
        ),
        "yearly_results": yearly_results,
    }

    summary_file = run_dir / "collection_summary.json"

    summary_file.write_text(
        json.dumps(summary, indent=4),
        encoding="utf-8"
    )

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


if __name__ == "__main__":
    main()
