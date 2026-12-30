---
title: "Valid Markdown, Wrong Medicine: Auditing Healthcare PDFs for RAG"
published: true
description: "Auditing Taiwan NHIA oncology PDFs on OpenShift AI 3.5.7: 87/100 fast TableFormer cells (with original PDF P044 proof), live 9.69 clause-table binding, dual-write metadata, and a controlled 2x2 OCR matrix."
tags: openshift, ai, rag, python
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/05-cover.png?v=9
---

One cell in our index said a cancer drug was not reimbursed. The same cell also gave the score needed to qualify: IC >= 5%. The Markdown was valid, no error was raised, and it went straight into the search index.

Auditing Taiwan's National Health Insurance Administration (NHIA) Chapter 9 oncology bulletins on Red Hat OpenShift AI (RHOAI) 3.5.7 exposed where clean pipelines quietly break on clinical documents. A 100-cell hand audit of fast TableFormer found **13 corrupted cells** (87/100 clean), while reading-order table binding and rule retirement closed stale-rule leaks — proven live on Clauses **9.67 and 9.69**, with other update types tested in our harness. On scanned pages, deleting spaces Docling added between Chinese characters restored **5 of 6** searchable clinical phrases (up from **0/6**).

*(Part 05 of our ["Showroom to Bare Metal"](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) series and Part 2 of our 3-part Sovereign RAG deep dive — written to stand completely on its own.)*

---

## 1. Why Clinical Bulletins Break Textbook Chunkers

When an oncologist or hospital pharmacist checks whether a high-cost targeted therapy qualifies for coverage under Taiwan's NHIA *(健保署)* rules, retrieving the wrong indication limit or an outdated amendment creates direct financial clawback and patient-safety risk.

Textbook fixed-character RAG pipelines assume documents are flat, static prose. Real healthcare reimbursement manuals violate all three assumptions at once:

- Wide multi-page biomarker matrices: Immune-checkpoint tables span 10 columns across consecutive pages with dense wrapped cells and zero clause headers on continuation pages.
- Shared-page drug rules: Three distinct cancer drugs with indication-specific duration limits share one PDF page alongside inline clinical lab measurements.
- Rolling regulatory updates: Agencies publish future-dated two-column amendments, companion drug price lists, same-date corrections, and full-chapter replacements that must stage cleanly and retire older rules without breaking live queries.

> **Testbed & Context at a Glance**
>
> - Platform & Worker Stack: Built on the RHOAI 3.5.7 Kubeflow Pipelines v2 (KFP v2) plane from [Part 04](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k) using our UBI 9.7 worker (`rag-worker:ubi9`), Docling 2.159.2, Tesseract 5, Granite 278M, and Milvus 2.5.27. The 4-step DAG runs Stage 1 triage, Stage 2 per-page OCR and Docling parsing, Stage 3 embedding and Milvus upsert, and Stage 4 verification and MLflow logging on an 8 vCPU / 52 GB Single Node OpenShift (SNO) 4.20 lab below Red Hat's 32 vCPU / 128 GiB minimum.
> - Healthcare Corpus Used as Workload: Untouched public Taiwan NHIA Chapter 9 oncology rules (`nhia-sec9-1151123.pdf`, 109 pages, Republic of China [ROC] date 115/11/23 / 2026-11-23) plus December 2026 Clause 9.67 Ponatinib amendment and price bulletins (`nhia-amend-967-v2-1160101.pdf`, `nhia-price-967-v2-1160101.pdf`, effective 116/01/01 / 2027-01-01). We also rasterized Chapter 9 page 1 at 200 and 300 DPI for controlled OCR testing.

Before diving into each failure mode, the table below separates live cluster proofs from our stand-in harness — a local mock-Milvus Python suite in `15-test-ingestion-lifecycle.py` — and unbuilt production safeguards, all backed by our committed run receipt `lab_a3_results.json`:

