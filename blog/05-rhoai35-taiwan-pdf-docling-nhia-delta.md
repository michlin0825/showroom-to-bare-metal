---
title: "Taming Healthcare PDFs for Sovereign RAG: OCR, Tables, & Rule Staging"
published: true
description: "Hardening Taiwan NHIA oncology PDF parsing on OpenShift AI 3.5.6: 200 vs. 300 DPI OCR physics (16.28% full / 12.71% digit CER), 100-cell TableFormer audit (84/100 clean), dynamic column cuts, and live temporal staging with revival blocking."
tags: openshift, ai, rag, python
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/05-cover.png?v=4
---

Most RAG tutorials look effortless because the author hand-extracts two clean paragraphs before indexing. Real clinical reimbursement bulletins are far less forgiving, packing multiple oncology drugs onto one page, shipping dense 10-column biomarker matrices, and publishing future-dated amendment tables that quietly poison search indexes with repealed rules.

Using Taiwan's National Health Insurance Administration (NHIA) Chapter 9 cancer-drug reimbursement bulletins on Red Hat OpenShift AI (RHOAI) 3.5.6, we audited every parsing and versioning seam end to end. Raising scan resolution from 200 to 300 DPI cut full-text OCR error by 47.7% (**31.14% to 16.28%**), yet digits still missed **12.71%**. A 100-cell audit of Docling's fast table parser caught **16 corrupted clinical cells** (including a merged *"Not reimbursed + IC >= 5%"* contradiction), while dynamic header cutting, future-date staging, and a live revival guard closed every layout-split, page-attribution, and temporal-cutover defect we tested.

*(Part 05 of our ["Showroom to Bare Metal"](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) series and Part 2 of our 3-part Sovereign RAG deep dive — written to stand completely on its own.)*

---

## 1. Why Clinical Bulletins Break Textbook Chunkers

When an oncologist or hospital pharmacist checks whether a high-cost targeted therapy is covered under Taiwan's NHIA *(健保署)* reimbursement rules, retrieving the wrong clause or an outdated amendment creates immediate financial clawback and patient-safety risk.

Textbook fixed-character RAG pipelines assume documents are flat, static prose. Real healthcare reimbursement corpora violate all three assumptions simultaneously:

- Shared-page drug rules: Three distinct cancer drugs with conflicting duration limits sit on the same PDF page, interleaved with inline clinical lab values like 9.5 g/dL.
- Wide multi-page clinical matrices: Immune-checkpoint biomarker tables span 10 columns across consecutive pages with vertical row spans and wrapped cells.
- Temporal amendment lifecycles: Regulators publish future-dated two-column comparison tables weeks before cutover, requiring pipelines to stage upcoming rules without retiring the regulation still in force today.

> **Testbed & Context at a Glance**
>
> - Platform & Worker Stack: Built on the RHOAI 3.5.6 Kubeflow Pipelines v2 (KFP v2) plane from [Part 04](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k) with our UBI 9.7 worker (`rag-worker:ubi9`), Docling 2.159.2, Tesseract 5, Granite 278M, and Milvus 2.5.27. This 8 vCPU / 52 GB Single Node OpenShift (SNO) 4.20 lab runs below Red Hat's 32 vCPU / 128 GiB SNO minimum.
> - Healthcare Corpus Used as Workload: Untouched public Taiwan NHIA Chapter 9 cancer-drug rules (`nhia-sec9-1151123.pdf`, 109 pages, Republic of China [ROC] date 115/11/23 / 2026-11-23) plus December 2026 Clause 9.67 Ponatinib amendment and price bulletins (`nhia-amend-967-v2-1160101.pdf`, `nhia-price-967-v2-1160101.pdf`, effective 116/01/01 / 2027-01-01). We also rasterized Chapter 9 page 1 at 200 and 300 DPI for exact OCR testing.

Before walking through each mechanism, here is the live parsing and versioning scorecard committed in `lab_a3_results.json`:

