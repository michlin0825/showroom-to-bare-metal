---
title: "Valid Markdown, Wrong Medicine: Auditing Healthcare PDFs for RAG"
published: true
description: "Auditing Taiwan NHIA oncology PDFs on OpenShift AI 3.5.6: 87/100 fast TableFormer cells (13 defective, including a contradictory coverage cell), trailing-dot clause splitting, 27/27 rule-retirement lifecycle tests, and a controlled 2x2 OCR matrix."
tags: openshift, ai, rag, python
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/05-cover.png?v=5
---

One cell in our index said a cancer drug was not reimbursed. The same cell said it was reimbursed at IC >= 5%. The Markdown was valid, no error was raised, and it went straight into the search index.

Auditing Taiwan's National Health Insurance Administration (NHIA) Chapter 9 oncology bulletins on Red Hat OpenShift AI (RHOAI) 3.5.6 exposed where clean pipelines quietly break on clinical documents. A 100-cell hand audit of fast TableFormer found **13 corrupted cells** (87/100 clean), and three common update patterns left old rules active until we closed them across **27/27 automated lifecycle tests**. A controlled 2×2 OCR test also showed Docling's internal 216-DPI resampling mattered more than raw scan DPI.

*(Part 05 of our ["Showroom to Bare Metal"](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) series and Part 2 of our 3-part Sovereign RAG deep dive — written to stand completely on its own.)*

---

## 1. Why Clinical Bulletins Break Textbook Chunkers

When an oncologist or hospital pharmacist checks whether a high-cost targeted therapy qualifies for coverage under Taiwan's NHIA *(健保署)* rules, retrieving the wrong indication limit or an outdated amendment creates direct financial clawback and patient-safety risk.

Textbook fixed-character RAG pipelines assume documents are flat, static prose. Real healthcare reimbursement manuals violate all three assumptions at once:

- Wide multi-page biomarker matrices: Immune-checkpoint tables span 10 columns across consecutive pages with vertical row spans and wrapped cells.
- Shared-page drug rules: Three distinct cancer drugs with indication-specific duration limits share one PDF page alongside inline clinical lab measurements.
- Rolling regulatory updates: Agencies publish future-dated two-column amendments, companion drug price lists, and full-chapter replacements that must stage cleanly and retire older rules without breaking live queries.

> **Testbed & Context at a Glance**
>
> - Platform & Worker Stack: Built on the RHOAI 3.5.6 Kubeflow Pipelines v2 (KFP v2) plane from [Part 04](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k) using our UBI 9.7 worker (`rag-worker:ubi9`), Docling 2.159.2, Tesseract 5, Granite 278M, and Milvus 2.5.27. This 8 vCPU / 52 GB Single Node OpenShift (SNO) 4.20 lab runs below Red Hat's 32 vCPU / 128 GiB SNO minimum.
> - Healthcare Corpus Used as Workload: Untouched public Taiwan NHIA Chapter 9 oncology rules (`nhia-sec9-1151123.pdf`, 109 pages, Republic of China [ROC] date 115/11/23 / 2026-11-23) plus December 2026 Clause 9.67 Ponatinib amendment and price bulletins (`nhia-amend-967-v2-1160101.pdf`, `nhia-price-967-v2-1160101.pdf`, effective 116/01/01 / 2027-01-01). We also rasterized Chapter 9 page 1 at 200 and 300 DPI for controlled OCR testing.

Before diving into each failure mode, the table below separates what we built and verified on the live cluster from what remains recommended for production (`lab_a3_results.json`):

| Data-Engineering Seam | What Broke First | Built & Verified vs. Not Built Yet |
| :--- | :--- | :--- |
| **10-col biomarker tables** | Fast TableFormer shifted P013, merged a contradiction on P044, left P051 blank, and split P072 | Built: header-preserving split (87/100 clean live). Not built yet: selective Accurate mode & contradiction check |
| **Nested clause chunking** | Fixed chunks mixed 9.1.1, 9.1.2, and 9.1.3; loose regex matched lab values like 9.5 ng/mL | Built: trailing-dot regex (9.1.1., 9.67.) with clinical/time unit guards (CLAUSE-01 verified) |
| **2-col amendment & updates** | Fixed 48% cut risked drift; full-chapter, price-list, and clause-table updates left old rows active | Built: dynamic 原給付規定 cut + table-route leak check; all 3 retirement paths closed (27/27 tests) |
| **Temporal staging & clock** | Early upload retired live rules; UTC clock lagged Taipei by 8h; old baseline revived repealed 9.67 | Built: Taipei UTC+8 clock, simulated 1160101 cutover, Revival Guard. Not built yet: query-time date filter |
| **Scanned clinical OCR** | Raw Docling OCR matched 0/6 clinical phrases; Docling resampled internally at 216 DPI (`scale=3.0`) | Built: per-page <40-char triage + blank-OCR fail-closed + CJK space strip (0/6 to 5/6 phrases) |