| Data-Engineering Seam | What Broke First | Built & Verified vs. Not Built Yet |
| :--- | :--- | :--- |
| **10-col biomarker tables** | Fast TableFormer shifted P013, bled IC >= 5% into P044, dropped P051 cells, and split P072 | Built: header-preserving split, 87/100 clean live. Not built yet: selective Accurate mode & contradiction check |
| **Nested clause chunking** | Fixed chunks mixed 9.1.1, 9.1.2, and 9.1.3; loose regex matched lab values like 9.5 ng/mL | Built: trailing-dot regex (`9.1.1.`, `9.67.`) with clinical/time unit guards in stand-in harness |
| **2-col amendment & updates** | Fixed 48%-width column cut risked drift; tables bound to page end or fallback `GENERAL` tag; prose edits wiped tables; full-chapter, price, & same-date updates left old rows active | Built: dynamic "Original Rules" (原給付規定) column cut, reading-order table binding excluding `PictureItem`, prose-only table preservation, and retirement across full-chapter, price, & same-date updates — stand-in harness; table tagging & query also live |
| **Temporal staging & clock** | Early upload retired live rules; UTC clock lagged Taipei by 8h; old baseline revived repealed 9.67 | Built: Taipei UTC+8 clock, simulated 1160101 cutover, & Revival Guard live. Not built yet: query-time date filter |
| **Scanned clinical OCR** | Raw Docling OCR matched 0/6 clinical phrases because of spaces between Chinese characters | Built: per-page <40-char triage, blank-OCR fail-closed, & CJK space strip — 0/6 to 5/6 phrases live |

Separating verified controls from unbuilt production safeguards upfront keeps the engineering record clear. Two of these seams — fast table parsing and scanned digit OCR — still carry real software limits that require explicit upstream guardrails.

---

## 2. Auditing 100 Clinical Cells: Where Fast TableFormer Silently Breaks

Most RAG walkthroughs stop checking quality the moment a parser emits valid Markdown pipes. To verify whether Docling's table extraction held up on real clinical eligibility rules, we inspected **10 rows across 10 columns (100 cells total)** directly inside live Milvus chunks from the NHIA Chapter 9 PD-L1 immune-checkpoint biomarker matrix (`nhia-sec9-1151123.pdf`, pages 51–53, `lab_a3_results.json`). Because `10-compile-kfp-pipeline.py` switches to `TableFormerMode.FAST` on documents over 20 pages to protect CPU throughput, this 109-page bulletin ran in fast mode.

Our current `add_chunks()` implementation keeps every wide row intact and repeats Markdown headers across split chunks, so zero trailing columns were truncated. Even with all 10 columns preserved on every row, our live Milvus audit measured **87 / 100 clean cells (87.0%)** across 6 clean rows (P001, P015, P012, P021, P043, P052) and **13 corrupted cells across 4 rows**:

| Approval Code (Page) | Defective Cells | Exact Failure in Live Milvus Chunks |
| :--- | ---: | :--- |
| P013 combo row (p.51) | 2 / 10 | Approval code cell emitted blank; P013 shifted into Col 3 (P013 不需檢附報告 併用化療) |
| **P044 (p.52)** | **1 / 10** | **Col 5 (atezolizumab) merged "Not reimbursed" (本藥品尚未給付於此適應症) with IC >= 5% from an adjacent row** |
| P051 (p.52) | 2 / 10 | Col 3 (`CPS≧1`) and Col 4 (`不需檢附報告`) dropped cleanly to blank cells in fast mode |
| P072 (p.53) | 8 / 10 | Wrapped multi-line row split across two Markdown rows, slicing 8 drug cells mid-phrase |

Look closely at row P044 on page 52. In the original NHIA PDF (Figure 1, left), Column 5 (`atezolizumab (Ventana SP142)`) for P044 says **only** `本藥品尚未給付於此適應症` (not reimbursed for this indication). The `IC≧5%` qualification threshold belongs strictly to the neighboring rows **P042** above it (first-line monotherapy) and **P041** below it (second-line therapy).

Yet fast TableFormer bled `IC≧5%` vertically into P044 and wrote this exact row into Milvus with zero exceptions raised:

```text
| 泌尿道上皮癌第一線用藥(併用化療) | P044 | 本藥品尚未給付於此適應症 | TC≥1%
| 本藥品尚未給付於此適應症 IC≧5% | 本藥品尚未給付於此適應症 | ...
```

That single cell tells a downstream LLM that atezolizumab is not reimbursed for P044 while simultaneously supplying the qualification score (`IC >= 5%`) from an adjacent indication. Figure 1 puts the original 300-DPI PDF crop of page 52 directly beside the corrupted Milvus output so the parser defect is unmistakable.

![Real 300-DPI crop of NHIA Chapter 9 page 52 showing row P044 Column 5 atezolizumab reading solely Not Reimbursed in the source PDF while fast TableFormer bled IC >= 5 percent from neighboring rows P042 and P041 into the live Milvus Markdown chunk](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/pdf-p044-tableformer-proof.png?v=3)

