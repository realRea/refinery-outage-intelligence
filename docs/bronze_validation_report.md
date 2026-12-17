# Bronze Layer Data Validation Report

**Project:** Refinery Outage Intelligence  
**Platform:** Databricks Lakehouse  
**Catalog:** `refinery_intelligence`  
**Schema:** `bronze`  
**Validation date:** 17 December 2026  
**Status:** Completed

---

## 1. Executive Summary

The Bronze layer contains data collected from three primary sources:

1. Refinery Tracker
2. EuroOilWatch
3. Publisher RSS feeds
4. US National Response Center (NRC)

Eight original Bronze tables were validated, containing **160,865 records** in total.

The validation covered record counts, identifiers, duplicate detection, required-field completeness, data formats, numeric values, geographic coordinates, and source-specific limitations.

Overall, the Bronze ingestion process is functioning as expected. Several source-data limitations were identified and documented for handling in the Silver layer.

## 2. Bronze Tables Overview

| Bronze table | Records |
|---|---:|
| `refinery_tracker_incidents` | 313 |
| `refinery_tracker_outage_events` | 23 |
| `refinery_tracker_refineries` | 136 |
| `eurooilwatch_articles` | 1 |
| `publisher_rss_articles` | 150 |
| `publisher_rss_observations` | 150 |
| `nrc_incidents` | 158,966 |
| `nrc_refinery_candidates` | 1,126 |
| **Total** | **160,865** |

Three additional Refinery Tracker identified tables were created to provide generated `document_id` values without modifying the original Bronze tables:

- `refinery_tracker_incidents_identified`
- `refinery_tracker_outage_events_identified`
- `refinery_tracker_refineries_identified`

These are derived tables and are not included in the original eight-table record total.

## 3. Source 1: Refinery Tracker

### 3.1 Incidents

**Table:** `refinery_tracker_incidents`

| Validation | Result |
|---|---:|
| Total records | 313 |
| Populated source IDs | 313 |
| Unique source IDs | 313 |
| Duplicate IDs | 0 |
| Missing IDs | 0 |

The source provides structured refinery incident information, including refinery, operator, location, incident type, status, unit, dates, cause, and title.

The original source does not provide a `document_id` column. A separate identified table was created using the source incident ID.

**Derived table:** `refinery_tracker_incidents_identified`

Validation confirmed 313 populated, unique, valid generated document IDs.

### 3.2 Outage Events

**Table:** `refinery_tracker_outage_events`

| Validation | Result |
|---|---:|
| Total records | 23 |
| Populated plant IDs | 23 |
| Populated units | 20 |
| Populated start dates | 18 |
| Populated statuses | 23 |
| Populated source references | 23 |

The outage dataset contains both full and partial shutdown records.

**Status distribution:**

| Status | Records |
|---|---:|
| Full shutdown | 18 |
| Partial shutdown | 5 |

**Restart type distribution:**

| Restart type | Records |
|---|---:|
| Reported | 2 |
| Estimated | 1 |
| Missing | 20 |

**Date precision findings:**

- `since`: 16 full dates, 2 month-only values, 5 missing.
- `expected_restart`: 2 full dates, 1 month-only value, 20 missing.

**Capacity findings:**

- No invalid populated `offline_bpd` values.
- No invalid populated `plant_capacity_bpd` values.
- Four records have missing offline capacity.
- No records have missing plant capacity.

The source's `plant_id` identifies a refinery, not an individual outage event. Therefore, it must not be treated as a unique event identifier.

A separate identified table was created using a composite identity based on refinery, unit, and start-date information, with source reference as a fallback.

**Derived table:** `refinery_tracker_outage_events_identified`

Validation confirmed 23 populated, unique, valid generated document IDs.

**Silver-layer considerations:**

- Preserve month-only dates without converting them into artificial day-level dates.
- Keep date precision explicitly, such as `day`, `month`, or `unknown`.
- Cast capacity fields into numeric types.
- Preserve missing offline capacity as `NULL`, not zero.
- Retain the distinction between reported and estimated restart dates.
- Treat the dataset as a snapshot, not a complete historical outage archive.

### 3.3 Refinery Directory

**Table:** `refinery_tracker_refineries`

Total records: **136**

**Required-field completeness:**

