---
title: "Taming Real Taiwan PDFs for Sovereign RAG: Docling TableFormer, 0-Byte CPA OCR, & NHIA Clause Superseding"
published: true
description: "Zero pre-slicing across 293 real Taiwan FSC & NHIA PDF pages: at-a-glance 10-challenge cue card plus annotated 250-DPI red-box proofs for multi-header spreads, accounting parentheses, 0-byte CPA scans, nested clinical exclusions, and bbox.l < 48% NHIA clause superseding."
tags: openshift, ai, rag, python
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/05-cover.png
---

Most RAG tutorials look effortless because the author hand-extracts two clean paragraphs before indexing. Real Taiwan corporate filings and healthcare reimbursement bulletins are far less forgiving: double-page landscape spreads, detached "NT$ Thousands" captions, 0-byte scanned audit reports, and borderless two-column amendment tables that silently poison LLMs with repealed laws.

Rather than pre-slicing toy pages, we dropped **all 293 untouched pages** of real 2025/2026 Taiwan financial and cancer-drug filings straight into our bare-metal **Red Hat OpenShift AI 3.5.6** pipeline. Below are five annotated 250-DPI source proofs showing exactly where standard PDF splitters break — and how layout-aware parsing, automatic OCR triage, and spatial column cutting fixed every one of them.

*(Part 05 of our ["Showroom to Bare Metal"](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) series and Part 2 of our Sovereign RAG deep dive — written to stand completely on its own.)*

---

## 1. Zero Pre-Slicing: Mapping All 10 Taiwan RAG Challenges (C1–C10)

When a financial analyst asks for a subsidiary's operating cost or an oncologist checks whether a NT$100K/month cancer drug is reimbursed, a single scrambled table row or stale amendment turns a slick AI demo into a compliance liability. To test our pipeline honestly, we fed **293 untouched real Taiwan PDF pages** straight through without manual cleanup: **TSMC** (Taiwan Stock Exchange ticker 2330, 92 pages), **Cathay Financial Holding Company** (FHC, ticker 2882, 82 pages plus a 1-page 200-DPI 0-byte CPA scan), and **Taiwan NHIA** *(National Health Insurance Administration)* **Chapter 9** (第9節 抗癌瘤藥物, 109 pages plus 9 pages of Dec 2026 live amendment bulletins).