_Figure 1: Source PDF ground truth vs. live Milvus output on page 52 — the PDF states atezolizumab is not reimbursed for P044, while fast TableFormer merged `IC >= 5%` from adjacent rows._

Header-preserving chunk splits are built and verified in `10-compile-kfp-pipeline.py`, while two deeper parser safeguards remain **recommended and not built yet**:

- Selective Accurate Mode (Not built yet): Route tables wider than 6 columns through `TableFormerMode.ACCURATE` so dense clinical matrices get higher structural fidelity without paying accurate-mode latency across all 109 pages.
- Cell-Contradiction & Split-Row Validator (Not built yet): Add a Stage 2 gate flagging any cell combining negative coverage wording (尚未給付) with a positive biomarker threshold (IC≧, TPS≧, CPS≧) or ending mid-phrase on a broken drug token before indexing.

> **Key Takeaway:** Valid Markdown pipes do not guarantee safe clinical tables. Hand-auditing 100 live biomarker cells against the source PDF caught shifted codes, dropped cells, split rows, and a contradictory coverage merge.

---

## 3. Keeping Neighboring Drugs From Mixing on the Same Page

Even on clean prose pages with zero tables, oncology manuals create a hazard rarely seen in financial filings: **multiple high-cost drugs share one page with distinct, indication-scoped limits**. Page 1 of `nhia-sec9-1151123.pdf` packs three Aromatase Inhibitors into 28 lines:

- 9.1.1. Exemestane: For early-stage, high-risk ER+ adjuvant therapy after at least 2 years of tamoxifen, usage must not exceed **3 years** (不得超過三年) and cannot combine with tamoxifen or another aromatase inhibitor.
- 9.1.2. Anastrozole (five lines below): Duration should not exceed **5 years** in principle (以不超過五年為原則), with a specific clinical note for patients at high risk of thrombosis or endometrial hyperplasia.
- 9.1.3. Letrozole (bottom of page 1): For extended adjuvant therapy after 5 years of tamoxifen, maximum daily dose is **2.5 mg** and usage must not exceed **4 years** (不得超過四年).

Fixed-character chunkers slice straight across those headings, blending Anastrozole's 5-year limit or Letrozole's 4-year extended limit into Exemestane's chunk. Early regex prototypes failed in two ways: matching only `9\.\d+` truncated 9.1.1 down to 9.1, and accepting a bare space after the number falsely matched line-wrapped lab thresholds like 9.5 ng/mL, 9.3 U/L, 9.5 公克/dL, or durations like 9.0 個月.

Our hardened splitter in `10-compile-kfp-pipeline.py` requires the literal trailing period (9.1.1., 9.67.) used on every NHIA clause heading and pairs it with a negative lookahead guarding clinical and time units:

```python
# Verbatim from manifests/lab-a3/10-compile-kfp-pipeline.py
CLAUSE_RE = re.compile(
    r"^\s*(9\.\d+(?:\.\d+)*)\."
    r"(?!\s*(?:g/dL|mg/dL|ng/mL|U/L|IU/L|mg|mL|ml|cm|mm|%|kg|mcg|"
    r"\u516c\u514b|\u500b\u6708|\u5e74|\u5929|\u9031|\u6b21))"
)
```

Grouping page blocks by `(orig_pg, cur_clause, cur_sec, was_ocr)` binds every numbered sub-item (1) and (2) strictly to its parent `clause_id` and repeats that parent header on continuation chunks. Our regression test CLAUSE-01 in `15-test-ingestion-lifecycle.py` confirms that 9.1.1. and 9.67. match while 9.5 g/dL, 9.5 ng/mL, 9.3 U/L, 9.5 公克/dL, and 9.0 個月 are all rejected. Figure 2 shows the three page-1 drug clauses cleanly isolated with their exact indication-scoped limits.

![Real 300-DPI crops of NHIA Chapter 9 page 1 isolating 9.1.1 Exemestane early adjuvant 3-year limit from neighboring 9.1.2 Anastrozole 5-year and 9.1.3 Letrozole extended 2.5 mg 4-year limits with trailing-dot regex](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/pdf-c4-nhia-exemestane.png?v=6)

_Figure 2: Real 300-DPI crops of `nhia-sec9-1151123.pdf` page 1 — trailing-dot clause splitting isolates indication-scoped limits for 9.1.1, 9.1.2, and 9.1.3 cleanly._

