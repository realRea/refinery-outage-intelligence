# Silver Layer Data Model

**Project:** Refinery Outage Intelligence  
**Platform:** Databricks Lakehouse  
**Catalog:** `refinery_intelligence`  
**Schema:** `silver`  
**Status:** Architecture finalized  
**Last updated:** 17 December 2026

---

## 1. Purpose

The Silver layer transforms raw Bronze data into standardized, structured and validated information that can be used by machine learning models, local LLM extraction, analyst review and downstream analytics.

The primary objectives are:

1. Standardize documents collected from different sources.
2. Maintain a consistent refinery master directory.
3. Classify eligible text documents using TF-IDF and Logistic Regression.
4. Extract structured outage information using a local LLM.
5. Preserve evidence and source provenance.
6. Support human validation and correction of extracted candidates.
7. Prepare approved outage events for the Gold layer.

Silver stores both original-source-derived information and model-generated candidates. It does not treat model predictions as confirmed real-world outages.

## 2. Architecture Overview

The Silver layer consists of seven core Delta tables.

| Table | Responsibility |
|---|---|
| `silver_documents` | Standardized source documents |
| `silver_refineries` | Canonical refinery directory |
| `silver_refinery_source_map` | Mapping refinery identities across sources |
| `silver_classification_results` | ML classification predictions |
| `silver_outage_candidates` | Structured outage candidates |
| `silver_candidate_sources` | Links candidates to supporting documents |
| `silver_review_decisions` | Analyst decisions and corrections |

### Processing flow

```text
                    BRONZE LAYER
                          |
              +-----------+-----------+
              |                       |
       Source Documents         Refinery Directory
              |                       |
              v                       v
      silver_documents       silver_refineries
                                      |
                            silver_refinery_source_map
              |
              v
     TF-IDF + Logistic Regression
              |
              v
   silver_classification_results
              |
              v
       Local LLM (Ollama)
              |
              v
     silver_outage_candidates
              |
              v
      silver_candidate_sources
              |
              v
      Analyst Review Application
              |
              v
     silver_review_decisions
              |
              v
             GOLD
```

Structured outage records from Refinery Tracker can enter the candidate-processing pipeline directly without requiring LLM extraction.

## 3. Design Principles

### 3.1 Source Identity Preservation

- Preserve original source identifiers wherever available.
- Generate deterministic identifiers only when a source does not provide a suitable identifier.
- Never generate a new random document ID on every ingestion run.
- Retain source-specific identifiers separately from canonical refinery identifiers.

### 3.2 Data Provenance

Every document and outage candidate must retain its source lineage.

Where available, preserve:

- Source name
- Source record ID
- Source URL
- Collection timestamp
- Content hash
- Model name and version
- Extraction method
- Evidence supporting extracted fields

### 3.3 Missing Data

Unknown information must remain NULL.

Examples:

- Missing offline capacity must not become zero.
- Missing refinery idle status must not become active.
- Missing outage dates must not be inferred from publication dates.
- Unknown refinery names or units must not be invented.

### 3.4 Repeatable Processing

Silver transformations should be idempotent wherever possible.

Repeated execution must not create duplicate documents or candidates.

Model predictions must retain their model versions rather than overwrite historical predictions.

### 3.5 Human Validation

LLM extraction and ML classification produce candidate information, not final truth.

Analyst corrections must be stored separately from the original model-generated output.

Only approved outage events can enter the official Gold reporting tables.

---

# 4. Table Definitions

## 4.1 silver_documents

**Purpose:** Standardized representation of all source documents and incident records.

One row represents one distinct source document or incident record.

### Schema

| Column | Data type | Description |
|---|---|---|
| `document_id` | STRING | Preserved or generated document identifier |
| `source_name` | STRING | Originating source |
| `source_record_id` | STRING | Original source identifier |
| `source_url` | STRING | Original source URL |
| `title` | STRING | Article or report title |
| `raw_text` | STRING | Available text, description or excerpt |
| `published_at` | TIMESTAMP | Publication timestamp |
| `incident_at` | TIMESTAMP | Incident timestamp, if applicable |
| `collected_at` | TIMESTAMP | Original collection timestamp |
| `content_hash` | STRING | SHA-256 content hash |
| `document_type` | STRING | Document category |
| `source_region` | STRING | Country or region, where known |
| `text_available` | BOOLEAN | Whether usable text is available |
| `created_at` | TIMESTAMP | Silver insertion timestamp |
| `updated_at` | TIMESTAMP | Last update timestamp |