| Data-Engineering Seam | What Broke First | Verified Fix & Measured Result |
| :--- | :--- | :--- |
| **Scanned clinical OCR** | Whole-PDF gate skipped sparse scans; Tesseract injected inter-CJK spaces; 200 DPI had 31.14% Character Error Rate (CER) | Per-page <40-char triage + blank-OCR fail-closed + CJK space strip; 300 DPI cut CER to 16.28% full / 12.71% digit |
| **10-col biomarker tables** | Fast TableFormer shifted approval code P013, merged contradictions on P044, and split wrapped rows on P072 | 100-cell hand audit measured 84/100 clean cells (6/10 clean rows); motivates Accurate mode + column assertions |
| **Nested clause chunking** | Fixed chunks mixed 9.1.1 (3 yrs), 9.1.2 (5 yrs), and 9.1.3 (4 yrs); loose regex matched 9.5 g/dL | Line-start sub-clause regex (9.1.1, 9.67) with clinical-unit lookahead isolates every drug cleanly |
| **2-col amendment tables** | Fixed 48% cut risked drift; spanning text leaked; amendment chunks hardcoded page 1 | Dynamic 原給付規定 header x-cut rejects right & spanning blocks; preserves real p.1 / p.2 page numbers |
| **Temporal cutover & revival** | Dec upload retired active Dec rules 3 weeks early; re-uploading old baseline revived repealed 9.67 | `as_of_roc_int` stages future rules scheduled, flips active/superseded on cutover, and blocks old-rule revival live |

What stands out is that two of these five seams — OCR digit accuracy and fast table extraction — still have hard physical ceilings even after engineering fixes. Measuring those ceilings honestly separates a trustworthy architecture from a demo.

---

## 2. Scanned Clinical PDFs: 200 vs. 300 DPI OCR Physics

Hospital pharmacy archives routinely contain scanned bulletin attachments alongside born-digital PDFs. Running OCR blindly across every page wastes CPU on digital text, while gating OCR at the whole-document level (`scan_ratio >= 0.5`) silently skips scanned pages embedded inside mostly digital files.

In `10-compile-kfp-pipeline.py`, Stage 1 (`download_and_triage`) inspects every page with `pypdf` and flags any page with fewer than 40 extracted characters, catching scans that still carry a short digital header or page number. Stage 2 (`docling_parse_normalize`) then extracts only those flagged pages, runs Tesseract 5 (chi_tra + eng), and maps them back onto their original 1-based page numbers. It strips Docling's inter-CJK word-box spaces via `strip_cjk_ocr_spaces()` and raises a `RuntimeError` if any scanned page yields zero characters.

To measure exact Traditional Chinese OCR accuracy without guesswork, we rasterized real NHIA Chapter 9 page 1 (989 non-whitespace ground-truth characters, 118 ground-truth digits) into an image-only PDF (0-byte text layer) at both **200 DPI** and **300 DPI**. Stripping synthetic chunk headers before scoring yielded both full-text CER and digit-only CER (`lab_a3_results.json`):

| Scan Resolution | Full-Text CER (989 Chars) | Digit-Only CER (118 Digits) | Engineering Interpretation |
| :--- | ---: | ---: | :--- |
| 200 DPI raster scan | 31.14% | 17.80% | Too noisy for numeric dates or doses; dense stroke merges |
| **300 DPI raster scan** | **16.28% (47.7% lower)** | **12.71% (28.6% lower)** | **Searchable after CJK space strip; unsafe for unaudited dosing** |

Keep one benchmark boundary in mind: rasterizing a clean digital PDF represents a best-case scan with zero skew, coffee stains, or red stamps. Real faxed or photocopied hospital circulars will score worse than 16.28% full / 12.71% digit CER.

Figure 1 contrasts the steep 47.7% drop in full-text error against the stubborn 12.71% digit error floor.

![Traditional Chinese OCR error chart comparing 200 DPI vs 300 DPI Tesseract 5 chi_tra on real NHIA Chapter 9 page 1 showing full-text CER dropping from 31.14% to 16.28% and digit-only CER dropping from 17.80% to 12.71%](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/05-nhia-ocr-dpi-hero.png?v=3)

_Figure 1: Header-stripped Tesseract 5 (chi_tra + eng) CER on NHIA Chapter 9 page 1 — 300 DPI cut full-text error 47.7%, yet digit error stayed at 12.71%._