---

## 4. Reading a Two-Column Amendment

On December 11, 2026, NHIA published bulletin 健保審字第1150058724號 revising **Clause 9.67 Ponatinib (Iclusig)** effective **116/01/01 (January 1, 2027)** to cover newly diagnosed **Ph+ ALL** *(Philadelphia chromosome-positive acute lymphoblastic leukemia)* adults **in combination with chemotherapy** (併用化療). A companion price schedule reduced the 15 mg tablet (BC27269100) from NT$1,674 to NT$1,215.

The amendment PDF (`nhia-amend-967-v2-1160101.pdf`) uses a two-column comparison table (修訂對照表) with Revised Rules (修訂後給付規定) on the left and Repealed Original Rules (原給付規定) on the right. Indexing both columns injects repealed criteria directly beside the active rule.

Probing `nhia-amend-967-v2-1160101.pdf` inside Docling showed TableFormer returned `tables=0`, so the document took our **`header_bbox` dynamic divider route** instead of our bordered-table route. Stage 2 locates the 原給付規定 header's `bbox.l` on each page (`div_x = bbox.l - 4.0`, falling back to `0.48 * pg_w` only if absent) and fails closed if any old-column header leaks into kept text.

Real bounding boxes on `nhia-amend-967-v2-1160101.pdf` revealed a sharp layout catch. On a 595-pt page, 原給付規定 is *centered* inside the right column at `div_x = 380.6`, so repealed right-column lines start left of the divider at `x = 304–309` and run past `x = 536`. Raising an exception on every crossing block would reject valid NHIA amendments outright. Instead, Stage 2 **drops** both `bbox_l >= div_x` and blocks running past `div_x + 12.0` — logging `[SKIP-SPAN]` with coordinates for review while completing green — and enforces the same fail-closed 原給付規定 leak check when Docling extracts a bordered table on the `table` route. Multi-page amendments keep true PDF page numbers, while price bulletins extract ROC effective dates per drug row and reject undated NHIA filings with `ValueError`.

Figure 3 shows the real 250-DPI two-column amendment and companion price schedule processed by those controls.

![Real 250-DPI crops of NHIA 9.67 Ponatinib two-column comparison table and companion drug price schedule showing dynamic header column cut keeping left revised column and per-row 116/01/01 date lock on BC27269100](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/pdf-c7-nhia-967-spatial-cut.png?v=8)

_Figure 3: Real 250-DPI crops of the NHIA 9.67 amendment and price bulletin — dynamic 原給付規定 header cutting drops repealed rules while per-row parsing locks 116/01/01 on BC27269100._

---

## 5. Retiring Old Rules Safely

Extracting the right text from an amendment is only half the battle; stale rules and tables still poison answers unless every update shape retires its predecessor cleanly.

### Reading-Order Table Ownership (Live) & Multi-Shape Retirement (Harness)

Probing our earlier Milvus index on pages 51–53 — the PD-L1 matrix under Clause 9.69 — showed those pages held zero prose items, so per-page lookup tagged them `NHIA-T1..T3` or `GENERAL` instead of `9.69`. In `10-compile-kfp-pipeline.py`, Stage 2 now walks `iterate_items()` in **reading order**, matching strictly `TableItem` / `table` labels rather than any block exposing `export_to_markdown()` so Docling `PictureItem` graphics never index as fake tables. Each table binds to the immediately preceding clause and carries `cur_clause` across continuation pages:

```python
# Condensed from manifests/lab-a3/10-compile-kfp-pipeline.py (Stage 2)
for item, _ in d_obj.iterate_items():
    if str(getattr(item, "label", "")).lower().endswith("table"):  # TableItem only, never pictures
        emit_table(item, cur_clause)
    elif m := CLAUSE_RE.match((getattr(item, "text", "") or "").strip()):
        cur_clause = m.group(1)  # "9.69" carries across p.51-54
```

Re-ingesting the full 109-page `nhia-sec9-1151123.pdf` live on our OpenShift cluster — `SUCCEEDED` in 405.6 s — confirmed all **16 active PD-L1 table chunks across pages 51–54** now carry `clause_id = 9.69` with **0** picture-as-table hits.

None of our real PDFs contains an amendment with a table, so the amendment-table cases and three additional update patterns below run as synthetic tests in our local stand-in harness (`15-test-ingestion-lifecycle.py`):