### Document types

Examples:

- `article`
- `incident_report`
- `refinery_incident`
- `outage_record`

### ID strategy

1. Preserve an existing source document ID.
2. If missing, generate a deterministic ID using the source name and a stable source record identifier or normalized URL.
3. Retain the original source record ID in `source_record_id`.

The document ID identifies a source record, while `content_hash` helps detect content changes.

### Important considerations

- All eligible text documents enter this table, including unrelated articles.
- RSS summaries are stored as available excerpts, not represented as complete articles.
- NRC incident dates are stored separately from publication timestamps.
- Refinery directory records do not belong in this table.

---

## 4.2 silver_refineries

**Purpose:** Canonical refinery master directory.

One row represents one canonical refinery.

### Schema

| Column | Data type | Description |
|---|---|---|
| `refinery_id` | STRING | Canonical refinery identifier |
| `refinery_name` | STRING | Standardized refinery name |
| `operator` | STRING | Refinery operator |
| `city` | STRING | City |
| `state` | STRING | State or province |
| `country` | STRING | Country |
| `capacity_bpd` | DOUBLE | Reported refinery capacity |
| `capacity_basis` | STRING | Capacity measurement basis |
| `capacity_verification` | STRING | Verification status |
| `latitude` | DOUBLE | Geographic latitude |
| `longitude` | DOUBLE | Geographic longitude |
| `idle_status` | STRING | idle / not_idle / unknown |
| `capacity_as_of` | DATE | Capacity assessment date |
| `created_at` | TIMESTAMP | Record creation timestamp |
| `updated_at` | TIMESTAMP | Last update timestamp |

### Design considerations

- Use canonical refinery IDs as primary identifiers.
- Never use refinery names alone as unique identifiers.
- Preserve capacity basis and verification status.
- Preserve missing capacities and coordinates as NULL.
- Map missing idle information to `unknown`, not `not_idle`.

### Refinery identity

Refinery Tracker provides source-specific refinery IDs. These can be retained as canonical IDs initially, provided the source identity remains stable.

Additional sources can be mapped to the same canonical refinery after matching and validation.

---

## 4.3 silver_refinery_source_map

**Purpose:** Maintain relationships between canonical refinery identities and source-specific refinery identifiers.

This table prevents duplicate refinery creation when different sources refer to the same physical refinery.

### Schema

| Column | Data type | Description |
|---|---|---|
| `refinery_id` | STRING | Canonical refinery identifier |
| `source_name` | STRING | Source system |
| `source_refinery_id` | STRING | Source-specific refinery ID |
| `source_refinery_name` | STRING | Name used by source |
| `match_method` | STRING | How the refinery was matched |
| `match_status` | STRING | verified / pending / rejected |
| `created_at` | TIMESTAMP | Mapping creation timestamp |

### Matching principles

- Prefer stable source identifiers.
- Use country, city, operator and other attributes to assist matching.
- Do not automatically merge records based only on similar names.
- Ambiguous refinery matches must be reviewed.
- Unmatched refinery references can remain unresolved until sufficient evidence exists.

Example:

| refinery_id | source_name | source_refinery_id |
|---|---|---|
| eia-ar-el-dorado-lion-oil | refinery_tracker | eia-ar-el-dorado-lion-oil |
| eia-ks-el-dorado-sinclair | refinery_tracker | eia-ks-el-dorado-sinclair |

These are two separate refinery identities despite sharing the same refinery name.

---

## 4.4 silver_classification_results

**Purpose:** Store predictions generated by the TF-IDF and Logistic Regression classifier.

One document can have multiple classification results across different model versions or execution runs.

### Schema

| Column | Data type | Description |
|---|---|---|
| `classification_id` | STRING | Unique classification execution ID |
| `document_id` | STRING | Associated document |
| `predicted_class` | STRING | Predicted document category |
| `class_probabilities` | MAP<STRING, DOUBLE> | Probability for each class |
| `model_name` | STRING | Classifier name |
| `model_version` | STRING | Model version |
| `feature_pipeline_version` | STRING | TF-IDF pipeline version |
| `classified_at` | TIMESTAMP | Classification timestamp |
| `classification_status` | STRING | completed / failed |

