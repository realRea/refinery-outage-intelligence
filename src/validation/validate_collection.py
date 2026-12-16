
import csv
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path


# --------------------------------------------------
# PROJECT CONFIGURATION
# --------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parents[2]

RAW_ROOT = PROJECT_ROOT / "data" / "raw"

VALIDATION_OUTPUT = PROJECT_ROOT / "data" / "validation"


# Files expected from each collector.
SOURCE_CONFIG = {
    "refinery_tracker": {
        "directory": RAW_ROOT / "refinery_tracker",
        "required_files": [
            "outage_events.csv",
            "refineries.csv",
            "incidents.csv",
        ],
    },

    "eurooilwatch": {
        "directory": RAW_ROOT / "eurooilwatch",
        "required_files": [
            "eurooilwatch_articles.jsonl",
        ],
    },

    "publisher_rss": {
        "directory": RAW_ROOT / "publisher_rss",
        "required_files": [
            "articles.jsonl",
            "feed_entries.jsonl",
        ],
    },

    "nrc": {
        "directory": RAW_ROOT / "nrc",
        "required_files": [
            "cleaned/nrc_all_incidents_all_years.csv",
            "cleaned/nrc_refinery_candidates_all_years.csv",
        ],
    },
}


# --------------------------------------------------
# HELPERS
# --------------------------------------------------

def utc_now():
    return datetime.now(timezone.utc).isoformat()


def find_latest_run(source_directory):
    """Find the most recent collection folder."""

    if not source_directory.exists():
        return None

    run_directories = [
        path for path in source_directory.iterdir()
        if path.is_dir()
    ]

    if not run_directories:
        return None

    return max(
        run_directories,
        key=lambda path: path.name
    )


def validate_json_file(file_path):
    """Check whether a JSON file is valid."""

    with file_path.open("r", encoding="utf-8") as file:
        json.load(file)

    return {
        "status": "valid",
        "file_type": "JSON",
    }


def validate_jsonl_file(file_path):
    """Validate every JSON record in a JSONL file."""

    record_count = 0

    with file_path.open("r", encoding="utf-8") as file:

        for line_number, line in enumerate(file, start=1):

            if not line.strip():
                continue

            try:
                json.loads(line)

            except json.JSONDecodeError as error:
                raise ValueError(
                    f"Invalid JSON on line {line_number}: {error}"
                ) from error

            record_count += 1

    return {
        "status": "valid",
        "file_type": "JSONL",
        "record_count": record_count,
    }


def validate_csv_file(file_path):
    """Validate CSV structure and count rows."""

    row_count = 0

    with file_path.open(
        "r",
        encoding="utf-8-sig",
        newline=""
    ) as file:

        reader = csv.reader(file)

        headers = next(reader, None)

        if not headers:
            raise ValueError("CSV has no header row")

        if any(not header.strip() for header in headers):
            raise ValueError("CSV contains empty column names")

        for row in reader:
            row_count += 1

    return {
        "status": "valid",
        "file_type": "CSV",
        "row_count": row_count,
        "column_count": len(headers),
        "columns": headers,
    }


def validate_xlsx_file(file_path):
    """Check whether an XLSX file is a valid ZIP-based workbook."""

    if not zipfile.is_zipfile(file_path):
        raise ValueError("File is not a valid XLSX ZIP archive")

    with zipfile.ZipFile(file_path, "r") as workbook:
        bad_file = workbook.testzip()

        if bad_file:
            raise ValueError(
                f"Corrupted workbook component: {bad_file}"
            )

    return {
        "status": "valid",
        "file_type": "XLSX",
    }


def validate_file(file_path):
    """Choose the correct validator based on file extension."""

    suffix = file_path.suffix.lower()

    if suffix == ".csv":
        return validate_csv_file(file_path)

    if suffix == ".jsonl":
        return validate_jsonl_file(file_path)

    if suffix == ".json":
        return validate_json_file(file_path)

    if suffix == ".xlsx":
        return validate_xlsx_file(file_path)

    if suffix in [".html", ".xml", ".log"]:
        if file_path.stat().st_size == 0:
            raise ValueError("File is empty")

        return {
            "status": "valid",
            "file_type": suffix.lstrip(".").upper(),
        }

    return {
        "status": "checked",
        "file_type": suffix,
    }


# --------------------------------------------------
# SOURCE VALIDATION
# --------------------------------------------------