- **Prose-only edits and replacement tables:** A prose-only 9.69 edit retires `kind="prose"` chunks while keeping 9.69's `kind="table"` PD-L1 rows active with `[TABLE-REVIEW-FLAG]`, even on old-baseline replay. Only 3+ column amendment tables auto-retire prior tables; headerless 2-column continuations keep Col 0 only, and standalone 2-column tables without comparison headers fail closed.
- **Full-chapter and price-list replacements:** Newer full chapters retire older clauses cleanly, while price sheets compare per-drug `effective_date_int` so a `116/01/01` price retires `115/11/23` for `BC27269100`. Clauses completely omitted from a newer full chapter still need an explicit deletion flag or tombstone notice.
- **Same-date corrections and upload order:** Revised same-date notices retire prior uploads via `<= effective_date_int`, while `ingested_at_ts` from S3 `LastModified` and an already-superseded `doc_hash` check stop older v1 redeliveries from overwriting v2 across both healthcare and financial notices. Because Milvus 2.5 schemas are immutable, existing collections must be recreated to add `ingested_at_ts`.

### Local Timezones, Simulated Cutover, and Live 9.67 Verification

Stage 3 compares each chunk's `effective_date_int` against `as_of_roc_int`, defaulting to **Asia/Taipei UTC+8** so runs between 00:00 and 07:59 Taiwan time never lag behind UTC:

```python
# Condensed from manifests/lab-a3/10-compile-kfp-pipeline.py (Stage 3)
taipei_tz = datetime.timezone(datetime.timedelta(hours=8))
now = datetime.datetime.now(taipei_tz)
eff_today_roc = as_of_roc_int if as_of_roc_int > 0 else (
    (now.year - 1911) * 10000 + now.month * 100 + now.day
)
if cid in newer_clause_dates and c_eff < newer_clause_dates[cid]:
    c["status"] = "superseded"  # Revival guard: block older baseline reactivation
elif stats["domain_profile"] == "nhia" and c_eff > eff_today_roc:
    c["status"] = "scheduled"   # Future rule staged; active rules untouched
```

We ran this lab on December 29–30, 2026 and **simulated the January 1 cutover with `as_of_roc_int = 1160101`**. Because Milvus has no in-place field update, Stage 3 embeds and inserts new rows and superseded copies before deleting old active IDs, detailed in [Part 04](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k). Production clusters should also enforce `effective_date_int <= today_roc_int` at query time so cutovers never depend on batch re-runs.

Live Milvus 2.5 checks confirmed all three Clause 9.67 phases (Figure 4). Dec 29 staging parked both 9.67 chunks and price rows as `scheduled` while leaving active 115/11/23 chunks untouched. Simulated Jan 1 cutover inserted 116/01/01 as `active` before archiving 115/11/23 as `superseded`. Finally, re-uploading the old 109-page baseline kept 116/01/01 active and forced old 9.67 chunks straight to `superseded`.

![Live monochrome terminal printout of Milvus 2.5 NHIA Clause 9.67 temporal lifecycle showing Dec 29 staging as SCHEDULED, simulated Jan 1 cutover flipping 116/01/01 ACTIVE and 115/11/23 SUPERSEDED, and live revival guard blocking old baseline reactivation](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/04-milvus-delta-and-docling-diff.png?v=4)

_Figure 4: Live Milvus 2.5 temporal lifecycle for Clause 9.67 — future staging (`scheduled`), simulated 116/01/01 insert-first cutover, and live revival blocking on old baseline re-upload._

> **Key Takeaway:** Reading-order table binding and multi-shape rule retirement keep active clinical rules clean across amendments, price lists, same-date corrections, and chapter replacements without losing audit history.

---

## 6. Why Clean Parsing Still Misses: Dual-Writing Metadata for Search and Filters

Even after Stage 2 binds pages 51–54 to `clause_id = 9.69`, one vector-database gotcha catches many teams off guard: **scalar metadata columns (`clause_id`, `status`, `effective_date_int`) are invisible to both BM25 keyword search and dense embeddings** unless the application passes an explicit `filter=`.

Our `add_chunks()` helper in `10-compile-kfp-pipeline.py` therefore dual-writes key context into two places at ingestion time:

- **Scalar columns (`filter=`):** Hard boundaries, enforced whenever the query passes `filter=`, lock `status == "active"`, `domain == "nhia"`, `clause_id == "9.69"` during retirement, or tenant ACL groups in Milvus's pre-filter.
- **Structured `text` header for BM25 and embeddings:** Descriptive anchors are prepended inside each chunk's indexed `text`, such as `[領域:NHIA | 對象:NHIA | 條次:9.69 | 年度/生效日:115/11/23 | 來源:nhia-sec9-1151123.pdf p.51 | 表格#1(TableFormer)]`. We queried Milvus for *"9.69 PD-L1 給付條件"*, meaning coverage criteria, with only `domain == "nhia" and status == "active"` and no `clause_id` filter. That query pulled page 51's zero-prose PD-L1 table, whose body never prints `"9.69"`, to **Rank #2** at BM25 score 13.60, with `9.69` prose at Ranks #4–#5. Neighboring clauses `9.101` on p.82 (Rank #1) and `9.91` on p.76 (Rank #3) surfaced on shared keywords, consistent with `text` prefixes aiding discovery while `filter=` enforces strict isolation.

That dual-write design shows why clean PDF parsing is only half the ingestion job. Teams must study real filings with domain experts before indexing so hard filters and search prefixes exist from day one — and evolve those tags as new questions expose missing context.

---

## 7. Scanned Clinical PDFs: Why Space Stripping Mattered Most

Hospital pharmacy archives still mix scanned bulletin attachments into born-digital PDFs. Running OCR across every page wastes CPU on digital text, while gating OCR at the document level (`scan_ratio >= 0.5`) skips scanned pages inside mostly digital files. Stage 1 (`download_and_triage`) inspects every page with `pypdf` and flags pages with fewer than 40 extracted characters. Stage 2 (`docling_parse_normalize`) then runs Tesseract 5 (chi_tra + eng) only on flagged pages, strips inter-CJK spaces with `strip_cjk_ocr_spaces()`, and fails closed if any scanned page yields zero text.

To test OCR resolution without confounding tool choice, we ran a **controlled 2×2 matrix** — 200 vs. 300 DPI across Direct Tesseract and Docling — measuring Character Error Rate (CER) on rasterized NHIA Chapter 9 page 1, containing 989 ground-truth characters and 118 digits mostly from ROC revision dates (`lab_a3_results.json`):

| OCR Route & Scan Resolution | Full-Text CER | Digit CER (118) | NHIA Phrases (Raw -> Stripped) |
| :--- | ---: | ---: | ---: |
| Direct Tesseract · 200 DPI | 13.75% | 9.32% | 5 -> 5 / 6 |
| **Docling Pipeline · 200 DPI** | **24.47%** | **8.47%** | **0 -> 5 / 6** |
| Direct Tesseract · 300 DPI | 16.28% | 12.71% | 4 -> 4 / 6 |
| Docling Pipeline · 300 DPI | 18.81% | 13.56% | 0 -> 4 / 6 |

Two clear findings — and one honest limit — came out of the controlled 2×2 matrix:

1. **CJK space stripping is mandatory for Docling searchability:** Direct Tesseract emitted compact phrases (5/6 at 200 DPI), whereas raw Docling OCR inserted spaces between Chinese characters — turning 雌激素受體 into `雌 激 素 受 體`. That spacing dropped exact matches across six NHIA phrases (雌激素受體, 停經後婦女, 局部晚期或轉移性乳癌, 本案藥品使用不得超過三年, 每日最大劑量, 使用不得超過四年) to **0 / 6**. Running `strip_cjk_ocr_spaces()` restored Docling to **5 / 6** (200 DPI) and **4 / 6** (300 DPI).
2. **Higher scan DPI did not help digits on this page:** Both tools scored worse on digits at 300 DPI, moving from 9.32% to 12.71% in direct Tesseract and 8.47% to 13.56% in Docling. That 4-to-6-digit swing out of 118 occurred even while Docling's full-text error *improved* from 24.47% to 18.81%. Docling 2.159.2 defaults to `scale = 3.0`, or 3 × 72 pt = 216 DPI, downsampling 300-DPI scans inside `TesseractOcrCliModel`. We did not isolate why digits regressed or sweep `scale`.

Keep one benchmark boundary in mind: rasterizing a clean digital PDF is a best-case scan with zero skew, noise, or red stamps. Real hospital faxes will score worse than the 8.47%–13.56% digit CER band here.

Figure 5 compares all four controlled runs alongside both takeaways.