### Classification categories

| Category | Description |
|---|---|
| `confirmed_outage` | Document explicitly reports an outage |
| `possible_outage` | Potential disruption with uncertain operational impact |
| `planned_maintenance` | Scheduled maintenance or turnaround |
| `unrelated` | No relevant outage information |

### Classification workflow

1. Retrieve eligible documents from `silver_documents`.
2. Convert text into TF-IDF numerical features.
3. Apply the trained Logistic Regression model.
4. Store predicted class and class probabilities.
5. Record model version and execution metadata.
6. Identify relevant documents for LLM extraction.

### Important considerations

- All eligible text documents are included, including unrelated articles.
- Documents without usable text are excluded from classification.
- Classification results are versioned.
- A prediction of `confirmed_outage` does not represent human confirmation.

---

## 4.5 silver_outage_candidates

**Purpose:** Store structured outage-event candidates extracted from source documents or imported from structured datasets.

One document can produce multiple outage candidates.

### Schema

| Column | Data type | Description |
|---|---|---|
| `candidate_id` | STRING | Unique outage candidate identifier |
| `document_id` | STRING | Primary source document |
| `refinery_id` | STRING | Matched canonical refinery ID |
| `refinery_name_extracted` | STRING | Refinery name extracted from source |
| `unit` | STRING | Affected processing unit |
| `outage_type` | STRING | planned / unplanned / unknown |
| `operational_status` | STRING | Full shutdown / partial shutdown / unknown |
| `cause` | STRING | Reported outage cause |
| `start_date` | DATE | Outage start date |
| `start_date_precision` | STRING | day / month / unknown |
| `expected_restart` | DATE | Expected restart date |
| `restart_date_precision` | STRING | day / month / unknown |
| `offline_capacity_bpd` | DOUBLE | Reported offline capacity |
| `expected_duration` | STRING | Reported expected duration |
| `extraction_method` | STRING | local_llm / structured_source |
| `extraction_model` | STRING | Extraction model name |
| `extraction_model_version` | STRING | Extraction model version |
| `evidence` | ARRAY<STRUCT> | Supporting evidence for extracted fields |
| `validation_status` | STRING | valid / needs_review / invalid |
| `created_at` | TIMESTAMP | Candidate creation timestamp |
| `updated_at` | TIMESTAMP | Last update timestamp |

### Evidence structure

Each extracted field should have supporting evidence.

Proposed structure:

```json
[
  {
    "field_name": "start_date",
    "evidence_text": "on December 12",
    "source_document_id": "document-123"
  },
  {
    "field_name": "cause",
    "evidence_text": "following a technical malfunction",
    "source_document_id": "document-123"
  }
]
```

This structure can be extended with source offsets, page numbers and extraction metadata.

### Extraction methods

**Local LLM**

Used for unstructured text such as news articles and NRC incident descriptions.

The local Qwen model runs through Ollama on the Windows PC.

**Structured source**

Used for existing structured outage information, particularly Refinery Tracker.

Structured records should be transformed directly instead of unnecessarily sending them through the LLM.

### Validation rules

- Unknown values remain NULL.
- Preserve date precision.
- Do not infer an outage start date from an article publication date.
- Do not infer a shutdown from an incident report without supporting evidence.
- Validate extracted JSON against a fixed schema.
- Validate dates, numeric values and evidence references.
- Retain extraction model and version.

### Candidate ID strategy

Candidate IDs should be deterministic where a stable event identity can be established.

Reprocessing the same source event should not create duplicate candidates.

When event identity is ambiguous, retain separate candidates until sufficient evidence is available.

---

## 4.6 silver_candidate_sources

**Purpose:** Link outage candidates to all documents supporting or reporting the event.

This table supports multiple articles referring to the same real-world outage.

### Schema

| Column | Data type | Description |
|---|---|---|
| `candidate_id` | STRING | Associated outage candidate |
| `document_id` | STRING | Supporting document |
| `source_role` | STRING | primary / supporting |
| `linked_at` | TIMESTAMP | Link creation timestamp |