Separating verified controls from unbuilt production safeguards upfront keeps the engineering record clear. Two of these seams — fast table parsing and scanned digit OCR — still carry real physical ceilings that require explicit upstream guardrails.

---

## 2. Auditing 100 Clinical Cells: Where Fast TableFormer Silently Breaks

Most RAG walkthroughs stop checking quality the moment a parser emits valid Markdown pipes. To verify whether Docling's table extraction held up on real clinical eligibility rules, we inspected **10 rows across 10 columns (100 cells total)** directly inside live Milvus chunks from the NHIA Chapter 9 PD-L1 immune-checkpoint biomarker matrix (`nhia-sec9-1151123.pdf`, pages 51–53, `lab_a3_results.json`). Because `10-compile-kfp-pipeline.py` switches to `TableFormerMode.FAST` on documents over 20 pages to protect CPU throughput, this 109-page bulletin ran in fast mode.

Our current `add_chunks()` implementation keeps every single wide row intact and repeats Markdown headers across split chunks, so zero trailing columns were truncated. Even with all 10 columns preserved on every row, our live Milvus audit measured **87 / 100 clean cells (87.0%)** across 6 clean rows (P001, P015, P012, P021, P043, P052) and **13 corrupted cells across 4 rows**:

| Approval Code (Page) | Defective Cells | Exact Failure in Live Milvus Chunks |
| :--- | ---: | :--- |
| P013 combo row (p.51) | 2 / 10 | Approval code cell emitted blank; P013 shifted into Col 3 (P013 不需檢附報告 併用化療) |
| **P044 (p.52)** | **1 / 10** | **Col 5 (atezolizumab) merged "Not reimbursed" (本藥品尚未給付於此適應症) and IC >= 5% in one cell** |
| P051 (p.52) | 2 / 10 | Cols 3–4 emitted blank from a vertical PDF rowspan continuation |
| P072 (p.53) | 8 / 10 | Wrapped multi-line row split across two Markdown rows, slicing 8 drug cells mid-phrase |

Look at row P044 on page 52. Here is the exact chunk row stored in Milvus with zero exceptions raised during ingestion:

```text
| 泌尿道上皮癌第一線用藥(併用化療) | P044 | 本藥品尚未給付於此適應症 | TC≥1%
| 本藥品尚未給付於此適應症 IC≧5% | 本藥品尚未給付於此適應症 | ...
```

That single cell tells a downstream LLM that atezolizumab is simultaneously *not reimbursed for this indication* and *reimbursed at IC >= 5%* *(immune-cell PD-L1 score >= 5%)*. Meanwhile, P013 shifted the approval code into the wrong drug column, P051 dropped inherited cells across a vertical rowspan, and P072 chopped eight drug entries in half across two rows — all while passing standard Markdown syntax checks.

Header-preserving chunk splits are built and verified in `10-compile-kfp-pipeline.py`, but two deeper parser safeguards are **recommended and not built yet** in this lab:

- Selective Accurate Mode (Not built yet): Route tables wider than 6 columns through `TableFormerMode.ACCURATE` so dense clinical matrices get higher structural fidelity without paying accurate-mode latency across all 109 pages.
- Cell-Contradiction & Split-Row Validator (Not built yet): Add a Stage 2 gate that flags any cell combining negative coverage wording (尚未給付) with a positive biomarker threshold (IC≧, TPS≧, CPS≧) or ending mid-phrase on a broken drug token before indexing.