> **Bare-Metal Testbed & Non-PRC Stack Snapshot:** Everything here runs on one ~$3K bare-metal Single-Node OpenShift 4.20 host (Intel i9-13900HK + 1× 8 GB NVIDIA RTX A1000) running OpenShift AI 3.5.6 — built on the 100% **Non-PRC** *(non-People's Republic of China, excluding PRC-origin OCR and weights such as PaddleOCR)* **KFP v2** *(Kubeflow Pipelines v2)* and **Milvus 2.5.27** ingestion plane from [Part 1 (Post #04)](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k), pairing Docling 2.x, Tesseract 5 OCR, IBM Granite 278M embeddings, and local Llama-3.2-3B-Instruct.

Working through real filings from raw PDFs all the way to 8 GB GPU answers revealed **10 distinct enterprise hurdles (C1–C10)** spanning two architectural planes: **Plane 1 (Offline Ingestion)**, which parses, chunks, and indexes raw PDFs, and **Plane 2 (Online Retrieval & Inference)**, which searches and answers live user queries under tight latency and VRAM budgets.

Before zooming into our **five ingestion-led document-engineering challenges (C1–C4 and C7, with C2's companion lookup completed in Plane 2)** below — with **Plane 2's retrieval and GPU physics (C5–C6, C8–C10)** following in [Part 3 (Post #06)](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4) — this cue card maps every hurdle to its exact solution:

| ID | Taiwan Enterprise RAG Challenge | Primary Plane | Exact Technique Used | Where Covered |
| :-: | :--- | :---: | :--- | :---: |
| **C1** | **Multi-Header & Double-Page FSC** *(Financial Supervisory Commission)* **Financial Spreads** | Plane 1 | Docling 2.x TableFormer + `compact_md()` (-54.6% Markdown space trim) | **Part 2 (§2)** |
| | | | | |
| **C2** | **ROC** *(Republic of China)* **Years (民國114年), Accounting Parentheses (2,969,734), & Detached Units (單位：新台幣仟元)** | Plane 1 + 2 | Domain unit-lifting regex + contextual zh-TW header + Same-Page Companion (< 3 ms) | **Part 2 (§3) & Part 3** |
| | | | | |
| **C3** | **0-Byte Scanned CPA Audit Reports (會計師查核報告)** | Plane 1 | `download_and_triage` (`embedded_text < 40`) -> Docling + Tesseract 5 (`chi_tra+eng`) | **Part 2 (§4)** |
| | | | | |
| **C4** | **Deeply Nested NHIA Clinical Rules & Adjacent-Drug Bleed** | Plane 1 | Clause-aware NHIA regex chunking (`^\d+\.\d+(?:\.\d+)?\.`) + contextual `clause_id` header | **Part 2 (§5)** |
| | | | | |
| **C5** | **CJK Word Segmentation & Exact Codes (41000, `BC27269100`, 9.67)** | Plane 2 | Milvus 2.5 native Unicode ICU BM25 + IBM Granite 278M Dense + `RRFRanker` | **Part 3 (Post #06)** |
| | | | | |
| **C6** | **Cross-Entity & Subsidiary Leakage (2330 vs. 2882 / 越南國泰)** | Plane 2 | Strict Milvus scalar filter (`status == "active" and company_code == "..."`) + mMARCO | **Part 3 (Post #06)** |
| | | | | |
| **C7** | **Borderless 2-Col NHIA 修訂對照表 & Partial Clause Superseding** | Plane 1 | **Docling spatial `bbox.l < 0.48 * page_w` cut** + Milvus `status="superseded"` + Price Row Lock | **Part 2 (§6)** |
| | | | | |
| **C8** | **Out-of-Scope Hallucination & Unfunded Prompt Burn** | Plane 2 | mMARCO Cross-Encoder confidence gate (`top_score < 2.5` -> abstain, 0 GPU tokens) | **Part 3 (Post #06)** |
| | | | | |
| **C9** | **8 GB VRAM 2,048-Token Crash & Latency Waterfall** | Plane 2 | Precision top-3 (1,411.5 avg tok) + vLLM `--enable-prefix-caching` (4.80× TTFT) + CPU rerank cut (-59.7%) | **Part 3 (Post #06)** |
| | | | | |
| **C10** | **10-Digit Multi-Row Financial Arithmetic (3B Boundary)** | Plane 2 (→ Agentic Tool) | Honest boundary (3B 58.73% vs. exact 58.66%, +7 bps) -> deterministic MCP tool in [Post #08](https://dev.to/michlin0825/debugging-silent-http-200-failures-in-enterprise-ai-agents-mlflow-314-tracing-langgraph-mcp-4pmp) | **Part 3 (Post #06)** |

*(Quick glossary for the Part 3 Plane 2 terms previewed above: **ICU** = Unicode CJK word tokenizer; **BM25** = lexical keyword search; **RRFRanker** = Reciprocal Rank Fusion combiner; **mMARCO** = Cross-Encoder reranker; **TTFT** = Time-to-First-Token; **bps** = basis points; **MCP** = Model Context Protocol.)*

---

## 2. C1 — Double-Page FSC Financial Spreads (TSMC 2330)

Opening `tsmc-2330-2025-annual.pdf` to **PDF Page 65** (printed book spread pp. 126–127) explains immediately why naive PDF parsers corrupt financial RAG. TSMC prints **two complete 5-column income statements side-by-side on one wide landscape page**: Consolidated (台積公司及子公司財務報表) on the left and Standalone (台積公司財務報表) on the right, each topped by a tiny 單位：新台幣仟元 (*Unit: NT$ Thousands*) caption.

![C1 Ground Truth real 250-DPI crop of TSMC 2025 Annual Report p.65 showing side-by-side Consolidated 3,809,054,272 and Standalone 3,784,388,760 tables with red, green, and orange callout boxes](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/pdf-c1-tsmc-spread.png)

_Figure 1: Real 250-DPI crop of `tsmc-2330-2025-annual.pdf` p.65 — Red Box = Consolidated Net Revenue (3,809,054,272, +32%), Green Box = Standalone Net Revenue (3,784,388,760, +31%) & COGS (1,564,313,067), Orange Boxes = detached 單位：新台幣仟元 headers, Blue Dashed Line = double-page spread seam._

Traditional stream-order parsers like PyPDF scan horizontally across the entire page width, interleaving Left Row 1 (3,809,054,272) straight into Right Row 1 (3,784,388,760) as a scrambled line of digits.

**Docling's TableFormer** *(IBM/Red Hat's open-source table-structure recognition model)* detects the two disjoint table bounding boxes first and reconstructs each grid's rows and columns independently into Markdown pipes. Passing that output through our 3-line `compact_md()` whitespace normalizer collapses Docling's ~480,000 pretty-printed Markdown table-padding spaces, cutting TSMC's 92-page index from **1,412 to 641 clean chunks (-54.6% bloat)** with 100% intact column alignment.

---

## 3. C2 — ROC Years, Accounting Parentheses, & Detached Units (Cathay 2882)

Taiwan corporate statements stack four subtle layout traps inside the same financial tables, all visible in our 250-DPI crops of **Cathay FHC (`cathay-2882-2025-annual.pdf`) Pages 51 and 59**:

1. **ROC Calendar Years (民國114年度 = 2025, 113年度 = 2024):** Real analyst queries freely mix ROC and Western years.
2. **Wide-Spaced Accounting Parentheses:** On p.59 (*Cathay Life Vietnam*, 越南國泰人壽), negative costs appear as **(   2,969,734 )** with internal padding rather than -2,969,734.
3. **Detached Unit Captions & Red Corporate Chop Seals (印鑑):** On p.51, 單位：新台幣仟元，惟每股盈餘為元 floats in the upper-right margin outside the table grid, while three official red chop seals sit below.
4. **Detached Statement & Subsidiary Headings (Our Initial Miss):** On p.51 and p.59, Docling emitted standalone statement headings (such as 越南國泰人壽保險有限公司 簡明綜合損益表) separately from the numeric tables below — causing our initial benchmark run to rank the heading #1 and miss the numbers entirely.

![C2 Ground Truth multi-region real 250-DPI crop of Cathay FHC 2882 p.51 showing Code 41000 337,809,583 plus red corporate chop seals and p.59 showing detached Vietnam Cathay Life heading, unit caption, and accounting parentheses (2,969,734)](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/pdf-c2-cathay-tables-seals.png)

_Figure 2: Multi-region 250-DPI crop of `cathay-2882-2025-annual.pdf` pp. 51 & 59 — isolating Code 41000 (NT$337,809,583 thousand), detached 單位：新台幣仟元 (Orange), detached subsidiary heading (Blue), accounting parentheses ( 2,969,734 ), and official red corporate chop seals (印鑑)._

Solving this cleanly took a matched **Ingestion + Retrieval pair**. During ingestion (Plane 1), every chunk receives a standardized zh-TW contextual metadata header (`[領域:FSC | 對象:2882 | 條次:GENERAL | 年度/生效日:114/12/31 | 來源:cathay-2882-2025-annual.pdf p.51]` — *Domain, Entity, Clause, Year/Effective Date, Source*), and any page-level currency caption (單位：新台幣仟元) is copied onto every table chunk on that page so chunks never lose their 1,000× scale. Rather than blindly merging headings and full multi-row tables into oversized chunks (which would overflow both our 384-token embedder and 2,048-token 8 GB GPU budget), our Plane 2 retrieval layer runs a < 3 ms **Same-Page Companion Lookup** (`source_file` + `page_num`) that stitches sibling table chunks back onto heading hits selectively — turning our FSC-05 evaluation query (Cathay p.51 Code 41000) from an initial miss straight into verbatim **新台幣337,809,583仟元**.

---

## 4. C3 — 0-Byte Scanned CPA Audit Reports (會計師查核報告)

In Taiwan financial filings and bank credit packages, stamped **CPA Audit Reports (會計師查核報告)** are routinely embedded as flat raster scans inside otherwise digital PDFs. To test this honestly, we rasterized Cathay FHC p.48 at 200 DPI (0 embedded text bytes) and uploaded `fsc/cathay-2882-cpa-scanned-ocr.pdf` straight to S3.

![C3 Ground Truth real 250-DPI crop of Cathay FHC 2882 p.48 CPA Audit Report showing Audit Title, CPA Opinion, and Key Audit Matters with PyPDF 0 chars vs Docling plus Tesseract 5 chi_tra 3,379 chars verdict](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/pdf-c3-cathay-cpa-ocr.png)

_Figure 3: Real 250-DPI crop of `cathay-2882-cpa-scanned-ocr.pdf` (p.48 CPA Audit Report) — Red = Audit Title, Green = CPA Opinion, Blue = Key Audit Matters (關鍵查核事項)._

Running full-page OCR blindly across all 293 pages would waste 5× CPU unnecessarily. Instead, our Stage 1 triage step (`download_and_triage`) scans each page's embedded character count in under a second and flags any page with **< 40 characters** as a scan. Checking < 40 rather than == 0 is deliberate: many corporate scans still contain a 10–25 character digital header or page footer that fools an == 0 check.

When scan pages are detected, Docling activates **Tesseract 5 (`chi_tra+eng`, Apache 2.0, 100% Non-PRC — replacing Docling's default RapidOCR/PaddleOCR to satisfy regulated procurement rules)**. Where PyPDF silently returned **0 characters**, Docling + Tesseract 5 recovered **3,379 Traditional Chinese characters into 8 active Milvus chunks in 10.85 seconds** — preserving 會計師查核報告, 查核意見, and 關鍵查核事項 verbatim.

---

## 5. C4 — Nested NHIA Clinical Exclusions & Adjacent-Drug Bleed (第9節)

Healthcare compliance (健保給付規定) creates a completely different hazard from financial spreadsheets: **multiple high-cost cancer drugs packed tightly onto the exact same page**. Look closely at **Page 1 of real `nhia-sec9-1151123.pdf`** (第9節 抗癌瘤藥物, *Chapter 9: Antineoplastic Drugs*):

- **9.1.1. Exemestane:** Cannot be combined with tamoxifen or another aromatase inhibitor, and usage **must not exceed 3 years** (不得超過三年).
- **Adjacent 9.1.2. Anastrozole (five lines below):** Principle duration **not exceeding 5 years** (不超過五年為原則).
- **Adjacent 9.1.3. Letrozole (bottom of the same page):** Maximum daily dose **2.5mg**, usage **must not exceed 4 years** (不得超過四年).

![C4 Ground Truth real 250-DPI crop of NHIA Chapter 9 p.1 showing 9.1.1 Exemestane exclusion and 3-year limit in green and red vs neighboring 9.1.2 Anastrozole 5-year and 9.1.3 Letrozole 2.5mg 4-year trap clauses in orange](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/pdf-c4-nhia-exemestane.png)

_Figure 4: Real 250-DPI crop of `nhia-sec9-1151123.pdf` p.1 — illustrating how naive fixed-character chunking bleeds 9.1.2's **5-year** cap and 9.1.3's **4-year** cap directly into 9.1.1 Exemestane's **3-year** statutory rule._

Without RAG, our local 8 GB GPU generator (Llama-3.2-3B-Instruct) fabricated a nonexistent contraindication (*"cannot be combined with Methoxyflurane"*). With our clause-aware NHIA chunker splitting strictly on statutory boundaries (`^(9\.\d+(?:\.\d+)?)\.` for Chapter 9, generalized to `^\d+\.\d+(?:\.\d+)?\.` across all NHIA chapters in production), tagging `clause_id` in Milvus, and keeping sub-clauses (1) and (2) atomic inside their parent drug, Llama-3.2-3B returned the exact verbatim law for 9.1.1 Exemestane with zero bleed from neighboring drugs.

---

## 6. C7 (The Crown Jewel) — Borderless 2-Col NHIA Amendments (bbox.l < 48%) & Live Superseding

This final document-engineering hurdle is the one no out-of-the-box cloud or open-source RAG pipeline handles automatically. On **December 11, 2026**, Taiwan's NHIA issued official bulletin **健保審字第1150058724號** updating **Clause 9.67. Ponatinib (Iclusig)** effective **116/01/01 (Jan 1, 2027)** — expanding reimbursement to newly diagnosed Ph+ ALL *(Philadelphia chromosome-positive acute lymphoblastic leukemia)* adult patients combined with chemotherapy alongside a drug-price table (`BC27269100` 15 mg: NT$1,674 -> NT$1,215).

The official amendment PDF (`nhia-amend-967-v2-1160101.pdf`) prints a **two-column side-by-side comparison table (修訂對照表)** — **Revised Rules (修訂後給付規定)** on the left and **Original Repealed Rules (原給付規定)** on the right. Because NHIA bulletins often insert Chinese kerning spaces (修 訂 後) and omit inner grid borders, even TableFormer sometimes sees free-floating text columns (`doc.tables == []`). If both columns enter the vector database together, doctors get contradictory rules on the exact same drug!

![C7 Ground Truth real 250-DPI Left-Right crop of NHIA 9.67 Ponatinib amendment showing bold crimson dashed vertical spatial cut at x=48 percent keeping Col 0 Active 116/01/01 and dropping Col 1 Legacy on the left plus Drug Price Table locking Row 1 BC27269100 15mg 1,674 to 1,215 on the right](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/pdf-c7-nhia-967-spatial-cut.png?v=2)

_Figure 5: Real 250-DPI Left-Right ground-truth proof for **C7** — **Left:** Bold crimson dashed cut at x = 48% (Docling `prov[0].bbox.l < 0.48 * page_w`) keeps **Col 0 (修訂後給付規定, Green)** while physically discarding **Col 1 (原給付規定, Red X)**. **Right:** Row 1 price lock (`BC27269100` 15 mg: NT$1,674 -> NT$1,215) cleanly separated from Row 2 (45 mg: NT$4,941 -> NT$3,280)._

Our deterministic fix leverages a quiet superpower inside Docling: **every extracted text element carries exact PDF page coordinates (`item.prov[0].bbox.l` in points)**. When an NHIA amendment table is detected and lacks inner borders, we drop every text element whose left edge starts past 48% of page width — giving a 2% safety margin left of the center divider *(and in production, we recommend deriving the cut dynamically from the 原給付規定 header cell's `bbox.l` whenever present, falling back to `0.48 * page_w`)*.

Finally, instead of deleting outdated regulations (which breaks medical-legal audit trails), Stage 3 performs a **clause-level soft-supersede** in Milvus 2.5 — flipping only the two outdated 9.67 chunks inside the 109-page base PDF to `status="superseded"` while leaving the other 316 chunks `[ACTIVE]`:

```python
# Simplified excerpt from 10-compile-kfp-pipeline.py
# Pure-ASCII \uXXXX escapes for "修訂後" (revised) & "原給付" (original) so KFP v2 source stays valid in RHOAI's latin1 MariaDB
is_amend = ("\u4fee\u8a02\u5f8c" in no_ws and "\u539f\u7d66\u4ed8" in no_ws)

if is_amend and not kept_table_col0:
    kept_lines = []
    for item, _ in doc.iterate_items():
        if getattr(item, "prov", None) and (getattr(item, "text", "") or "").strip():
            pno = item.prov[0].page_no
            pw = doc.pages[pno].size.width
            if item.prov[0].bbox.l < pw * 0.48:  # Keep Left Col (Revised); drop Right Col (Legacy)
                kept_lines.append(item.text.strip())

if domain_profile == "nhia" and clause_id != "GENERAL":
    old_rows = client.query(
        col, filter=f'domain == "nhia" and clause_id == "{clause_id}" and status == "active"'
    )
    # Mark old_rows status="superseded", then upsert new 116/01/01 rows!
```

*(Production note: because Milvus updates are not multi-row ACID transactions — and NHIA bulletins often publish weeks ahead of their statutory effective date — production pipelines should **upsert the new rows first** with deterministic primary keys before marking old rows superseded, and pair `status == "active"` with an **`effective_date <= query_date`** filter so pre-published rules activate precisely on `116/01/01`.)*

Dropping `nhia-amend-967-v2-1160101.pdf` into S3 produced this exact live Milvus verification:

![Live WSL2 terminal output showing Milvus 2.5 taiwan_sovereign_rag with nhia-sec9-1151123 having 316 ACTIVE and 2 SUPERSEDED chunks, nhia-amend-967-v2-1160101 ACTIVE 116/01/01, C7 Docling Col 0 only diff vs PyPDF soup, and C3 PyPDF 0 chars vs Docling Tesseract chi_tra recovery](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/04-milvus-delta-and-docling-diff.png)

_Figure 6: Live bare-metal terminal proof — Milvus 2.5 (1,970 total chunks across our 293 PDF pages plus 617 Taiwan Ministry of Justice statutory articles evaluated in Part 3) cleanly flipped the 2 legacy 9.67 chunks inside the 109-page base PDF to **`[SUPERSEDED]`** while leaving 316 chunks `[ACTIVE]`, with zero 原給付規定 contamination and full Tesseract 5 CPA OCR recovery._

> 💡 **Key Takeaway:** Using PDF bounding-box geometry (`bbox.l < 48%`) alongside clause-level `status="superseded"` metadata let us ingest live regulatory amendments safely without losing historical auditability.

---

## What's Next & Join the Conversation

With Plane 1 turning 293 hostile Taiwan PDF pages into clean, version-governed UTF-8 chunks inside Milvus 2.5, **[Part 3 (Post #06)](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4)** puts **Plane 2** to the test — proving 40% -> 90% Recall@3, Naive 12/12 HTTP 400 vs. Hero 83.3%, 4.80× vLLM prefix caching, and our honest Taiwan **TMMLU+** *(Traditional Chinese legal/academic benchmark)* Context-Poisoning discovery.

What is the trickiest real-world PDF layout your team has had to parse for RAG — multi-column regulatory amendments, multi-page landscape financial tables, or scanned stamps? Drop your war stories in the comments.

**Series Navigation:** **[<- Previous: Post #04 — Sovereign zh-TW RAG Platform](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k)** · *Part 05 (You are here)* · **[Next: Post #06 — Milvus ICU, 8 GB GPU, & Closing TMMLU+ ->](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4)**

### Reproducible Code & Manifests
All declarative manifests, KFP v2 Docling/Tesseract ingestion pipelines, and `bbox.l < 48%` delta scripts live in **[`manifests/lab-a3/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a3)**.