| Field | Missing records |
|---|---:|
| `id` | 0 |
| `name` | 0 |
| `country` | 0 |
| `operator` | 0 |
| `capacity_bpd` | 6 |
| `lat` | 7 |
| `lng` | 7 |

**Identifier validation:**

- 136 unique refinery IDs.
- 134 unique refinery names.
- No duplicate refinery IDs.

Two names occur twice:

- El Dorado Refinery
- Pasadena Refinery · Pasadena

These records have different source IDs. They are retained as separate refinery records.

**Design decision:** Use refinery IDs as primary identifiers. Do not use refinery names alone for joins.

**Capacity validation:**

- Zero invalid populated capacity values.
- Zero invalid populated operator capacity values.
- Zero non-positive populated capacities.

**Capacity verification:**

| Verification status | Records |
|---|---:|
| Verified | 130 |
| Unverified | 6 |

**Capacity basis:**

| Basis | Records |
|---|---:|
| Atmospheric crude distillation, operable barrels per calendar day | 129 |
| Atmospheric crude distillation, process capacity | 7 |

Capacity values must retain their associated capacity basis and verification status.

**Geographic validation:**

- Zero invalid populated latitude values.
- Zero invalid populated longitude values.
- Zero out-of-range latitude values.
- Zero out-of-range longitude values.
- Seven records have missing latitude and longitude.

**Idle status:**

| Value | Records |
|---|---:|
| `idle` | 1 |
| `NULL` | 135 |

The only explicitly idle refinery is Ely Refinery, operated by Foreland Refining Corp, in the United States.

A missing idle value must be treated as unknown, not as an indication that a refinery is active.

**Capacity assessment date:**

| Date | Records |
|---|---:|
| 2024-12-31 | 7 |
| 2026-01-01 | 129 |

All 136 records have populated ISO-formatted capacity assessment dates.

**Derived table:** `refinery_tracker_refineries_identified`

Validation confirmed:

- 136 total records.
- 136 populated document IDs.
- 136 unique document IDs.
- Zero invalid document IDs.

## 4. Source 2: EuroOilWatch

**Table:** `eurooilwatch_articles`

| Validation | Result |
|---|---:|
| Total records | 1 |
| Unique document IDs | 1 |
| Duplicate document IDs | 0 |
| Missing required fields | 0 |
| Invalid content hashes | 0 |

The collected record contains its headline, article URL, excerpt, publication date, publisher, document ID, content hash, and source URL.

The publication date was provided in the format `15 Dec 2026`. The default timestamp parser did not recognize it, but parsing with the explicit `dd MMM yyyy` format succeeded.

**Source limitation:** Only one article was accessible through the current collection method. This is a source coverage limitation, not an ingestion failure.

**Silver-layer considerations:**

- Convert publication dates using an explicit format.
- Preserve the original publication-date string in Bronze.
- Do not treat this single article as sufficient training data.
- Retain the original source URL for provenance.

## 5. Source 3: Publisher RSS Feeds

Six publisher feeds were collected:

- gCaptain
- Splash247
- The Maritime Executive
- Hellenic Shipping News
- OilPrice
- World Oil

### 5.1 Publisher Articles

**Table:** `publisher_rss_articles`

| Validation | Result |
|---|---:|
| Total records | 150 |
| Unique document IDs | 150 |
| Unique normalized URLs | 150 |
| Missing titles | 0 |
| Missing article URLs | 0 |
| Missing summaries | 0 |
| Missing publication dates | 10 |
| Missing content | 150 |
| Invalid content hashes | 0 |

The absence of full article content is expected because RSS feeds provide metadata and excerpts rather than complete article text.

### 5.2 Publisher Observations

**Table:** `publisher_rss_observations`

| Validation | Result |
|---|---:|
| Total records | 150 |
| Unique document IDs | 150 |
| Distinct feed hashes | 6 |
| Missing GUID values | 10 |
| Missing publication dates | 10 |
| Invalid content hashes | 0 |
| Invalid feed hashes | 0 |

The missing GUIDs and publication dates were associated with World Oil records.

**Silver-layer considerations:**

- Keep RSS summaries separate from full article text.
- Preserve the original article URL.
- Missing publication dates must remain unknown.
- Use publisher and source metadata for provenance.
- Treat all collected articles as potential classification examples, including unrelated articles that can serve as negative examples.
- Do not bypass paywalls or access restrictions to retrieve full articles.

