# Phase 1 — August 2026 data migration

This is the implementation plan for [sections 1 and 2 of architecture.md](architecture.md#1-create-the-postgresql-schema). Load products before August sales. Import the prepared WhatsApp package independently. File paths below are relative to the project root. Phase 1 ends at validated data ready for indexing. It requires no model calls or public upload API.

This plan records the private August migration. The ingestion scripts, schema and Marg extraction tools are excluded from the shared checkout. For a published snapshot, follow the [retrieval setup](../docs/operations.md#live-retrieval). Reproducing the import requires the authorized private tools and inputs.

## 1. Choose the input

Use `data/raw/date_wise_item_sales_2026-08.csv` for the initial load. Its 56-column header includes an empty `Patient Mobile` field. SHA-256 of the profiled file:

```text
cc5854ae96a236475334c5fb12fb361efe7de1ab0e887237b429d1c47e5eab24
```

Exclude `date_wise_sale_1.csv`, the patient-mobile export and the ERP backup regardless of location. Use only the selected Marg tables for product reconciliation. The private Marg report notes document signs and rounding.

Exclude the mobile variant from population. Never import patient details or generate customer tokens for sales. Keep ledger and bill identifiers restricted to POS reconciliation. Any later chat-to-sale comparison uses only the resolved item and approximate time.

## 2. Create the schema

On Aiven for PostgreSQL, enable the [vector extension](https://aiven.io/docs/products/postgresql/howto/use-pgvector) once per target database with `CREATE EXTENSION IF NOT EXISTS vector;` using the setup role. Create the six tables in `ingestion/schema.sql`. Start with `products` and `sales`. Follow section 4 for the prepared chats. Keep import checks, errors and reconciliation reports in local Python scripts and files. No administrative tables are needed.

### Products and sales

| Table | Primary key | Fields |
| --- | --- | --- |
| `products` | `code text` | Internal Marg code. Map `billname` to `canonical_name`, `product` to `product_name`, `packing` to `pack_size` and `unit` to `item_unit` where verified |
| `sales` | `(source_month date, source_row bigint)` | All fields mapped below, including nullable `item_code text` referencing `products.code` |

Use the first day of the file month and the one-based parsed record number after the header as the sales key. Require every sale date to fall in August 2026 for this load. Assume Asia/Kolkata for local reporting until confirmed. Preserve identifiers as text, including leading zeros.

Keep bill and item details directly on each sales line. Count bills by the distinct combination of store, date, bill number and ledger. Restrict ledger access. Index sales by date and item code. Keep the invoice name even if catalogue descriptions change. Use a left join for optional catalogue details so unmatched rows remain visible.

### Populate the product key

1. Load `data/raw/item-catalogue.csv` keyed by `code`. Check uniqueness and isolate the seven malformed rows for review. For August, use the matching ERP copy in `marg-extraction/` to supplement missing sold codes from active `PRO.CODE`, `BILLNAME` and `UNIT`. Keep a local discrepancy report. Preserve valid catalogue entries and leave unavailable attributes null.
2. Use the August bill and line selection rules in the private Marg report notes. The authoritative join is `DIS.CODE = PRO.CODE`. Read each line’s internal code during population. The CSV’s Item Code represents `PRO.NAME` with numeric padding removed, falling back to `PRO.CODE` when blank in this export.
3. For the existing CSV, reconcile by date, bill number, line type, exported Item Code, Item Name and Item Unit. Require identical counts per group and exactly one distinct internal code per group. Assign that code to each original row without multiplying repeated lines. Never guess a code for ambiguous rows. Keep those sales with a null reference and flag them for review.
4. Verify 28,462 linked lines and 7,927 distinct sold codes for August after supplementation. Of the 733 lines missed by the CSV-only lookup, 548 have internal codes in the catalogue CSV and 185 use 148 codes found only in the ERP copy among the two sources. If only CSVs are available, require a unique normalized catalogue `name`, `billname`, `unit` match as a tuple and report incomplete coverage.

### CSV mapping

| Source columns in order | Target fields in order | Type or rule |
| --- | --- | --- |
| Date, Bill No#, Ledger Code, Store/Godwon, Created Time | sale_date, bill_no, ledger_code, store_code, created_time | Types in order are `date, text, text, text, time` |
| Item Code | Lookup only | Store the resolved internal code in `sales.item_code` |
| Item Name, Item Unit | item_name, item_unit | Preserve invoice text. Blank unit becomes null |
| Type, Qty | line_type, qty | `text` in Sale or S/Re, `numeric(18,3)` |
| Rate, MRP, Purc.Rate | rate, mrp, purchase_rate | `numeric(19,5)` |
| GST % | gst_pct | `numeric(10,5)` |
| Discount, Bill Disc, Amount, Tax Amount, Cess Amt | discount, bill_discount, amount, tax_amount, cess_amount | `numeric(19,3)` each |
| Bill Amount, Net Sale Amt, MRP Amt, Purc.Amt | bill_amount, net_sale_amount, mrp_amount, purchase_amount | `numeric(19,3)` each |

Mapping version 5 validates the original export against the source totals below, then divides all twelve currency columns by ten exactly once. Keep quantities, percentages and identifiers unchanged. August net including returns in Aiven is 1,055,292.079 scaled units. The message transformation uses the same scale for identified monetary amounts. Original sources remain restricted and unmodified.

Derive month from sale date. Ignore the remaining empty fields, including patient identifiers. Report changed headers or newly populated unmapped columns for review without logging their values. Reject malformed decimals and excess precision before casting. Keep the recorded signs. Never reapply discounts, negate returns again or sum Bill Amount and Net Sale Amt together.

**Identity rules**

- Preserve every source ordinal. There are 78 rows beyond the distinct full-row count. The file has no reliable unique line ID. Deduplicating by content or bill and item would remove recorded lines.
- Keep Type on the line. There are 290 mixed bills. Retain the 66 zero-quantity Sale rows, flag them and verify their net amount sums to zero.
- Seven item codes span conflicting names and units across 76 lines. Check original combinations during import and group stored sales by the resolved internal code. Missing units remain unknown. Never rank mixed quantities as equivalent packs.

## 3. Load, reconcile and recover

1. Implement a local Python admin command with a dry run and an apply mode. Read with a CSV parser supporting a UTF-8 BOM, compute checksums for the catalogue, ERP inputs and sales file, validate the header, and produce the control totals below using decimal arithmetic. No writes in dry run.
2. Check required fields, dates, precision, line types, signs and consistent bill metadata. Report errors by record number and field without raw values. Run one import at a time.
3. If August is already loaded, compare resolved codes and mapped fields by record number. Skip an identical import. Stop on differences and require an explicit month replacement. Never append a revised export to an existing month.
4. Load products and validated sales lines together using Psycopg 3 `COPY FROM STDIN`. The August loader stops on conflicts and has no destructive replacement mode. Verify that the sales schema and import mapping contain no customer token or patient details.
5. Compare SQL totals to the independent CSV controls overall and by day, bill, item combination, unit and line type. Commit only on agreement. Otherwise roll back. Save the checksum and aggregate results locally. SQL reports can run before chats arrive.

### Acceptance totals measured from the August file

| Check | Expected |
| --- | ---: |
| Columns / data rows / distinct full rows | 56 / 28,462 / 28,384 |
| Dates / bills / mixed bills | 31 / 7,478 / 290 |
| Sale / S/Re lines | 27,904 / 558 |
| Item codes / observed variants / blank units | 7,920 / 7,927 / 7 |
| Signed quantity checksum across units, for import testing only | 68,159.500 |
| Amount / Tax Amount | 10,001,738.42 / 551,182.37 |
| Sale net / return net | 10,771,165.85 / −218,245.06 |
| Net Sale Amt including returns | **10,552,920.79** |
| Lines failing Amount + Tax Amount = Bill Amount = Net Sale Amt | 0 |

These are signed line totals before bill-level rounding. Compare exactly at source precision. A different checksum requires a new profile and reviewed controls. Never silently replace the expected totals with the database output.

## 4. August WhatsApp package

Use `data/raw/episodes.jsonl`. Keep the source README and summary alongside it. The file contains 743 unique episode IDs, 512 replacement chat IDs and 4,688 messages. Preserve both levels of grouping. A proposed mapping uses `episode_id` as the segmented conversation key and the source `conversation_id` as the chat token. Confirm this interpretation before loading.

Map `speaker` values store and customer to true and false respectively. Preserve `message_id`, `sequence`, text and sanitized attachment descriptions. No reply ID is supplied. Separate order labels and item evidence from searchable dialogue.

**Timestamp validation:** All 4,688 messages include ISO 8601 `sent_at` values with the +05:30 offset. Preserve the original instant and verify that the local date agrees with `date`. Use `sequence` for ordering within each episode when times tie. Flag missing or invalid timestamps.

| Table | Column | Type | Meaning |
| --- | --- | --- | --- |
| `conversations` | `conversation_id` | text | Primary key from the upstream segmentation |
| `conversations` | `customer_token` | text | Stable pseudonym for the WhatsApp number or chat |
| `messages` | `conversation_id` | text | Supplied parent conversation |
| `messages` | `message_id` | text | Source message ID, unique within the conversation |
| `messages` | `customer_token` | text | Same chat token for incoming and outgoing messages |
| `messages` | `is_from_me` | boolean | True for messages sent by the account that owns the export, false for messages received from the other account |
| `messages` | `content` | text | Redacted message text, text extracted from an image, or a marker such as `[location shared]` |
| `messages` | `sent_at` | timestamptz | Original send timestamp |
| `messages` | `source_sequence` | integer | Unique source sequence within the episode to preserve timestamp ties |
| `messages` | `reply_to_id` | text, nullable | Original referenced message ID when supplied |

Use `(conversation_id, message_id)` as the message primary key. Make `(conversation_id, customer_token)` unique on conversations and reference that pair from messages so mismatched tokens cannot be stored. One chat can have many conversations. Keep unresolved reply IDs and flag ambiguous or missing targets.

Map `is_from_me` from source sender metadata. Flag missing or ambiguous direction and stop the import for review. Never guess from the chat token or text. Test both directions in the same chat and verify that the token stays constant while the flag changes. Keep sender labels out of `content`. Use `[unreadable image]` for failed text extraction and exclude placeholders from medicine evidence. Keep raw phone numbers, coordinates and evaluation labels out of content.

Index messages by `(conversation_id, sent_at, message_id)`. Compute start and end from the earliest and latest send times across the full conversation before applying report filters. Prefer source sequence when available. Message ID breaks remaining ties for display only. Flag uncertain ordering for sequence-sensitive analysis.

Load parents before messages in one transaction. Reject orphan messages, token mismatches, duplicate input keys and unsafe content. Skip unchanged records on replay and stop on conflicts. Reconcile membership, timestamps and reply references. Test adjacent conversations from one chat, long pauses, equal timestamps and single-message conversations. Verify sales controls remain unchanged.

## 5. Medicine mentions and conversation embeddings

Create both tables during setup. Each references `conversations.conversation_id` using the segmented episode key. Use ordered, nonempty arrays of distinct message IDs to keep six tables. Validate every ID against `messages` in the same episode before writing. Arrays have no per-element foreign key, so check for orphan IDs after updates and invalidate affected records.

### medicine_mentions

One row per distinct mention, even when several messages supply evidence. Multiple medicines in one message get separate rows.

| Column | Type | Rule |
| --- | --- | --- |
| `mention_id` | text primary key | Stable identifier derived from episode, ordered evidence IDs and source item position or text span |
| `conversation_id` | text | Required episode foreign key |
| `evidence_message_ids` | text[] | Required supporting messages in source order |
| `raw_mention` | nonempty text, required | Exact redacted phrase from message text or sanitized attachment description |
| `normalized_name` | text, required | Searchable phrase preserving strength, formulation and pack distinctions |
| `item_code` | text, nullable | Verified foreign key to `products.code`. Join for the catalogue name |
| `provenance` | text | Required source such as supplied, extracted or reviewed |

Profile the August input before separating evaluation data. It contains 3,752 item annotations, including 3,049 populated SKU values and 703 with both SKU and catalogue name missing. These are source counts, not guaranteed final row counts. Validate SKU identity and evidence before using a supplied match. A valid code alone cannot prove the product was identified correctly.

Keep held-out labels and their evidence links outside retrieval. For eligible records, retain unresolved mentions with null codes. If the episode has no identifiable phrase for a label, discard that label and retain the underlying messages. Recover phrases only from supporting text, never by copying an inferred catalogue name. Index episode, item code and normalized name. Test repeat imports, two products in one message and one mention spanning multiple messages.

### conversation_chunks

Each row represents one searchable passage. Create the empty table in Phase 1. Populate it during [retrieval indexing](architecture.md#3-build-the-retrieval-indexes) after source validation. All fields are required.

| Column | Type | Rule |
| --- | --- | --- |
| `chunk_id` | text primary key | Stable key shared with BM25, derived from build, episode and chunk position |
| `conversation_id` | text | Episode foreign key |
| `chunk_index` | integer | Zero-based position within the episode |
| `message_ids` | text[] | Ordered source references used to reconstruct the dialogue |
| `embedding` | vector(768) | One nonzero, finite document embedding for cosine search |
| `embedding_model` | text | Model identifier and revision where available |
| `content_hash` | text | Digest of the exact rendered passage |
| `build_version` | text | Fingerprint of dataset, model settings, rendering and chunking rules |

Enforce uniqueness on `(build_version, conversation_id, chunk_index)`. Validate complete coverage of eligible episodes, including those without mentions. Test overlapping passages, stale hashes, wrong dimensions and model mismatches. Search only the active build. Keep the original messages available for citations and re-embedding.

## 6. Handoff

The private August loader maps episode IDs to conversations and chat IDs to tokens. It reconstructs seven malformed catalogue records from the active ERP product master. Missing message content uses `[content unavailable]`. The loader preserves 94 literal catalogue matches and validates 3,613 additional phrases against the referenced messages using the private August span file. Review of the final 45 recovered 10 names and discarded 35 unsupported labels. Two recovered names had conflicting SKU links which were cleared. The resulting 3,717 named mentions include 690 without an SKU. A matching substring verifies wording only. Check individual assignments when multiple items share evidence. Supplied mappings are source annotations, not independent predictions. No held-out split was supplied. Before benchmarking, isolate any held-out annotations and evidence links from retrieval.

Deliver the six-table schema, the local loader, a versioned mapping and aggregate reconciliation report, plus synthetic tests for idempotent replay, duplicate-looking lines, mixed returns, ambiguous variants, failed imports and conversation membership. Keep real exports, backups, keys and customer identifiers out of commits and CI. Record which checks passed before starting [retrieval indexing](architecture.md#3-build-the-retrieval-indexes).