The operational lesson is direct. Stripping inter-CJK OCR spaces makes scanned Chinese bulletins searchable inside Milvus 2.5's International Components for Unicode (ICU) index, so clinicians can locate the right attachment reliably. However, **12.71% digit error on a clean 300-DPI scan means CPU Tesseract alone cannot drive automated dosage or price answers** without linking the original PDF page for human review or routing flagged numeric scans through a sovereign vision-language parser.

> **Key Takeaway:** Per-page OCR triage and CJK space normalization make scanned Chinese bulletins searchable without wasting CPU. Still, 12.71% digit error at 300 DPI requires human verification or vision-model fallback for clinical dosages.

---

## 3. Auditing 100 Clinical Cells: Where Fast TableFormer Silently Breaks

Most RAG write-ups declare victory the moment a parser emits Markdown pipes. To verify whether Docling's table extraction held up on real clinical rules, we audited **10 rows across 10 columns (100 cells total)** from the NHIA Chapter 9 PD-L1 immune-checkpoint biomarker matrix (`nhia-sec9-1151123.pdf`, pages 51–53, `lab_a3_results.json`). Because `10-compile-kfp-pipeline.py` switches to `TableFormerMode.FAST` on documents exceeding 20 pages to protect CPU throughput, this 109-page bulletin ran in fast mode.

The hand audit measured **84 / 100 clean cells (84.0%)** across 6 clean rows (P001, P015, P012, P021, P043, P052) and exposed **four distinct silent failures across the remaining 4 rows**:

| Approval Code (Page) | Defective Cells | Exact Failure Observed in Fast TableFormer |
| :--- | ---: | :--- |
| P013 (p.51) | 4 / 10 | Approval code P013 shifted into Col 2 (pembrolizumab), leaving Col 1 blank; 2 trailing cols clipped at 750-char chunk boundary |
| **P044 (p.52)** | **2 / 10** | **Col 4 (atezolizumab) merged "Not reimbursed" (本藥品尚未給付於此適應症) and "IC >= 5%" into one contradictory cell; 1 trailing col clipped** |
| P051 (p.52) | 2 / 10 | Cols 2–3 emitted blank due to a vertical PDF rowspan continuation across rules |
| P072 (p.53) | 8 / 10 | Wrapped multi-line row split into two Markdown rows, slicing 8 drug cells mid-phrase |

Look closely at row **P044** (p.52). That single merged cell tells an LLM that atezolizumab is simultaneously *not reimbursed* and *reimbursed at IC >= 5%* *(immune-cell PD-L1 score >= 5%)* — with zero parser exception raised and valid Markdown syntax all the way into Milvus. Across the remaining 14 defective cells, shifted approval codes (P013), vertical rowspan blanks (P051), and split wrapped rows (P072) silently scrambled drug-to-indication alignment without tripping any ingestion alert.

Our hardened pipeline already preserves Markdown table headers across split chunks (`add_chunks()` in `10-compile-kfp-pipeline.py`) so downstream rows never lose their drug column labels. For production hospital tables, three extra safeguards belong directly in Stage 2:
- Selective Accurate Mode: Tables wider than 6 columns run under `TableFormerMode.ACCURATE`, paying the CPU cost only on dense matrices rather than across all 109 pages.
- Row-Width & Contradiction Checks: Programmatic assertions verify `len(cells) == len(headers)` and flag any cell combining positive and negative reimbursement phrases for human review before indexing.
- Dynamic Wide-Row Ceiling: Expanding the chunk limit whenever a single wide table row exceeds 750 characters prevents trailing drug columns from being truncated mid-row.

> **Key Takeaway:** Valid Markdown pipes do not guarantee accurate clinical tables. Auditing 100 real biomarker cells exposed column shifts and contradictory merged cells that require row-width assertions and selective accurate-mode parsing.

---

## 4. Stopping Adjacent-Drug Bleed With Line-Anchored Regex

Oncology regulations create a hazard rarely seen in financial filings: **multiple high-cost drugs sharing one page with completely different duration limits**. Page 1 of `nhia-sec9-1151123.pdf` packs three Aromatase Inhibitors into 28 lines:

- 9.1.1 Exemestane: Cannot be combined with tamoxifen or another aromatase inhibitor, and usage must not exceed 3 years (不得超過三年).
- 9.1.2 Anastrozole (five lines below): Principle duration not exceeding 5 years (不超過五年為原則).
- 9.1.3 Letrozole (bottom of page 1): Maximum daily dose 2.5 mg, usage must not exceed 4 years (不得超過四年).

Fixed-character chunkers slice straight across those headings, blending Anastrozole's 5-year cap or Letrozole's 4-year cap into Exemestane's chunk. Meanwhile, an early naive clause regex (`9\.\d+`) failed in **two opposite directions**: it truncated 9.1.1 down to 9.1 (breaking sub-clause matching on updates), and when unanchored it falsely matched inline clinical lab measurements like 9.5 g/dL hemoglobin thresholds inside drug prose.

Our hardened chunker anchors the full-depth sub-clause regex to line start and adds a negative lookahead excluding clinical units:

```python
# Verbatim from manifests/lab-a3/10-compile-kfp-pipeline.py
CLAUSE_RE = re.compile(
    r"^\s*(9\.\d+(?:\.\d+)*)(?:\.|\s|$)"
    r"(?!\s*(?:g/dL|mg/dL|mg|mL|ml|cm|mm|%|kg|mcg))"
)
```

Grouping page blocks by `(orig_pg, cur_clause, cur_sec, was_ocr)` binds every numbered sub-item (1) and (2) strictly to its parent `clause_id` (9.1.1, 9.1.2, or 9.1.3) and repeats that parent metadata header whenever a long drug rule spans multiple chunks. Figure 2 shows all three clauses cleanly separated on page 1.

![Real 300-DPI crops of NHIA Chapter 9 page 1 isolating 9.1.1 Exemestane 3-year limit from neighboring 9.1.2 Anastrozole 5-year and 9.1.3 Letrozole 2.5 mg 4-year limits using line-start regex with clinical-unit lookahead](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/pdf-c4-nhia-exemestane.png?v=4)

_Figure 2: Real 300-DPI crops of `nhia-sec9-1151123.pdf` page 1 — line-anchored sub-clause chunking isolates 9.1.1 Exemestane (3 yrs) from 9.1.2 (5 yrs) and 9.1.3 (2.5 mg / 4 yrs) while ignoring 9.5 g/dL._

Isolating drugs inside a single baseline PDF solves static chunking, but real reimbursement manuals change every month — introducing a harder two-column geometry and cutover problem.

---

## 5. Two-Column Amendments, Dynamic Cuts, & Live Temporal Staging

The hardest real-world healthcare hurdle arrives whenever NHIA updates an existing drug rule. On December 11, 2026, NHIA published official bulletin 健保審字第1150058724號 revising **Clause 9.67 Ponatinib (Iclusig)** effective **116/01/01 (January 1, 2027)** to cover newly diagnosed **Ph+ ALL** *(Philadelphia chromosome-positive acute lymphoblastic leukemia)* adults. A companion price-reduction table lowered 15 mg reimbursement (BC27269100) from NT$1,674 to NT$1,215.

The amendment PDF (`nhia-amend-967-v2-1160101.pdf`) lays out a **two-column side-by-side comparison table (修訂對照表)** with Revised Rules (修訂後給付規定) on the left and Repealed Original Rules (原給付規定) on the right. Indexing both columns together injects repealed restrictions directly beside the new eligibility criteria.

Early prototypes relied on a hardcoded `bbox.l < 0.48 * pg_w` split, hardcoded `page_num = 1` on amendments, and immediately retired active December rules upon December upload — breaking three weeks of live December hospital queries. In `10-compile-kfp-pipeline.py`, we replaced all three shortcuts with deterministic geometry and temporal state controls:

1. **Dynamic Header Divider + Span Rejection:** When TableFormer detects a two-column comparison table, Stage 2 keeps Column 0 (`df.iloc[:, 0]`) while rejecting any cell carrying the old header. When Docling emits text items instead, Stage 2 locates the 原給付規定 header cell's `bbox.l` per page (`div_x = bbox.l - 4.0`, falling back to `0.48 * pg_w` only if absent). It discards every block starting at `>= div_x` or extending past `div_x + 12.0` and raises a `RuntimeError` if any old-column header leaks through.
2. **Real Per-Block Page Numbers & Per-Row Price Dates:** Multi-page amendments retain each block's true PDF page number (p.1 and p.2 instead of hardcoded page 1). Price schedules extract the ROC effective date **per drug row** (116/01/01 on BC27269100) and reject undated NHIA documents with `ValueError`.
3. **Future Staging -> Cutover -> Revival Guard:** Stage 3 compares each chunk's `effective_date_int` (INT64, e.g., 1160101) against `as_of_roc_int`:

```python
# Condensed from manifests/lab-a3/10-compile-kfp-pipeline.py (Stage 3)
if cid in newer_clause_dates and c_eff < newer_clause_dates[cid]:
    c["status"] = "superseded"  # Revival guard: block older baseline reactivation
elif stats["domain_profile"] == "nhia" and c_eff > eff_today_roc:  # as_of_roc_int
    c["status"] = "scheduled"   # Future rule staged; active rules untouched
# ... Embed & INSERT new rows first (crash-safe) ...
if new_eff_int <= eff_today_roc:
    to_retire = [r for r in old_rows if int(r["effective_date_int"]) < new_eff_int]
```

Figure 3 shows the real 250-DPI two-column amendment and companion price table processed by those controls.

![Real 250-DPI crops of NHIA 9.67 Ponatinib two-column comparison table and companion drug price schedule showing dynamic header column cut keeping left revised column and per-row 116/01/01 date lock on BC27269100](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/pdf-c7-nhia-967-spatial-cut.png?v=7)

_Figure 3: Real 250-DPI crops of the NHIA 9.67 Ponatinib amendment and price bulletin — dynamic 原給付規定 header cutting drops repealed rules while per-row parsing locks 116/01/01 on BC27269100._

We verified all three lifecycle phases live in Milvus 2.5 on our cluster (`lab_a3_results.json`):
- Phase 1 — Dec 29 Staging (`as_of_roc_int = 1151229`): Uploading the Jan 1 amendment and price sheet landed both 9.67 chunks (p.1, p.2) and both price rows as scheduled, leaving December's active 115/11/23 9.67 chunks (p.44, p.45) completely untouched.
- Phase 2 — Jan 1 Cutover (`as_of_roc_int = 1160101`): Running cutover embedded and inserted the 116/01/01 9.67 chunks (p.1, p.2) as active first, then flipped the two 115/11/23 chunks (p.44, p.45) to superseded for medical-legal auditability.
- Phase 3 — Live Revival Guard: Re-uploading the old 109-page 115/11/23 baseline PDF kept 116/01/01 active and forced the re-uploaded 115/11/23 9.67 chunks directly to superseded.

Figure 4 shows all three live Milvus 2.5 state transitions captured straight from the cluster.

![Live monochrome terminal printout of Milvus 2.5 NHIA Clause 9.67 temporal lifecycle showing Dec 29 staging as SCHEDULED, Jan 1 cutover flipping 116/01/01 ACTIVE and 115/11/23 SUPERSEDED, and live revival guard blocking old baseline reactivation](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/04-milvus-delta-and-docling-diff.png?v=4)

_Figure 4: Live Milvus 2.5 temporal lifecycle for Clause 9.67 — future staging (scheduled), crash-safe Jan 1 cutover (p.1/p.2 active, p.44/p.45 superseded), and live revival blocking._

> **Key Takeaway:** Dynamic header cutting paired with effective-date staging lets pipelines ingest future regulatory amendments without retiring live rules early or losing historical audit trails.

---

## 6. Five Parsing Checks Before Going Live on Regulated PDFs

Before promoting any healthcare or regulatory document parser into production, five adversarial checks catch the silent failures that break downstream RAG:

1. **Inline clinical thresholds (9.5 g/dL or 9.2 mg):** Does the clause splitter ignore lab units while still isolating nested sub-clauses like 9.1.1 and 9.67?
2. **100-cell audit on the widest multi-page table:** Did fast TableFormer shift any approval codes or merge contradictory coverage statuses into one cell?
3. **Separate digit-only CER on 300-DPI scans:** Does the application warn users or route to a vision model whenever scanned numbers are involved?
4. **Future-dated amendment upload before cutover:** Do current active rules remain untouched while upcoming clauses land in scheduled state?
5. **Old baseline re-upload after a newer amendment is live:** Does the pipeline block older clauses from reviving and overwriting newer regulations?

---

## 7. Production Support Posture & Guardrails

Every component exercised in this healthcare ingestion pass maps directly to the [Red Hat OpenShift AI 3.5 release notes](https://docs.redhat.com/en/documentation/red_hat_openshift_ai_self-managed/3.5/html/release_notes/index) support posture established in [Part 04](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k):

| OpenShift AI / Parsing Component | RHOAI 3.5 Support Tier | Role in This Build |
| :--- | :--- | :--- |
| **AI Pipelines (KFP v2)** | GA | Runs per-page triage, Docling/Tesseract parsing, and `as_of_roc_int` staging DAGs |
| **Docling 2.159.2 & Tesseract 5** | Community / Open-Source (MIT / Apache 2.0) | Runs offline inside our multi-stage Red Hat UBI 9.7 worker (`rag-worker:ubi9`) |
| **Milvus 2.5.27 (Standalone)** | Community / Self-Managed | Stores UTF-8 chunks with `effective_date_int` (INT64) and `status` temporal metadata |

Moving these healthcare parsing patterns from a single-node proving ground into a live hospital cluster adds four non-negotiable production guardrails:

> **Production Guardrails Beyond This Benchmark**
>
> - **Deterministic Primary Keys & Atomic Cutover:** Production Milvus schemas replace `auto_id=True` delete-then-insert with deterministic primary keys and an explicit `effective_date_int <= query_date_int` query filter so midnight cutovers never depend on a batch re-run.
> - **Selective Accurate TableFormer & Cell Validation:** Wide clinical matrices (> 6 columns) run under `TableFormerMode.ACCURATE` paired with row-width assertions and contradiction checks before chunks become searchable.
> - **Human-in-the-Loop or Vision Fallback for Scanned Doses:** Scanned pages flagged with `chunk_kind == "ocr_text"` surface direct PDF page citations in the UI and route numeric dosing queries through a sovereign vision-language model or pharmacist sign-off.
> - **Multi-Chapter Regex Generalization:** Expanding beyond Chapter 9 generalizes `CLAUSE_RE` across all NHIA sections (`^\d+\.\d+(?:\.\d+)*`) backed by an automated regression suite covering every chapter's formatting quirks.

With healthcare parsing, OCR ceilings, and temporal rule lifecycles verified, **[Part 06](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4)** shifts cleanly to **Financial Services (Cathay Financial Holding 2882)**. There we run a 6-stage Milvus retrieval comparison, a 2×2 model-scale vs. retrieval matrix (3B vs. 120B), and live 8 GB GPU prefix-caching physics.

Have you ever hand-audited your RAG parser's output on a dense 10-column regulatory or clinical table — and what silent cell merge or column shift surprised you most? Share your war stories in the comments.

**Series Navigation:** **[<- Previous: Post #04 — Sovereign RAG Pipelines on OpenShift AI 3.5](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k)** · *Part 05 (You are here)* · **[Next: Post #06 — Retrieval Precision & 8 GB GPU Physics ->](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4)**

### Full Retina Edition & Declarative Manifests
- **Full Retina Edition (GitHub Pages):** [Taming Healthcare PDFs for Sovereign RAG: OCR, Tables, & Rule Staging](https://michlin0825.github.io/showroom-to-bare-metal/track-a/05-taiwan-pdf-docling-nhia-delta/)
- **Reproducible Code & Manifests:** All declarative manifests, KFP v2 Docling/Tesseract pipelines, and temporal staging logic live in **[`manifests/lab-a3/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a3)**.