> **Key Takeaway:** Valid Markdown pipes do not guarantee safe clinical tables. Hand-auditing 100 live biomarker cells caught shifted codes, split rows, and a contradictory coverage cell that passed ingestion silently.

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

Grouping page blocks by `(orig_pg, cur_clause, cur_sec, was_ocr)` binds every numbered sub-item (1) and (2) strictly to its parent `clause_id` and repeats that parent header on continuation chunks. Our regression test CLAUSE-01 in `15-test-ingestion-lifecycle.py` confirms that 9.1.1. and 9.67. match while 9.5 g/dL, 9.5 ng/mL, 9.3 U/L, 9.5 公克/dL, and 9.0 個月 are all rejected. Figure 1 shows the three page-1 drug clauses cleanly isolated with their exact indication-scoped limits.

![Real 300-DPI crops of NHIA Chapter 9 page 1 isolating 9.1.1 Exemestane early adjuvant 3-year limit from neighboring 9.1.2 Anastrozole 5-year and 9.1.3 Letrozole extended 2.5 mg 4-year limits with trailing-dot regex](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/pdf-c4-nhia-exemestane.png?v=5)

_Figure 1: Real 300-DPI crops of `nhia-sec9-1151123.pdf` page 1 — trailing-dot clause splitting isolates indication-scoped limits for 9.1.1, 9.1.2, and 9.1.3 cleanly._

Isolating drugs inside one static baseline solves single-document chunking, but NHIA updates oncology rules every month — introducing a much harder multi-document lifecycle problem.

---

## 4. Handling Two-Column Amendments and Retiring Outdated Rules

On December 11, 2026, NHIA published bulletin 健保審字第1150058724號 revising **Clause 9.67 Ponatinib (Iclusig)** effective **116/01/01 (January 1, 2027)** to cover newly diagnosed **Ph+ ALL** *(Philadelphia chromosome-positive acute lymphoblastic leukemia)* adults **in combination with chemotherapy** (併用化療). A companion price schedule reduced the 15 mg tablet (BC27269100) from NT$1,674 to NT$1,215.

The amendment PDF (`nhia-amend-967-v2-1160101.pdf`) uses a two-column side-by-side comparison table (修訂對照表) with Revised Rules (修訂後給付規定) on the left and Repealed Original Rules (原給付規定) on the right. Indexing both columns injects repealed criteria directly beside the active rule.

When we probed `nhia-amend-967-v2-1160101.pdf` inside Docling (`p05_live_verification` in `lab_a3_results.json`), TableFormer returned `tables=0`, so the document took our **`header_bbox` dynamic divider route**. Stage 2 locates the 原給付規定 header cell's `bbox.l` on each page (`div_x = bbox.l - 4.0`, falling back to `0.48 * pg_w` only if absent). It then discards every block starting at `>= div_x` or spanning past `div_x + 12.0` and fails closed if any old-column header leaks through.

We also added the same fail-closed `OLD_HDR` leak assertion to the `table` route (AMEND-TBL-LEAK in `15-test-ingestion-lifecycle.py`) so table-parsed amendments enforce the exact same boundary. Multi-page amendments keep each block's true PDF page number (p.1 and p.2), while price bulletins extract ROC effective dates per drug row and reject undated NHIA documents with `ValueError`.

Figure 2 shows the real 250-DPI two-column amendment and companion price table processed by those controls.

![Real 250-DPI crops of NHIA 9.67 Ponatinib two-column comparison table and companion drug price schedule showing dynamic header column cut keeping left revised column and per-row 116/01/01 date lock on BC27269100](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/pdf-c7-nhia-967-spatial-cut.png?v=7)

_Figure 2: Real 250-DPI crops of the NHIA 9.67 amendment and price bulletin — dynamic 原給付規定 header cutting drops repealed rules while per-row parsing locks 116/01/01 on BC27269100._

### Retiring Old Rules Across Full Chapters, Price Lists, and Tables

Our first version of Stage 3 only populated `supersede_clauses` on two-column amendment PDFs. A closer audit of real regulatory operations exposed three common update paths where old rules stayed active alongside newer ones:

1. Full-chapter replacement: Uploading a brand-new full Chapter 9 baseline (116/02/01) left every prior 115/11/23 clause active in parallel.
2. New drug price list: Uploading an updated price bulletin (116/03/01) left the old 116/01/01 price for BC27269100 active beside it.
3. Amended clause with an attached table: Baseline NHIA tables were tagged NHIA-T* instead of their owning clause ID, so amending a clause retired its prose while leaving its stale table active.