![Controlled 2x2 Traditional Chinese OCR benchmark comparing 200 DPI vs 300 DPI across Direct Tesseract and Docling Pipeline on real NHIA Chapter 9 page 1 showing CJK space stripping lifting Docling from 0 to 5 of 6 clinical phrases and no clear DPI gain on single-page digits](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/05-nhia-ocr-dpi-hero.png?v=7)

_Figure 5: Controlled 2×2 OCR matrix on NHIA Chapter 9 page 1 (989 chars, 118 digits — mostly dates) showing the 0/6 to 5/6 CJK space-strip lift and mixed single-page DPI results._

> **Key Takeaway:** Stripping inter-CJK spaces rescues Docling OCR searchability from 0/6 to 5/6 phrases, while single-page digit error stays high enough (8.5%–13.6%) that scanned numbers still require PDF page links or vision fallback.

---

## 8. Five Parsing Checks & Production Guardrails

Before promoting a healthcare or regulatory document parser into production, run five adversarial checks:

1. 100-cell audit against the source PDF: Check whether fast TableFormer shifted codes, dropped cells, split rows, or bled a biomarker threshold into a "not reimbursed" cell.
2. Line-start lab values: Verify `9.5 ng/mL`, `9.3 U/L`, and `9.0 個月` do not trigger false clause splits while `9.1.1.` and `9.67.` isolate cleanly.
3. Reading-order tables & all update shapes: Confirm continuation tables inherit their owning clause and full-chapter, price-list, and same-date updates retire prior rows.
4. Future-dated staging & baseline replay: Verify active rules stay untouched before local-timezone cutover and old baselines cannot revive repealed rules.
5. 2×2 OCR + phrase-match check: Confirm the pipeline strips spaces between Chinese characters while routing scanned dosing or price queries to human review or a vision model.

This healthcare pipeline shares the [RHOAI 3.5 support posture](https://docs.redhat.com/en/documentation/red_hat_openshift_ai/3.5/html/release_notes/index) established in [Part 04](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k), pairing AI Pipelines GA with Community Docling 2.159.2, Tesseract 5, and standalone Milvus 2.5.27. For hospital clusters, add four production guardrails:

> **Production Guardrails Beyond This Benchmark**
>
> - Query-Time Effective-Date Filtering & Deterministic Keys: Enforce `effective_date_int <= today_roc_int` in search filters using deterministic primary keys — hashing `doc_hash`, clause, and chunk index for idempotent upserts — so midnight cutovers never depend on batch re-runs.
> - Selective Accurate TableFormer & Contradiction Gates: Route wide clinical matrices over 6 columns through `TableFormerMode.ACCURATE` with cell-contradiction and split-row checks.
> - Human-in-the-Loop or Vision Fallback for Scanned Numbers: Link `chunk_kind == "ocr_text"` results to source PDF pages and route scanned dosing or price queries to pharmacist review or a vision model.
> - Multi-Chapter Clause Generalization & Deletion Manifests: Generalize `CLAUSE_RE` across all NHIA chapters (`^\d+\.\d+(?:\.\d+)*\.`) and pair full-chapter uploads with deletion manifests.

With healthcare table limits, reading-order binding, rule retirement, and OCR limits verified, **[Part 06](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4)** shifts to Financial Services (Cathay Financial Holding 2882) — covering 7-stage Milvus retrieval, a 60-question 3B vs. 120B matrix, and 8 GB GPU prefix-caching benchmarks.

Have you ever hand-audited your RAG parser's output on a dense 10-column regulatory or clinical table — and what silent cell merge or column shift surprised you most? Share your war stories in the comments.

**Series Navigation:** **[<- Previous: Post #04 — Six Silent Bugs That Corrupt Your RAG Index](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k)** · *Part 05 (You are here)* · **[Next: Post #06 — When Search Misses, Small Models Invent: 3B vs. 120B RAG on OpenShift AI ->](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4)**

### Full Retina Edition & Declarative Manifests
- **Full Retina Edition (GitHub Pages):** [Valid Markdown, Wrong Medicine: Auditing Healthcare PDFs for RAG](https://michlin0825.github.io/showroom-to-bare-metal/track-a/05-taiwan-pdf-docling-nhia-delta/)
- **Reproducible Code & Manifests:** All declarative manifests, KFP v2 Docling/Tesseract pipelines, and our automated lifecycle harness live in **[`manifests/lab-a3/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a3)**.