### Example

Three publishers report the same refinery shutdown.

Instead of creating three separate Gold outages, the system can associate the three documents with one candidate.

| candidate_id | document_id | source_role |
|---|---|---|
| event-001 | article-101 | primary |
| event-001 | article-102 | supporting |
| event-001 | article-103 | supporting |

### Important considerations

- Preserve every source document.
- Do not automatically merge candidates based only on matching names or dates.
- Event matching must consider refinery, unit, time period and supporting evidence.
- Ambiguous associations require review.

---

## 4.7 silver_review_decisions

**Purpose:** Store analyst decisions, corrections and review history.

Analysts use the review application to approve, reject or request changes to outage candidates.

### Schema

| Column | Data type | Description |
|---|---|---|
| `review_id` | STRING | Unique review identifier |
| `candidate_id` | STRING | Candidate under review |
| `reviewer_id` | STRING | Analyst identifier |
| `decision` | STRING | approved / rejected / needs_changes |
| `corrected_values_json` | STRING | Corrected candidate fields |
| `comments` | STRING | Analyst comments |
| `reviewed_at` | TIMESTAMP | Review timestamp |

### Review workflow

1. Candidate enters Silver with `validation_status` and initial review state.
2. Analyst opens the candidate in the review application.
3. Analyst examines source evidence.
4. Analyst approves, rejects or requests corrections.
5. Corrections are recorded separately.
6. The original extraction remains unchanged.
7. The latest valid review decision determines the current review status.

### Audit principles

- Never overwrite original LLM output.
- Every review action creates a new review record.
- Preserve previous decisions.
- Record corrected values and reviewer identity.
- Only approved events are eligible for Gold promotion.

---

# 5. Bronze-to-Silver Mapping

The following mapping defines how existing Bronze tables feed Silver.

| Bronze table | Silver destination |
|---|---|
| `publisher_rss_articles` | `silver_documents` |
| `eurooilwatch_articles` | `silver_documents` |
| `nrc_incidents` | `silver_documents` |
| `nrc_refinery_candidates` | Filtered reference to NRC documents |
| `refinery_tracker_incidents_identified` | `silver_documents` and candidate processing |
| `refinery_tracker_outage_events_identified` | `silver_outage_candidates` and `silver_candidate_sources` |
| `refinery_tracker_refineries_identified` | `silver_refineries` and `silver_refinery_source_map` |

### Duplicate prevention

`nrc_refinery_candidates` contains a filtered subset of `nrc_incidents`.

Therefore, an NRC incident must not be inserted twice into `silver_documents`.

The existing `document_id` should be used to associate the filtered NRC candidate with its original document.

Refinery Tracker's directory records are refinery entities, not source documents, and therefore belong in the refinery master tables.

---

# 6. Processing Architecture

## Step 1: Standardize documents

Databricks reads source records from Bronze and transforms them into a common document schema.

Activities:

- Standardize column names.
- Normalize source metadata.
- Preserve document IDs.
- Generate IDs where missing.
- Normalize timestamps and dates.
- Retain source URLs and content hashes.
- Store available text.

Output: `silver_documents`

## Step 2: Standardize refinery identities

Databricks transforms refinery directory information into a canonical refinery master.

Activities:

- Normalize refinery names.
- Convert capacity values to numeric types.
- Validate geographic coordinates.
- Preserve capacity basis and verification.
- Preserve source refinery IDs.
- Build source-to-refinery mappings.

Outputs:

- `silver_refineries`
- `silver_refinery_source_map`

## Step 3: Classify documents

The TF-IDF and Logistic Regression classifier processes eligible text documents.

Activities:

- Generate TF-IDF features.
- Apply the trained classifier.
- Calculate class probabilities.
- Store prediction and model metadata.
- Track performance using MLflow.

Output: `silver_classification_results`

## Step 4: Extract outage information

Relevant documents are selected for deeper processing.

The workflow:

1. Databricks selects relevant documents.
2. A batch is transferred to the local extraction environment.
3. Ollama runs the local Qwen model.
4. The LLM returns structured JSON.
5. Python validates the extraction.
6. Results are returned to Databricks.
7. Silver candidates are created.

Structured Refinery Tracker outage records can bypass LLM extraction.