In `10-compile-kfp-pipeline.py`, we closed all three gaps. Full-chapter baselines now record every parsed `clause_id` in `supersede_clauses`, price sheets record each NHI drug code (BC27269100) and evaluate per-drug `effective_date_int`, and NHIA tables inherit the active `cur_clause` on their page (`page_clause.get(orig_pg, "GENERAL")`) so updating a clause retires both its prose and its tables. All three paths now pass in `15-test-ingestion-lifecycle.py` (SUPERSEDE-FULL, SUPERSEDE-PRICE, and SUPERSEDE-TABLE, bringing the suite to **27/27 passing tests**).

### Staging Future Rules, Local Timezones, and Milvus Write Order

Stage 3 compares each chunk's `effective_date_int` (INT64, e.g., 1160101) against `as_of_roc_int`, defaulting to **Asia/Taipei time (UTC+8)** via `datetime.timezone(datetime.timedelta(hours=8))` so runs between 00:00 and 07:59 Taiwan time on cutover morning never lag behind UTC:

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

Two operational details deserve plain honesty:

- Simulated cutover & activation trigger: We ran this lab on December 29–30, 2026 and **simulated the January 1 cutover by passing `as_of_roc_int = 1160101`** explicitly rather than waiting for January 1 midnight. Because `scheduled` rows only flip to `active` when the document is re-run (or promoted by a scheduled cutover sweep), production deployments should enforce `effective_date_int <= today_roc_int` directly at query time so midnight activation never depends on a batch job.
- Insert-before-delete (not ACID): As detailed in [Part 04](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k), Stage 3 embeds and inserts new rows (and superseded archive copies) before deleting older active IDs. A crash during embedding leaves active rules untouched; a crash midway between Milvus flushes during retirement still requires retry or manual reconciliation because Milvus lacks multi-statement ACID transactions.

We verified all three lifecycle phases for Clause 9.67 live in Milvus 2.5 on our cluster (`lab_a3_results.json`):
- Phase 1 — Dec 29 Staging (`as_of_roc_int = 1151229`): Uploading the Jan 1 amendment and price bulletin staged both 9.67 chunks (p.1, p.2) and both price rows as `scheduled`, leaving active 115/11/23 chunks (p.44, p.45) untouched.
- Phase 2 — Simulated Jan 1 Cutover (`as_of_roc_int = 1160101`): Passing 1160101 embedded and inserted the new 9.67 chunks (p.1, p.2) as `active` first, then archived the two 115/11/23 chunks (p.44, p.45) as `superseded` for medical-legal auditability.
- Phase 3 — Live Revival Guard: Re-uploading the old 109-page 115/11/23 baseline PDF kept 116/01/01 active and forced the re-uploaded 115/11/23 9.67 chunks straight to `superseded`.

Figure 3 shows all three live Milvus 2.5 state transitions captured from the cluster.

![Live monochrome terminal printout of Milvus 2.5 NHIA Clause 9.67 temporal lifecycle showing Dec 29 staging as SCHEDULED, simulated Jan 1 cutover flipping 116/01/01 ACTIVE and 115/11/23 SUPERSEDED, and live revival guard blocking old baseline reactivation](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/04-milvus-delta-and-docling-diff.png?v=4)

_Figure 3: Live Milvus 2.5 temporal lifecycle for Clause 9.67 — future staging (`scheduled`), simulated 116/01/01 insert-first cutover, and live revival blocking on old baseline re-upload._

> **Key Takeaway:** Dynamic header cutting and full-corpus clause retirement keep active rules clean across amendments, price lists, and chapter replacements without losing audit history.

---

## 5. Scanned Clinical PDFs: Why Higher DPI Did Not Beat Tool Resampling

Hospital pharmacy archives still mix scanned bulletin attachments into born-digital PDFs. Running OCR across every page wastes CPU on digital text, while gating OCR at the document level (`scan_ratio >= 0.5`) skips scanned pages inside mostly digital files. Stage 1 (`download_and_triage`) therefore inspects every page with `pypdf`, flags pages with fewer than 40 extracted characters, runs Tesseract 5 (chi_tra + eng) only on flagged pages, strips inter-CJK spaces with `strip_cjk_ocr_spaces()`, and fails closed if any scanned page produces zero text.

