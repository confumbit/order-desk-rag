# Pharmacy order desk — revised first release

Historical review. The [two-tool architecture](architecture.md#4-application-and-api) supersedes earlier proposals. Start with the [roadmap](roadmap.md) for current work and progress. Consult the [architecture](architecture.md) and [Phase 1 mapping](phase-1-migration.md) for implementation.

This historical companion to architecture.md assumes WhatsApp history and item-wise sales are available. Verify the date range, sales granularity, catalogue and distributor files before promising features. Start with a weekly purchasing review and an inquiry follow-up report. Give the assistant access to the same tested metrics as the reports.

## 1. Establish what the exports can answer

| Check | What it unlocks | Fallback if absent |
| --- | --- | --- |
| Sales dates, product IDs, pack units, returns, cancellations and invoice lines | Net sales by SKU and period | With monthly totals, preserve monthly granularity. Label gross sales if returns are unknown. |
| Shared order reference or reliably recorded channel on invoices | Verified WhatsApp sales | Report chat requests and confirmed chat orders separately. Omit channel sales if attribution is impossible. |
| Chat sender role, timestamp, local time zone, opening hours, automated replies, media availability | Response times and unanswered inquiries | Show elapsed time if hours are unknown. Count unreadable media separately. |
| Full product master including unsold items, verified category and pack details | Catalogue gaps and category rankings | Label unmatched names as unresolved. Absence from the sales file only means no recorded sale in that file. |
| Inventory history, current usable stock, incoming orders, lead time and expiry | Stockout verification and quantity planning | Use explicit staff statements as reported shortages. Ask staff to check stock before ordering. |
| Actual acquisition cost and net selling price on a common unit basis | Historical gross margin comparisons | Omit profit rankings. Keep supplier terms and service comparisons outside the first release. |

Document missing days, duplicates, export cutoffs and overlap between sources. Calculate linkage coverage among eligible chat orders and separately report how many POS lines have known channel. A ratio of all chat inquiries to all sales cannot estimate channel share.

## 2. Preserve evidence at the right level

Keep source messages with stable IDs, sender roles and timestamps. Use time gaps to propose boundaries. Connect replies, reminders and next-day pickups to an open request when there is evidence. Split unrelated orders in the same thread. Flag uncertain boundaries.

Maintain these records alongside the product master and invoice lines.

| Record | Essential details |
| --- | --- |
| Inquiry | ID, pseudonymous customer, first inbound time, first meaningful staff response, observation cutoff, whether a response was expected |
| Requested item | ID, inquiry ID, original mention, requested quantity and unit if stated, candidate SKU, match status, verified category if known |
| Item event | Requested item ID, time, event type, source message ID, supporting redacted excerpt, reviewer or extractor version |
| Sale link | Requested item ID, invoice line ID, allocated units, link method, confidence tier, original or alternate SKU |

Track availability, response, order intent, substitute offered, substitute accepted, pickup or delivery, cancellation and sale evidence independently. A staff reply may cover only one line. Preserve unknowns. Reserve “confirmed catalogue gap” for a verified product absent from the full master. Review ambiguous strength, formulation, ingredient combinations and pack size before merging names.

Prefer explicit order links. Treat customer, product, quantity and timing as supporting evidence for possible links. Calibrate time windows on reviewed examples. Exclude ambiguous matches from verified sales. Prevent allocations exceeding invoice quantities and account for returns. A missing match is inconclusive.

**Acceptance example.** A customer requests A and B, repeats A the next morning, and staff say A is unavailable but offer C. The customer accepts C and a linked invoice records C. B receives no reply. Count one inquiry, one request each for A and B, one reported shortage for A, one substitution sale for C and one unanswered item for B once its deadline passes. The inquiry received a reply. Do not count a sale of A or infer a lost sale for B.

## 3. Define the reports before building chat

| Question | Default measure |
| --- | --- |
| Top ten sold overall | Sum posted pack quantities less returns by exact SKU, excluding voids. Show net revenue as a separate ranking when available. State the unit and period. |
| Top ten sold through WhatsApp | Same calculation restricted to verified channel sales, counting each line once. Show attributable coverage. Offer separate lists for requested items and confirmed orders. |
| When do we miss inquiries? | Group by local inquiry start hour, weekday and part of month. Show eligible inquiries, overdue without reply at the deadline, late replies, still unanswered at cutoff and overdue rate. Separate after-hours arrivals. |
| Which products are frequently unavailable? | Distinct request lines with explicit staff shortage evidence, distinct customers and days, eventual outcomes and unknown availability. Show reported shortages divided by all eligible requests for that SKU, labelled as a reporting rate. |
| Which products or categories get asked about most? | Count distinct inquiries per SKU or category, plus unique customers. Deduplicate within a category and show unresolved share. Separate availability checks from explicit orders. |

Agree on the business-hours response target with staff. Acknowledgement bots do not qualify. Include only inquiries whose deadline has elapsed in deadline comparisons. Measure promised delivery delays separately using promised and observed completion times. Flag small denominators and incomplete periods. With one month, describe observed peaks only.

## 4. Turn findings into purchasing actions

Generate a shortlist with SKU or unresolved phrase, net sales, explicit order requests, distinct customers and days reporting shortages, later fulfilment, accepted alternatives, unknown outcomes and redacted evidence. Keep counts visible. Start by sorting confirmed shortage cases by distinct affected customers, then by days affected. Review high-volume sellers separately for replenishment.

- **Buyer** checks current inventory and pending receipts for repeated shortages. Reviews verified off-catalogue requests for possible listing.
- **Desk lead** investigates unanswered lines, delays and price objections. Keep these out of the shortage count unless separate evidence supports it.
- **Pharmacist** reviews potential alternatives using a validated product mapping. Report observed offers, acceptances, linked purchases and unknown outcomes. Never infer interchangeability from name similarity or optimize patient recommendations for margin.

Record the review decision, reason and subsequent result. Compare repeated shortage reports per request and unsold stock after changes when data permits. Avoid adding inquiry counts to sold units or presenting potential demand as lost revenue.

## 5. Build and validate in sequence

1. Audit exports, reconcile sales totals and manually label a small varied sample. Include mixed languages, media-only requests, repeated messages, partial fills, delayed pickups and competing invoice matches. Have two reviewers independently label a subset and resolve disagreements.
2. Implement the reports with reviewed labels first. Check that staff would act on the shortlist. Add a lightweight way to record order reference, channel and reason for non-fulfilment during normal work.
3. Benchmark simple extraction and matching against the reviewed sample before investing in training. Expand toward the proposed 300–500 conversations as needed for rare cases. Measure per-class precision and recall, SKU false matches and abstentions, duplicate requests, linkage precision and coverage, and errors in the actual top-ten lists. Hold out customers and later dates when enough history exists.
4. Add a read-only assistant over named, parameterized reports. Return filters, dates, units, denominators, coverage and evidence for each answer. Use search for examples and exploratory themes. Verify that the cited messages support each claim. Test requests for missing data and require an explicit unavailable result.
5. Keep identifiable records restricted. Minimize and redact before external processing, including logs, embeddings and test fixtures. Use synthetic data for public demos. Treat messages as untrusted data. Restrict transcript access by role and define retention and deletion procedures.
6. Add forecasting and scheme optimization only after collecting inventory movements, actual terms and enough replenishment cycles for a chronological comparison against existing practice. Compare shortages, inventory value and expiry waste together.