Output: `silver_outage_candidates`

## Step 5: Link supporting sources

Associate additional documents with existing outage candidates where the same real-world event is established.

Output: `silver_candidate_sources`

## Step 6: Human review

The analyst review application displays candidates and their supporting evidence.

Analysts approve, reject or request changes.

Output: `silver_review_decisions`

## Step 7: Gold promotion

Only approved events are eligible for the Gold layer.

Gold will contain confirmed outage records and aggregated reporting metrics.

---

# 7. Data Quality and Validation Rules

All Silver tables must be validated before their data is used downstream.

| Area | Validation rule |
|---|---|
| Document identity | No duplicate document IDs |
| Source provenance | Retain source name and available source references |
| Refinery identity | No duplicate canonical refinery IDs |
| Refinery matching | Ambiguous matches must not be automatically merged |
| Classification | Predictions must belong to the four supported classes |
| Model lineage | Retain model and feature pipeline versions |
| Extraction | Validate JSON and required schema |
| Evidence | Evidence must reference an available source document |
| Dates | Preserve original precision and flag invalid values |
| Capacity | Numeric conversion without replacing missing values with zero |
| Candidates | Candidate identity must be stable across repeat processing |
| Reviews | Preserve decision history and corrected values |
| Gold eligibility | Only approved candidates may be promoted |

Delta Lake primary-key and foreign-key relationships will be enforced through validation logic and processing jobs rather than assumed to be automatically enforced.

---

# 8. GitHub Project Structure

The proposed repository structure:

```text
refinery-outage-intelligence/
│
├── docs/
│   ├── bronze_validation_report.md
│   └── silver_data_model.md
│
├── src/
│   ├── ingestion/
│   ├── common/
│   ├── validation/
│   │
│   ├── classification/
│   │
│   ├── extraction/
│   │
│   └── silver/
│       ├── build_silver_documents.py
│       ├── build_silver_refineries.py
│       ├── build_refinery_source_map.py
│       ├── build_classification_results.py
│       ├── build_outage_candidates.py
│       └── build_candidate_sources.py
│
└── notebooks/
    └── silver/
```

The analyst review application will write to `silver_review_decisions` through a controlled application workflow.

All project code, notebooks, schemas and documentation will be maintained in GitHub.

Raw datasets, secrets, credentials, model weights and generated data artifacts will remain outside Git unless explicitly appropriate.

---

# 9. Implementation Roadmap

Implementation will proceed incrementally.

| Phase | Task | Status |
|---|---|---|
| 1 | Bronze ingestion | Completed |
| 2 | Bronze validation | Completed |
| 3 | Silver data model design | Finalized |
| 4 | Build `silver_documents` | Pending |
| 5 | Build `silver_refineries` | Pending |
| 6 | Build `silver_refinery_source_map` | Pending |
| 7 | Prepare labelled classification dataset | Pending |
| 8 | Train TF-IDF + Logistic Regression | Pending |
| 9 | Build classification results pipeline | Pending |
| 10 | Implement local LLM extraction | Pending |
| 11 | Build outage candidates and source links | Pending |
| 12 | Implement analyst review | Pending |
| 13 | Build Gold tables and dashboards | Pending |

---

# 10. Final Architecture Decisions

The following decisions are fixed for the initial project implementation:

1. Preserve source document IDs wherever available.
2. Generate deterministic IDs only when required.
3. Classify all eligible text documents, including unrelated documents.
4. Keep classification results versioned.
5. Use the local LLM for structured extraction rather than document classification.
6. Store structured outage candidates separately from source documents.
7. Support multiple outage candidates per document.
8. Support multiple supporting documents per outage candidate.
9. Preserve refinery source identities through a mapping table.
10. Store analyst decisions and corrections separately.
11. Preserve original model-generated extractions.
12. Promote only analyst-approved events into Gold.

## Conclusion

The Silver layer provides the standardized data foundation for the Refinery Outage Intelligence project.

It connects source ingestion, machine learning classification, local LLM extraction, refinery identity resolution and analyst validation.

The next implementation task is to create and validate `silver_documents` in Databricks before proceeding to the refinery master and subsequent processing pipelines.

**Silver is the bridge between raw source data and actionable refinery outage intelligence.**
