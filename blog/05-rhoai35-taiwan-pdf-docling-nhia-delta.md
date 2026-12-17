---
title: "Taming Real Taiwan PDFs for Sovereign RAG: Docling TableFormer, 0-Byte CPA OCR, & NHIA Clause Superseding"
published: true
description: "Zero pre-slicing across 293 real Taiwan FSC & NHIA PDF pages: At-a-Glance 10-challenge cue card plus diligent 250-DPI red-box proofs for multi-header spreads, accounting parentheses, 0-byte CPA scans, nested clinical exclusions, and bbox.l<48% NHIA clause superseding."
tags: openshift, ai, rag, python
series: "Showroom to Bare Metal"
---

_In **[Part 1 (Post #04)](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k)**, we hardened our 100% Non-PRC Sovereign RAG platform on Red Hat OpenShift AI `3.5.6` + `Milvus 2.5.27`, walked through the verified AWS Bedrock reality check, and solved 5 bare-metal scars. Now in **Part 2**, we open the real PDFs. Instead of "cheating" with pre-sliced toy pages, we ingested **all `293` full untouched pages** of real 2025/2026 Taiwan filings — **TSMC (`2330`, 92p)**, **Cathay FHC (`2882`, 82p + 200-DPI 0-byte CPA scan)**, and **Taiwan NHIA Chapter 9 (`第9節 抗癌瘤藥物`, 109p + Dec 2026 live amendments)** — and inspect **5 real 250-DPI original PDF ground-truth crops** side-by-side with the exact mechanisms that solved them._

---

## 1. Zero Pre-Slicing & Why Tables Alone Never Tell the Story

Most RAG tutorials look magical because the author hand-extracts the 2 clean paragraphs containing the answer before indexing. In real Taiwan Financial Supervisory Commission (**FSC**, `金管會`) annual reports and National Health Insurance Administration (**NHIA**, `健保署`) drug-reimbursement bulletins, the hardest bugs live inside the raw PDF layout itself:

- Double-page landscape financial spreads printed side-by-side on one wide PDF page.
- Detached `Units: NT$ Thousands` (`單位：新台幣仟元`) captions floating above or below the table, wide-spaced accounting parentheses `( 2,969,734 )`, and red corporate chop seals (`印鑑`).
- Zero-byte scanned **CPA Audit Reports (`會計師查核報告`)** that silently yield `0` characters in `PyPDF`.
- Borderless 2-column **Amendment Comparison Tables (`修訂對照表`)** that put the new rule (`修訂後給付規定`) and the repealed rule (`原給付規定`) side-by-side — where naive indexing poisons doctors with contradictory clauses and triggers **NHI Claim Clawbacks (`健保核刪`)**.

Before we dive diligently into **Plane 1's five document-engineering bosses (`C1`–`C4` & `C7`)** here — and **Plane 2's five retrieval/GPU bosses (`C5`–`C6`, `C8`–`C10`)** in **[Part 3 (Post #06)](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4)** — use this **At-a-Glance Technique Cue Card** to map every challenge to its exact technical combination.

---

## 2. At-a-Glance Technique Cue Card (All 10 Taiwan RAG Bosses)

| ID | Taiwan Enterprise Boss | Primary Plane | Exact Technique Combination Used in Lab A3 | Where Covered |
| :-: | :--- | :---: | :--- | :---: |
| **C1** | **Multi-Header & Double-Page FSC Financial Spreads** | Plane 1 | `Docling 2.x TableFormer` + `compact_md()` (`-54.6%` Markdown space trim) | **Part 2 (§3)** |
| | | | | |
| **C2** | **ROC Years (`民國114年`), Accounting `(2,969,734)`, & Detached Units (`單位：新台幣仟元`)** | Plane 1 + 2 | Domain unit-lifting regex + contextual `zh-TW` header injection + Same-Page Companion Lookup (`< 3 ms`) | **Part 2 (§4) & Part 3** |
| | | | | |
| **C3** | **0-Byte Scanned CPA Audit Reports (`會計師查核報告`)** | Plane 1 | `download_and_triage` (`embedded_text < 40`) -> `Docling` + `Tesseract 5` (`chi_tra+eng`, Apache 2.0) | **Part 2 (§5)** |
| | | | | |
| **C4** | **Deeply Nested NHIA Clinical Rules & Adjacent-Drug Bleed** | Plane 1 + 2 | Clause-aware NHIA regex chunking (`^\d+\.\d+(?:\.\d+)?\.`) + contextual `clause_id` header | **Part 2 (§6)** |
| | | | | |
| **C5** | **CJK Word Segmentation & Exact Codes (`41000`, `BC27269100`, `9.67`)** | Plane 2 | `Milvus 2.5` native Unicode `ICU` BM25 + `IBM Granite 278M` Dense + server-side `RRFRanker` | **Part 3 (Post #06)** |
| | | | | |
| **C6** | **Cross-Entity & Subsidiary Leakage (`2330` vs `2882` / `越南國泰`)** | Plane 2 | Strict Milvus scalar filter (`status == "active" and company_code == "..."`) + `mMARCO` Cross-Encoder | **Part 3 (Post #06)** |
| | | | | |
| **C7** | **Borderless 2-Col NHIA `修訂對照表` & Partial Clause Superseding** | Plane 1 | **Docling spatial `bbox.l < 0.48 * page_w` column cut** (drops Col 1 `原給付規定`) + Milvus clause-level `status="superseded"` + Price Row Lock | **Part 2 (§7)** |
| | | | | |
| **C8** | **Out-of-Scope Hallucination & Unfunded Prompt Burn** | Plane 2 | `mMARCO` Cross-Encoder confidence gate (`top_score < 2.5` -> auto-abstain, **`0` GPU tokens**) | **Part 3 (Post #06)** |
| | | | | |
| **C9** | **`8 GB` VRAM `2048`-Token Context Crash & Latency Waterfall** | Plane 2 | `Precision top_3` (`1,411.5` avg tok vs Naive `12/12 HTTP 400`) + `vLLM --enable-prefix-caching` (`4.80×` TTFT) + `top_8×550` CPU rerank (`-59.7%`) | **Part 3 (Post #06)** |
| | | | | |
| **C10** | **10-Digit Multi-Row Financial Arithmetic (`3B` Boundary)** | Plane 2 / Lab A5 | Honest zero-evasion boundary (`3B` `58.73%` vs exact `DataFrame` `58.66%`, `+7 bps`) -> Agentic Tool Calling in Lab A5 | **Part 3 (Post #06)** |

---

## 3. Deep Dive C1 — Multi-Header & Double-Page FSC Financial Spreads (`TSMC 2330`)

**Goal:** Keep side-by-side Consolidated and Standalone income statements strictly separated with intact column alignment — without doubling our vector index with whitespace bloat.

Open `tsmc-2330-2025-annual.pdf` to **PDF Page 65** (printed book spread `pp. 126–127`), and you immediately see why generic PDF extractors fail on real Taiwan annual reports: TSMC publishes **two complete 5-column income statements side-by-side on ONE single wide landscape PDF page** — Consolidated (`台積公司及子公司財務報表`) on the left, Standalone (`台積公司財務報表`) on the right, each crowned by a tiny `單位：新台幣仟元` (*Unit: NT$ Thousands*) caption.

![C1 Ground Truth real 250-DPI crop of TSMC 2025 Annual Report p.65 showing side-by-side Consolidated 3,809,054,272 and Standalone 3,784,388,760 tables with red, green, and amber callout boxes](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/pdf-c1-tsmc-spread.png)

_Figure 1: Real 250-DPI crop of `tsmc-2330-2025-annual.pdf` p.65 — Red Box = Consolidated Net Revenue (`3,809,054,272`, `+32%`), Green Box = Standalone Net Revenue (`3,784,388,760`, `+31%`) & COGS (`1,564,313,067`), Amber Boxes = detached `單位：新台幣仟元` headers, Blue Dashed Line = double-page spread seam._

### Under-the-Hood Mechanism
1. **Why `PyPDF` fails:** Stream-order text extraction scans horizontally across `y`-coordinates from left margin to right margin — interleaving Left Row 1 (`3,809,054,272`) directly into Right Row 1 (`3,784,388,760`) into a flat, headerless string.
2. **How `Docling TableFormer` + `compact_md()` solves it:** Docling's layout model detects the two disjoint table bounding boxes first, then **`TableFormer`** predicts the row/column grid topology of each table independently and serializes each into clean Markdown pipes (`| 項目 | 民國114年 | ... |`). Our 3-line `compact_md()` strips Docling's ~480K pretty-print alignment spaces, cutting TSMC's 92-page index from **`1,412` -> `641` clean chunks (`-54.6%` bloat)** while preserving 100% of column alignment!

---

## 4. Deep Dive C2 — ROC Years (`民國114年`), Accounting Parentheses, & Detached Units (`Cathay 2882`)

**Goal:** Keep ROC fiscal years, negative accounting parentheses `(2,969,734)`, subsidiary headings, and detached `NT$ Thousands` unit captions attached to every retrieved financial row.

Taiwan financial statements combine **four distinct layout traps** on the exact same page — look at our real multi-region 250-DPI crops of **Cathay FHC (`cathay-2882-2025-annual.pdf`) Pages 51 and 59**:

1. **ROC Calendar Years (`民國114年度` = 2025, `113年度` = 2024):** Queries mix Western and ROC years freely.
2. **Wide-Spaced Accounting Parentheses:** Look at `p.59` (*Cathay Life Vietnam*, `越南國泰人壽`) — negative cost is printed as **`(   2,969,734 )`** with wide padding inside the parentheses, not `-2,969,734`.
3. **Detached Unit Captions & Red Corporate Chop Seals (`印鑑`):** On `p.51`, `單位：新台幣仟元，惟每股盈餘為元` (*Unit: NT$ Thousands, except EPS in NT$*) floats in the top-right corner outside the table grid, while three red corporate chop seals sit at the bottom.
4. **Detached Subsidiary Heading Split (Our Real Run-1 Bug!):** On `p.59`, Docling emitted the heading `越南國泰人壽保險有限公司 簡明綜合損益表` as a short standalone chunk separate from the numeric table underneath it. In our first benchmark run, the heading chunk ranked #1 (only `581` prompt tokens!) and the LLM missed the actual table rows!

![C2 Ground Truth multi-region real 250-DPI crop of Cathay FHC 2882 p.51 showing Code 41000 337,809,583 plus red corporate chop seals and p.59 showing detached Vietnam Cathay Life heading, unit caption, and accounting parentheses (2,969,734)](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/pdf-c2-cathay-tables-seals.png)

_Figure 2: Multi-region real 250-DPI crop of `cathay-2882-2025-annual.pdf` pp. 51 & 59 — isolating Code `41000` (`$337,809,583`), detached `單位：新台幣仟元` (Amber), detached subsidiary heading (Blue), accounting parentheses `( 2,969,734 )`, and official red corporate chop seals (`印鑑`)._

### Under-the-Hood Mechanism (Ingestion + Retrieval Pair)
- **Plane 1 (Ingestion):** Every chunk receives a standardized `zh-TW` contextual metadata header (`[領域:FSC | 對象:2882 | 條次:GENERAL | 年度/生效日:114/12/31 | 來源:cathay-2882-2025-annual.pdf p.51]`), and whenever a page prints a currency/unit caption (*Unit: NT$ Thousands*, `單位：新台幣仟元`), we copy that unit label onto every table chunk on that page so split chunks never lose their `1,000×` scale.
- **Plane 2 (Retrieval — Same-Page Companion Expansion):** As we'll prove in Part 3, adding a 12-line `< 3 ms` Milvus sibling query on `(source_file, page_num)` automatically stitches detached unit captions and table chunks back onto heading hits — flipping `FSC-05` (`Cathay 41000`) from a Run-1 hallucination straight to verbatim **`新台幣337,809,583仟元`**!

---

## 5. Deep Dive C3 — 0-Byte Scanned CPA Audit Reports (`會計師查核報告`)

**Goal:** Detect and OCR image-only CPA audit reports automatically — without wasting 5× CPU running OCR on normal digital pages.

In Taiwan MOPS filings and bank credit packages, stamped CPA audit opinions (`會計師查核報告`) and signed board resolutions are routinely inserted as **flat raster images** inside an otherwise digital PDF. To test this honestly without guessing, we rasterized Cathay FHC `p.48` at 200 DPI (`embedded_text_len = 0` bytes) and uploaded `fsc/cathay-2882-cpa-scanned-ocr.pdf` directly to `s3://s3-a3-rag-docs`.

![C3 Ground Truth real 250-DPI crop of Cathay FHC 2882 p.48 CPA Audit Report showing Audit Title, CPA Opinion, and Key Audit Matters with PyPDF 0 chars vs Docling plus Tesseract 5 chi_tra 3,379 chars verdict](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/pdf-c3-cathay-cpa-ocr.png)

_Figure 3: Real 250-DPI crop of `cathay-2882-cpa-scanned-ocr.pdf` (`p.48` CPA Audit Report) — Red = Audit Title, Green = CPA Opinion (`民國114年及113年12月31日之合併資產負債表`), Blue = Key Audit Matters (`關鍵查核事項`)._

### Under-the-Hood Mechanism
1. **Stage 1 (`download_and_triage`):** Before invoking heavy OCR on all 293 pages (which would burn 5× CPU unnecessarily), `pypdf` scans each page's embedded character count in `< 1s`. Any page with `< 40` embedded characters is flagged in `triage_json["scan_pages"]`. **Why `< 40` instead of `== 0`?** Many scanned corporate reports still carry a digital running header or footer (such as *"Cathay FHC Financial Report 47"*, `國泰金控財報 47`, ~10–25 characters) — checking `== 0` silently misses those hybrid scans, whereas `< 40` catches them reliably without triggering OCR on normal digital pages.
2. **Stage 2 (`docling_parse_normalize`):** When `scan_pages` is non-empty, Docling activates **`TesseractCliOcrOptions(lang=["chi_tra", "eng"], force_full_page_ocr=True)`** (100% Apache 2.0, Non-PRC — replacing `RapidOCR`/PaddleOCR).
3. **Empirical Result:** `PyPDF` extracted **`0` characters** (silent data loss!). `Docling + Tesseract 5 (chi_tra+eng)` recovered **`3,379` Traditional Chinese characters into `8` active Milvus 2.5 chunks in `10.85 seconds`** — preserving `會計師查核報告`, `查核意見`, and `關鍵查核事項` verbatim!

---

## 6. Deep Dive C4 — Nested NHIA Clinical Exclusions & Adjacent-Drug Bleed (`第9節`)

**Goal:** Isolate each drug's statutory duration cap and negative exclusions so neighboring cancer drugs on the exact same page never bleed across chunk boundaries.

Healthcare compliance (`健保給付規定`) introduces a completely different failure mode from financial tables: **high-density neighboring clauses on the exact same page**. Look closely at **Page 1 of real `nhia-sec9-1151123.pdf`** (`第9節 抗癌瘤藥物`, *Chapter 9: Antineoplastic Drugs*):

- **`9.1.1. Exemestane` (Green/Red):** *Cannot be combined with `tamoxifen` or another aromatase inhibitor* (`不得與 tamoxifen 或其他 aromatase inhibitor 併用`), and **`(2) 本案藥品使用不得超過三年`** (*usage must not exceed **3 years***).
- **Adjacent `9.1.2. Anastrozole` (Amber — 5 lines below!):** *Principle duration not exceeding **5 years*** (`不超過五年為原則`).
- **Adjacent `9.1.3. Letrozole` (Amber — bottom of same page!):** *Maximum daily dose **`2.5mg`**, usage must not exceed **4 years*** (`每日最大劑量2.5mg，使用不得超過四年`).

![C4 Ground Truth real 250-DPI crop of NHIA Chapter 9 p.1 showing 9.1.1 Exemestane exclusion and 3-year limit in green and red vs neighboring 9.1.2 Anastrozole 5-year and 9.1.3 Letrozole 2.5mg 4-year trap clauses in amber](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/pdf-c4-nhia-exemestane.png)

_Figure 4: Real 250-DPI crop of `nhia-sec9-1151123.pdf` p.1 — illustrating why naive fixed-character chunking bleeds `9.1.2`'s **5 years** and `9.1.3`'s **`2.5mg` / 4 years** directly into `9.1.1 Exemestane`'s **3-year** statutory limit._

### Under-the-Hood Mechanism
- **No-RAG Failure (`Llama-3.2-3B`):** Hallucinated an entirely fabricated contraindication (*"cannot be combined with Methoxyflurane"*, `"不得與甲基苯丙胺（Methoxyflurane）併用"`) — a dangerous medical fabrication!
- **Clause-Aware NHIA Chunking:** Our NHIA domain profile splits strictly on statutory clause boundaries (`r"(?m)^\s*(9\.\d+(?:\.\d+)?)\."`), attaches the clause key (`條次:9.1.1`) into both the Milvus scalar `clause_id` field and the chunk header, and keeps negative exclusion sub-clauses `(1)`, `(2)` atomic inside their parent drug clause.
- **Empirical Result (`NHIA-01`):** `Llama-3.2-3B` returned the **exact verbatim statutory law** — *"cannot be combined with tamoxifen or other aromatase inhibitors; usage must not exceed three years"* (`"不得與 tamoxifen 或其他 aromatase inhibitor 併用。此外，本案藥品使用不得超過三年。"`) — zero bleed from `9.1.2` or `9.1.3`!

---

## 7. Deep Dive C7 (The Crown Jewel) — Borderless 2-Col NHIA `修訂對照表` (`bbox.l < 48%`) & Live Milvus Delta Superseding

**Goal:** Ingest ONLY the newly effective left-hand rule, physically drop the legacy right-hand rule, and flip outdated chunks to `[SUPERSEDED]` without deleting audit history.

This is the single most valuable real-world engineering pattern in Lab A3 — and the one **no out-of-the-box cloud or open-source RAG stack solves automatically**.

On **December 11, 2026**, Taiwan's NHIA issued official bulletin **`健保審字第1150058724號`** updating **Clause `9.67. Ponatinib (Iclusig)`** effective **`116/01/01` (Jan 1, 2027)** — expanding coverage to **newly diagnosed Ph+ ALL adult patients combined with chemotherapy** (`I. 新診斷之病人，且須併用化療 (116/1/1)`) alongside a **Drug Price Revision Table (`附件1`, `BC27269100` `Iclusig 15mg`: `1,674 -> 1,215`)**.

Look at the real 250-DPI official NHIA PDFs below:
- **Left Panel (`nhia-amend-v2-a.pdf`):** A **2-column side-by-side comparison table** (`修訂後給付規定` on the left, `原給付規定` on the right). Worse, Taiwan NHIA PDFs frequently insert CJK kerning spaces (`修 訂 後`) and omit inner grid borders, so even `Docling TableFormer` sometimes classifies the page as two free-floating text columns (`doc.tables == []`)!
- **Right Panel (`nhia-price-v2.pdf`):** Row 1 (`BC27269100`, `15mg`, `1,674 -> 1,215`) sits directly above Row 2 (`BC27270100`, `45mg`, `4,941 -> 3,280`) — requiring exact row-level cell binding.

![C7 Ground Truth real 250-DPI Left-Right crop of NHIA 9.67 Ponatinib amendment showing bold crimson dashed vertical spatial cut at x=48 percent keeping Col 0 Active 116/01/01 and dropping Col 1 Legacy on the left plus Drug Price Table locking Row 1 BC27269100 15mg 1,674 to 1,215 on the right](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/pdf-c7-nhia-967-spatial-cut.png?v=2)

_Figure 5: Real 250-DPI Left-Right ground-truth proof for **C7** — **Left:** Bold crimson dashed cut line at `x = 48%` (`Docling prov[0].bbox.l < 0.48 * page_w`) keeps **Col 0 (`修訂後給付規定`, Green)** including the newly added `I. 新診斷之病人，且須併用化療 (116/1/1)` while physically discarding **Col 1 (`原給付規定`, Red X)**. **Right:** Full bulletin table + zoomed key columns showing Row 1 price lock (`BC27269100` `15mg`: `1,674 -> 1,215`) cleanly isolated from Row 2 (`45mg`: `4,941 -> 3,280`)._

### Under-the-Hood Mechanism: Two-Layer Spatial Cut + Clause-Level Soft-Supersede
Why can we trust this deterministically at the theory level? Because **every Docling text element carries exact PDF page geometry (`item.prov[0].bbox.l` in points)**!

**Why `0.48 * page_w` — and how to make it self-healing in production:** A `48%` cutoff places a `2%` safety margin just left of the `50%` center divider, keeping left-column *Revised Rules* (`修訂後給付規定`) items cleanly while dropping right-column *Original Rules* (`原給付規定`) items starting around `51–53%`. For maximum resilience against future bulletin template changes, dynamically derive the horizontal cut line from the detected `bbox.l` coordinate of the *Original Rules* (`原給付規定`) header cell itself whenever present, falling back to `0.48 * page_w`!

```python
# Excerpt from 10-compile-kfp-pipeline.py (annotated — pure-ASCII \uXXXX in KFP source!)
# 1. Detect Taiwan NHIA 2-col Amendment Comparison Table (immune to CJK kerning spaces!)
is_amend = ("\u4fee\u8a02\u5f8c" in no_ws and "\u539f\u7d66\u4ed8" in no_ws)  # 修訂後 + 原給付

# 2. If TableFormer detected a 2-col table, keep ONLY Column 0 (修訂後給付規定)
# 3. Spatial fallback when borderless grid yields doc.tables == []:
#    Drop every PDF text item whose left bounding box starts past 48% of page width!
if is_amend and not kept_table_col0:
    kept_lines = []
    for item, _ in doc.iterate_items():
        if getattr(item, "prov", None) and getattr(item, "text", "").strip():
            pno = item.prov[0].page_no
            pw = doc.pages[pno].size.width          # Exact PDF page width (pts)
            if item.prov[0].bbox.l < pw * 0.48:     # Left half = 修訂後; Right >= 48% = 原規定 -> DROP!
                kept_lines.append(item.text.strip())

# 4. Stage 3 (embed_milvus_delta_upsert): Clause-Level Soft-Supersede in Milvus 2.5!
#    Never delete history (preserve medical/legal audit trail!) — flip old 9.67 to "superseded"
#    so online queries (`filter='status == "active"'`) NEVER see stale 115/11/23 rules!
if domain_profile == "nhia" and clause_id != "GENERAL":
    old_rows = client.query(
        col, filter=f'domain == "nhia" and clause_id == "{clause_id}" and status == "active"'
    )
    # Mark old_rows status="superseded" (preserving audit history), then upsert new 116/01/01 rows!
```

### Live Terminal Proof (`Milvus 2.5` `[SUPERSEDED]` vs. `[ACTIVE]` + `C3` OCR)
Look at our live OpenShift terminal right after dropping `nhia-amend-967-v2-1160101.pdf` into `s3://s3-a3-rag-docs`:

![Live WSL2 terminal output showing Milvus 2.5 taiwan_sovereign_rag with nhia-sec9-1151123 having 316 ACTIVE and 2 SUPERSEDED chunks, nhia-amend-967-v2-1160101 ACTIVE 116/01/01, C7 Docling Col 0 only diff vs PyPDF soup, and C3 PyPDF 0 chars vs Docling Tesseract chi_tra recovery](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/04-milvus-delta-and-docling-diff.png)

_Figure 6: Live bare-metal terminal proof — `Milvus 2.5` (`Total Chunks = 1970`) cleanly flipped the `2` legacy `9.67` chunks inside the 109-page `nhia-sec9-1151123.pdf` to **`[SUPERSEDED]`** while leaving the other **`316` chunks `[ACTIVE]`**! Underneath, `[C7 HERO]` proves Col 0 (`116/01/01`, `新診斷之病人，且須併用化療`) is indexed with **zero** `原給付規定` contamination, and `[C3 HERO]` proves `Tesseract 5 chi_tra` recovers `會計師查核報告` where `PyPDF` returned `0` chars._

---

## Up Next: Part 3 — Retrieval, `8 GB` GPU Physics, & Closing Lab A2's `TMMLU+` Cliffhanger

We just proved **Plane 1** turns raw, hostile Taiwan PDFs into clean, version-governed UTF-8 chunks inside `Milvus 2.5`. In **[Part 3 (Post #06)](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4)**, we put **Plane 2** under the microscope:
- The **4-stage `Milvus 2.5 ICU` retrieval breakdown (`40% -> 90%` Recall@3 | `0.850` MRR)**,
- Why **`Naive RAG` crashes `12/12` (`100%`) with `HTTP 400`** on an `8 GB` GPU while `Hero RAG` hits **`83.3%`** (`NHIA 4/4`, `ABST 2/2`),
- **`4.80×` `vLLM` prefix caching**, a **`-59.7%` CPU reranker waterfall fix**, **closing Lab A2's `TMMLU+` cliffhanger** (including our Context-Poisoning discovery!), and the live **`MLflow 3.14`** experiment comparison!

*All declarative manifests, KFP v2 Docling/Tesseract ingestion pipelines, and `bbox.l < 48%` delta scripts for this 3-part lab live on GitHub: **[`showroom-to-bare-metal/manifests/lab-a3/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a3)**.*