The initial discrepancy between 149 and 150 collected records was resolved. The local collection and Databricks tables both contain 150 records.

## 6. Source 4: National Response Center

Two NRC tables were validated.

### 6.1 All Incidents

**Table:** `nrc_incidents`

| Validation | Result |
|---|---:|
| Total records | 158,966 |
| Unique SEQNOS values | 158,966 |
| Unique document IDs | 158,966 |
| Duplicate document IDs | 0 |
| Missing document IDs | 0 |
| Invalid SHA-256 hashes | 0 |

All records have the required source identifiers, descriptions, source URLs, content hashes, and report-year metadata.

Some incident location fields are missing. Specifically, 75,050 records lack `INCIDENT_LOCATION`, but alternative location fields such as address, nearest city, state, and county are available for many of these records.

**Date validation:**

- 158,963 dates parsed using the primary date format.
- One additional date parsed using an alternative ISO timestamp format.
- Two records contain malformed date values.

The two malformed values were retained in Bronze rather than guessed or silently corrected.

**Report-year distribution:**

| Year | Records |
|---|---:|
| 2020 | 22,503 |
| 2021 | 24,540 |
| 2022 | 23,510 |
| 2023 | 23,143 |
| 2024 | 22,966 |
| 2025 | 21,533 |
| 2026 | 20,771 |
| **Total** | **158,966** |

### 6.2 Refinery-Related Candidates

**Table:** `nrc_refinery_candidates`

| Validation | Result |
|---|---:|
| Total records | 1,126 |
| Unique SEQNOS values | 1,126 |
| Unique document IDs | 1,126 |
| Duplicate document IDs | 0 |
| Missing required identifiers | 0 |
| Invalid SHA-256 hashes | 0 |
| Invalid parsed incident dates | 0 |

These records were screened using refinery-related keywords.

**Important source limitation:** NRC records are initial incident notifications, not verified refinery outage records. An incident involving a refinery does not automatically establish that refinery operations were shut down.

**Silver-layer considerations:**

- Retain original incident descriptions and source references.
- Use alternative location fields where appropriate.
- Preserve malformed source dates and flag them as invalid.
- Do not infer an outage from an incident report alone.
- Require further evidence before promoting an NRC-derived candidate to a confirmed outage.

## 7. Cross-Source Data Quality Decisions

The following rules will guide Silver-layer transformations.

| Data issue | Silver-layer treatment |
|---|---|
| Missing values | Preserve as `NULL` |
| Duplicate refinery names | Use refinery IDs for matching |
| Month-only dates | Preserve month-level precision |
| Malformed dates | Set parsed value to `NULL` and add a quality flag |
| Missing offline capacity | Do not replace with zero |
| Unverified capacity | Retain verification status |
| Unknown idle status | Do not assume active |
| RSS summaries | Do not treat as full article text |
| NRC incident notifications | Treat as incident evidence, not confirmed outages |
| Multiple sources reporting the same event | Preserve source lineage and deduplicate at event level |

## 8. Overall Validation Result

| Source | Records | Validation outcome |
|---|---:|---|
| Refinery Tracker | 472 | Passed with documented source limitations |
| EuroOilWatch | 1 | Passed with limited source coverage |
| Publisher RSS | 300 | Passed with expected RSS metadata limitations |
| NRC | 160,092 | Passed with documented date and location limitations |
| **Total** | **160,865** | **Bronze validation completed** |

The 300 Publisher RSS records represent 150 articles and 150 feed observations. They are separate tables and are not necessarily 300 independent articles.

## 9. Conclusion

The Bronze ingestion layer is operational and has been validated across all eight original tables.

The original source data has been retained, and additional identified tables have been created where generated document identifiers were needed.

No source data should be silently overwritten to conceal quality issues. Transformations, corrections, parsing decisions, and quality flags will be applied in Silver while preserving the original Bronze records.

**Next development phase: Silver Layer**

The next phase will focus on:

1. Standardizing schemas across sources.
2. Normalizing refinery identifiers and names.
3. Parsing dates while retaining date precision.
4. Converting numeric fields to appropriate data types.
5. Creating a unified document and incident representation.
6. Preparing records for classification and outage-event extraction.
7. Preserving evidence and source lineage for analyst review.