def validate_source(source_name, config):

    print(f"\nValidating: {source_name}")

    source_directory = config["directory"]

    result = {
        "source_name": source_name,
        "status": "failed",
        "run_directory": None,
        "summary_status": None,
        "files_checked": [],
        "missing_files": [],
        "errors": [],
    }

    run_dir = find_latest_run(source_directory)

    if run_dir is None:

        result["errors"].append(
            "No collection directory found"
        )

        print("ERROR: No collection directory found")

        return result

    result["run_directory"] = str(
        run_dir.relative_to(PROJECT_ROOT)
    )

    print(f"Latest run: {run_dir.name}")

    # --------------------------------------------------
    # COLLECTION SUMMARY
    # --------------------------------------------------

    summary_file = run_dir / "collection_summary.json"

    if summary_file.exists():

        try:
            with summary_file.open(
                "r",
                encoding="utf-8"
            ) as file:

                summary = json.load(file)

            result["summary_status"] = (
                summary.get("collection_status")
                or summary.get("status")
                or "not specified"
            )

            result["collection_summary"] = summary

        except Exception as error:

            result["errors"].append(
                f"Invalid collection summary: {error}"
            )

    else:

        result["errors"].append(
            "collection_summary.json is missing"
        )

    # --------------------------------------------------
    # REQUIRED FILES
    # --------------------------------------------------

    for relative_path in config["required_files"]:

        file_path = run_dir / relative_path

        if not file_path.exists():

            result["missing_files"].append(relative_path)

            print(f"MISSING: {relative_path}")

            continue

        try:

            metadata = validate_file(file_path)

            metadata["file_path"] = str(
                file_path.relative_to(PROJECT_ROOT)
            )

            metadata["file_size_bytes"] = (
                file_path.stat().st_size
            )

            result["files_checked"].append(metadata)

            print(
                f"OK: {relative_path} "
                f"({metadata.get('file_type')})"
            )

        except Exception as error:

            result["errors"].append(
                f"{relative_path}: {error}"
            )

            print(
                f"INVALID: {relative_path}: {error}"
            )

    # --------------------------------------------------
    # ADDITIONAL NRC WORKBOOK VALIDATION
    # --------------------------------------------------

    if source_name == "nrc":

        original_dir = run_dir / "original"

        if original_dir.exists():

            workbooks = list(
                original_dir.glob("*.xlsx")
            )

            result["nrc_workbooks_found"] = len(workbooks)

            for workbook in workbooks:

                try:

                    metadata = validate_xlsx_file(workbook)

                    metadata["file_path"] = str(
                        workbook.relative_to(PROJECT_ROOT)
                    )

                    metadata["file_size_bytes"] = (
                        workbook.stat().st_size
                    )

                    result["files_checked"].append(metadata)

                except Exception as error:

                    result["errors"].append(
                        f"{workbook.name}: {error}"
                    )

            print(
                f"NRC original workbooks found: {len(workbooks)}"
            )

        else:

            result["errors"].append(
                "NRC original workbook directory is missing"
            )

    # --------------------------------------------------
    # FINAL SOURCE STATUS
    # --------------------------------------------------

    if (
        not result["missing_files"]
        and not result["errors"]
    ):

        result["status"] = "passed"

    elif result["files_checked"]:

        result["status"] = "partial"

    else:

        result["status"] = "failed"

    print(f"Validation status: {result['status']}")

    return result


# --------------------------------------------------
# MAIN
# --------------------------------------------------

def main():

    VALIDATION_OUTPUT.mkdir(
        parents=True,
        exist_ok=True
    )

    timestamp = datetime.now(
        timezone.utc
    ).strftime("%Y%m%dT%H%M%SZ")

    print("=" * 60)
    print("REFINERY OUTAGE INTELLIGENCE")
    print("RAW DATA COLLECTION VALIDATION")
    print("=" * 60)

    validation_results = []

    for source_name, config in SOURCE_CONFIG.items():

        result = validate_source(
            source_name,
            config
        )

        validation_results.append(result)

    passed = sum(
        1 for result in validation_results
        if result["status"] == "passed"
    )

    partial = sum(
        1 for result in validation_results
        if result["status"] == "partial"
    )

    failed = sum(
        1 for result in validation_results
        if result["status"] == "failed"
    )

    report = {
        "project": "Refinery Outage Intelligence",
        "validation_timestamp_utc": utc_now(),
        "sources_checked": len(validation_results),
        "sources_passed": passed,
        "sources_partial": partial,
        "sources_failed": failed,
        "overall_status": (
            "passed"
            if passed == len(validation_results)
            else "needs_attention"
        ),
        "results": validation_results,
    }

    report_file = (
        VALIDATION_OUTPUT
        / f"collection_validation_{timestamp}.json"
    )

    with report_file.open(
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            report,
            file,
            indent=4,
            ensure_ascii=False
        )

    # --------------------------------------------------
    # FINAL REPORT
    # --------------------------------------------------

    print("\n" + "=" * 60)
    print("VALIDATION SUMMARY")
    print("=" * 60)

    print(f"Sources checked: {len(validation_results)}")
    print(f"Passed: {passed}")
    print(f"Partial: {partial}")
    print(f"Failed: {failed}")

    print(f"\nOverall status: {report['overall_status']}")

    print(f"\nReport saved to:\n{report_file}")

    print("\nNext step: Review any missing files or errors.")


if __name__ == "__main__":
    main()