An early benchmark accidentally compared 200-DPI Docling pipeline chunks against 300-DPI direct Tesseract output — confounding scan DPI with tool choice. To isolate both variables cleanly, we ran a **controlled 2×2 matrix** (200 DPI vs. 300 DPI × Direct Tesseract vs. Docling Pipeline) on the exact same rasterized NHIA Chapter 9 page 1 (989 non-whitespace ground-truth characters; 118 digits, mostly ROC revision dates alongside clinical dosage and year limits) inside `rag-runner` (`p05_live_verification` in `lab_a3_results.json`):

| OCR Route & Scan Resolution | Full-Text CER | Digit CER (118) | NHIA Phrases (Raw -> Stripped) |
| :--- | ---: | ---: | ---: |
| Direct Tesseract · 200 DPI | 13.75% | 9.32% | 5 -> 5 / 6 |
| **Docling Pipeline · 200 DPI** | **24.47%** | **8.47%** | **0 -> 5 / 6** |
| Direct Tesseract · 300 DPI | 16.28% | 12.71% | 4 -> 4 / 6 |
| Docling Pipeline · 300 DPI | 18.81% | 13.56% | 0 -> 4 / 6 |

Two counterintuitive physics results jumped straight out of the controlled 2×2 matrix:

1. Higher scan DPI did not win on digits — tool resampling dominated: On clean zh-TW rasters, **200 DPI beat 300 DPI on digits in both tools** (8.47% vs. 13.56% in Docling; 9.32% vs. 12.71% in direct Tesseract). Inspecting our installed Docling 2.159.2 source (`docling.models.stages.ocr.tesseract_ocr_cli_model`) explains why: Docling's default `scale = 3.0` internally renders OCR crop boxes at 72 × 3.0 = 216 DPI, so feeding a 300-DPI image-only PDF forces double-resampling through 216 DPI before Tesseract ever sees the glyphs.
2. CJK space stripping is mandatory for Docling searchability: Direct Tesseract emitted compact phrases (5/6 at 200 DPI), whereas raw Docling OCR inserted inter-CJK word-box spaces that dropped exact matches across six real NHIA phrases (雌激素受體, 停經後婦女, 局部晚期或轉移性乳癌, 本案藥品使用不得超過三年, 每日最大劑量, 使用不得超過四年) to **0 / 6**. Running `strip_cjk_ocr_spaces()` lifted Docling immediately from **0 / 6 to 5 / 6** (200 DPI) and **0 / 6 to 4 / 6** (300 DPI).

Keep one benchmark boundary in mind: rasterizing a clean digital PDF represents a best-case scan with zero skew, photocopier noise, or red stamps. Real hospital faxes will score worse than the 8.47%–13.56% digit CER band measured here.

Figure 4 compares all four controlled runs alongside the two structural findings.

![Controlled 2x2 Traditional Chinese OCR benchmark comparing 200 DPI vs 300 DPI across Direct Tesseract and Docling Pipeline on real NHIA Chapter 9 page 1 showing 200 DPI beating 300 DPI on digits and CJK space stripping lifting Docling from 0 to 5 of 6 clinical phrases](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/05-nhia-ocr-dpi-hero.png?v=4)

_Figure 4: Controlled 2×2 OCR matrix on NHIA Chapter 9 page 1 (989 chars, 118 digits — mostly dates) showing Docling's 216-DPI internal resampling and the 0/6 to 5/6 CJK space-strip lift._

> **Key Takeaway:** Separating scan DPI from parser resampling exposed where OCR accuracy actually drops. Stripping inter-CJK spaces rescues Docling searchability, while scanned numbers still require PDF page links or vision fallback.

---

## 6. Five Parsing Checks Before Going Live on Regulated PDFs

Before promoting a healthcare or regulatory document parser into production, five adversarial checks surface the silent defects that corrupt downstream RAG answers:

1. 100-cell audit on the widest multi-page table: Did fast TableFormer shift approval codes, drop vertical rowspans, or merge contradictory coverage phrases into one valid Markdown cell?
2. Line-start lab values (9.5 ng/mL, 9.3 U/L, 9.0 個月): Does the clause splitter ignore clinical and time units while isolating nested headings like 9.1.1. and 9.67.?
3. All three update shapes (full chapter, price list, clause with table): Does uploading a newer document retire older prose, prices, and attached tables instead of leaving duplicate active rows?
4. Future-dated staging & old-baseline re-upload: Do active rules stay untouched before cutover (on local timezone, not UTC), and does re-uploading an older baseline fail to revive repealed rules?
5. Controlled 2×2 OCR + phrase-match check: Does the pipeline strip inter-CJK spaces for searchability while routing scanned dosing or price queries to human review or a vision model?

---

## 7. Production Support Posture & Guardrails

Every component exercised in this healthcare parsing pass maps directly to the [Red Hat OpenShift AI 3.5 release notes](https://docs.redhat.com/en/documentation/red_hat_openshift_ai_self-managed/3.5/html/release_notes/index) support posture established in [Part 04](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k):

| OpenShift AI / Parsing Component | RHOAI 3.5 Support Tier | Role in This Build |
| :--- | :--- | :--- |
| **AI Pipelines (KFP v2)** | GA | Runs per-page triage, Docling/Tesseract parsing, and `as_of_roc_int` staging DAGs |
| **Docling 2.159.2 & Tesseract 5** | Community / Open-Source (MIT / Apache 2.0) | Runs offline inside our multi-stage Red Hat UBI 9.7 worker (`rag-worker:ubi9`) |
| **Milvus 2.5.27 (Standalone)** | Community / Self-Managed | Stores UTF-8 chunks with `effective_date_int` (INT64) and `status` temporal metadata |

Moving these healthcare parsing patterns from a single-node proving ground into a live hospital cluster adds four non-negotiable production guardrails:

> **Production Guardrails Beyond This Benchmark**
>
> - Query-Time Effective-Date Filtering & Deterministic Keys: Production retrieval enforces `effective_date_int <= today_roc_int` (Asia/Taipei) directly in search filters alongside deterministic primary keys so midnight cutovers never depend on a batch re-run.
> - Selective Accurate TableFormer & Contradiction Gates (Not built yet): Wide clinical matrices (> 6 columns) run under `TableFormerMode.ACCURATE` paired with cell-contradiction and split-row checks before indexing.
> - Human-in-the-Loop or Vision Fallback for Scanned Numbers: Chunks tagged `chunk_kind == "ocr_text"` surface direct PDF page links in the UI and route numeric dosing or pricing questions through pharmacist review or a sovereign vision-language model.
> - Multi-Chapter Clause Generalization: Expanding beyond Chapter 9 generalizes `CLAUSE_RE` across all NHIA chapters (`^\d+\.\d+(?:\.\d+)*\.`) backed by an automated regression suite covering every chapter's formatting quirks.

With healthcare table ceilings, clause boundaries, full-corpus retirement, and controlled OCR physics verified, **[Part 06](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4)** shifts cleanly to **Financial Services (Cathay Financial Holding 2882)**. There we run a 7-stage Milvus retrieval comparison, a pre-committed 60-question stratified 3B vs. 120B matrix, and live 8 GB GPU prefix-caching physics.

Have you ever hand-audited your RAG parser's output on a dense 10-column regulatory or clinical table — and what silent cell merge or column shift surprised you most? Share your war stories in the comments.

**Series Navigation:** **[<- Previous: Post #04 — Six Silent Bugs That Corrupt Your RAG Index](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k)** · *Part 05 (You are here)* · **[Next: Post #06 — Why Good Retrieval Isn't Enough: 3B vs. 120B RAG on OpenShift AI ->](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4)**

### Full Retina Edition & Declarative Manifests
- **Full Retina Edition (GitHub Pages):** [Valid Markdown, Wrong Medicine: Auditing Healthcare PDFs for RAG](https://michlin0825.github.io/showroom-to-bare-metal/track-a/05-taiwan-pdf-docling-nhia-delta/)
- **Reproducible Code & Manifests:** All declarative manifests, KFP v2 Docling/Tesseract pipelines, and 27 lifecycle tests live in **[`manifests/lab-a3/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a3)**.
