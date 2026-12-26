---
title: "Taming Real Taiwan PDFs for Sovereign RAG: Docling TableFormer, 0-Byte CPA OCR, & NHIA Clause Superseding"
published: true
description: "Zero pre-slicing across 292 untouched Taiwan FSC & NHIA PDF pages plus 1 synthetic 200-DPI 0-byte CPA scan (3.55% CER): 10-challenge map, 250-DPI proofs, and spatial NHIA clause superseding."
tags: openshift, ai, rag, python
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/05-cover.png?v=2
---

Most RAG tutorials look effortless because the author hand-extracts two clean paragraphs before indexing. Real Taiwan corporate filings and healthcare reimbursement bulletins are far less forgiving, mixing double-page spreads, 0-byte scanned audit reports, and borderless two-column amendment tables that silently poison LLMs with repealed rules.

Rather than pre-slicing toy pages, we dropped **292 untouched public pages** of real Taiwan filings plus **1 synthetic 200-DPI 0-byte scanned CPA page** (293 pages total) straight into our on-premises `platform: none` **Red Hat OpenShift AI (RHOAI) 3.5.6** pipeline. Five annotated 250-DPI proofs below show how layout-aware parsing, OCR triage, and spatial cutting trimmed table chunk bloat by **54.6%**, recovered the 0-byte CPA scan at **3.55% whitespace-normalized Character Error Rate (CER)**, and exercised immediate clause-level soft-superseding on **2 legacy chunks** out of 318.

*(Part 05 of our ["Showroom to Bare Metal"](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) series and Part 2 of our 3-part Sovereign RAG deep dive — written to stand completely on its own.)*

---

## 1. Zero Pre-Slicing: Mapping All 10 Taiwan RAG Challenges (C1–C10)

When a financial analyst asks for a subsidiary's operating cost under Taiwan's Financial Supervisory Commission (**FSC**, 金管會) filings, or an oncologist checks whether a NT$100K/month cancer drug is reimbursed under Taiwan's **National Health Insurance Administration (NHIA)** *(健保署)* rules, a single scrambled table row or repealed amendment turns a slick AI demo into a compliance liability.

To test our ingestion plane honestly without manual hand-cleanup, we dropped **292 untouched public Taiwan PDF pages** — including double-page financial spreads and live cancer-drug amendment bulletins — plus **1 synthetic 200-DPI 0-byte rasterized Certified Public Accountant (CPA) audit page** (293 pages total) straight into object storage and tracked every breakdown end-to-end.

> **Testbed & Context at a Glance**
> - **Hardware & Lab Scope:** One ~$3K Minisforum MS-01 running Single Node OpenShift (SNO) 4.20 inside Free ESXi 8 (Intel i9-13900HK, 8 vCPU cap, 52 GB RAM, 1× 8 GB / 50 W NVIDIA RTX A1000) — chosen strictly as a compact proving ground to validate the same declarative ingestion pipeline and VRAM discipline deployed on enterprise L40S, H100, and H200 clusters.
> - **Non-PRC Model Weights & OCR Stack:** Built on the **Non-PRC-weight** *(excluding PRC-origin OCR and weights such as PaddleOCR and Qwen)* **KFP v2** *(Kubeflow Pipelines v2)* and **Milvus 2.5.27** plane from [Part 1 (Post #04)](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k), pairing Docling 2.x (IBM-trained `TableFormer` and `docling-layout-heron` layout checkpoint, MIT; per `arXiv:2509.11720`, `heron`'s `RT-DETRv2` architecture and pre-trained ResNet-vd ImageNet backbone initialization trace to Baidu/PekingU — see Post #04 §4 Model-BOM note), Tesseract 5 OCR (Apache 2.0), IBM Granite 278M embeddings (Apache 2.0), and local Llama-3.2-3B-Instruct.
> - **Public Corpus (292 Untouched Pages + 1 Synthetic 0-Byte Scan):** TSMC (ticker 2330, 92 pages), Cathay Financial Holding Company (FHC, ticker 2882, 82 pages plus our 1-page 200-DPI rasterized 0-byte CPA scan of p.48), and NHIA Chapter 9 (第9節 抗癌瘤藥物, 109 pages plus 9 pages of Dec 2026 live amendment bulletins).

Working from raw PDFs through live queries revealed **10 distinct enterprise hurdles (C1–C10)** across two architectural planes. **Plane 1 (Offline Ingestion)** parses, chunks, and indexes raw documents whenever filings arrive, while **Plane 2 (Online Retrieval & Inference)** searches and answers live queries within strict latency and VRAM budgets.

Below, this two-plane map separates our **five ingestion-led document challenges (C1–C4 and C7, with C2's companion lookup completed in Plane 2)** from **Plane 2's retrieval and GPU physics (C5–C6 and C8–C10)** covered in [Part 3 (Post #06)](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4):

![Two-Plane Map of All 10 Taiwan Enterprise RAG Challenges splitting Plane 1 Offline Ingestion C1-C4 and C7 in Post 05 from Plane 2 Online Retrieval and GPU Physics C5-C6 and C8-C10 in Post 06](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/00-taiwan-pdf-10challenges-map.png?v=3)

_Figure 1: Visual map of all 10 real-world Taiwan RAG hurdles across our 293-page corpus (292 untouched public pages + 1 synthetic 0-byte CPA scan) — isolating Plane 1 ingestion challenges (**C1–C4, C7**, covered in this post) from Plane 2 retrieval and GPU physics (**C5–C6, C8–C10**, benchmarked in Part 3)._

| ID | Taiwan Enterprise RAG Challenge | Primary Plane | Exact Technique Used | Where Covered |
| :-: | :--- | :---: | :--- | :---: |
| **C1** | **Multi-Header & Double-Page FSC Financial Spreads** | Plane 1 | Docling 2.x TableFormer + `compact_md()` (54.6% fewer chunks) | **Part 2 (§2)** |
| **C2** | **ROC** *(Republic of China)* **Years (民國114年), Accounting Parentheses (2,969,734), & Detached Units (單位：新台幣仟元)** | Plane 1 + 2 | Static FSC unit header + 6-field zh-TW metadata + Same-Page Companion (< 3 ms) | **Part 2 (§3) & Part 3** |
| **C3** | **0-Byte Scanned CPA Audit Reports (會計師查核報告)** | Plane 1 | `download_and_triage` (`len(txt) < 40`, `scan_ratio >= 0.5`) -> Docling + Tesseract 5 (`chi_tra+eng`) | **Part 2 (§4)** |
| **C4** | **Deeply Nested NHIA Clinical Rules & Adjacent-Drug Bleed** | Plane 1 | Clause-aware NHIA regex (`^(9\.\d+(?:\.\d+)?)\.`) + contextual `clause_id` header | **Part 2 (§5)** |
| **C5** | **CJK Word Segmentation & Exact Codes (41000, BC27269100, 9.67)** | Plane 2 | Milvus 2.5 native Unicode ICU BM25 + IBM Granite 278M Dense + `RRFRanker` | **Part 3 (Post #06)** |
| **C6** | **Cross-Entity & Subsidiary Leakage (2330 vs. 2882 / 越南國泰)** | Plane 2 | Strict Milvus scalar filter (`status == "active" and company_code == "..."`) + mMARCO | **Part 3 (Post #06)** |
| **C7** | **Borderless 2-Col NHIA 修訂對照表 & Partial Clause Superseding** | Plane 1 | **Docling spatial `bbox.l < 0.48 * pg_w` cut** + Milvus `status="superseded"` + Price Row Lock | **Part 2 (§6)** |
| **C8** | **Out-of-Scope Hallucination & Unfunded Prompt Burn** | Plane 2 | mMARCO Cross-Encoder confidence gate (`top_score < 2.5` -> abstain, 0 GPU tokens) | **Part 3 (Post #06)** |
| **C9** | **8 GB VRAM 2,048-Token Crash & Latency Waterfall** | Plane 2 | Precision top-3 (1,411.5 avg tok) + vLLM `--enable-prefix-caching` (4.80× TTFT) + 59.7% CPU rerank cut | **Part 3 (Post #06)** |
| **C10** | **10-Digit Multi-Row Financial Arithmetic (3B Boundary)** | Plane 2 (→ Agentic Tool) | Honest boundary (3B 58.73% vs. exact 58.66%, +7 bps) -> deterministic MCP tool in [Post #08](https://dev.to/michlin0825/debugging-silent-http-200-failures-in-enterprise-ai-agents-mlflow-314-tracing-langgraph-mcp-4pmp) | **Part 3 (Post #06)** |

*(Quick glossary for the Part 3 Plane 2 terms previewed above: **ICU** = Unicode CJK word tokenizer; **BM25** = lexical keyword search; **RRFRanker** = Reciprocal Rank Fusion combiner; **mMARCO** = Cross-Encoder reranker; **TTFT** = Time-to-First-Token; **bps** = basis points; **MCP** = Model Context Protocol.)*

---

## 2. C1 — Double-Page FSC Financial Spreads (TSMC 2330)

Opening `tsmc-2330-2025-annual.pdf` to **PDF Page 65** (printed book spread pp. 126–127) explains immediately why naive PDF parsers corrupt financial RAG. TSMC prints **two complete 5-column income statements side-by-side on one wide landscape page**: Consolidated (台積公司及子公司財務報表) on the left and Standalone (台積公司財務報表) on the right, each topped by a tiny 單位：新台幣仟元 (*Unit: NT$ Thousands*) caption.

![C1 Ground Truth real 250-DPI crop of TSMC 2025 Annual Report p.65 showing side-by-side Consolidated 3,809,054,272 and Standalone 3,784,388,760 tables with red, green, and orange callout boxes](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/pdf-c1-tsmc-spread.png?v=2)

_Figure 2: Real 250-DPI crop of `tsmc-2330-2025-annual.pdf` p.65 — Red Box = Consolidated Net Revenue (3,809,054,272, +32%), Green Box = Standalone Net Revenue (3,784,388,760, +31%) & Cost of Goods Sold (COGS, 1,564,313,067), Amber Boxes = detached 單位：新台幣仟元 headers, Blue Dashed Line = double-page spread seam._

Traditional stream-order parsers like PyPDF scan horizontally across the entire page width, interleaving Left Row 1 (3,809,054,272) straight into Right Row 1 (3,784,388,760) as a scrambled line of digits.

**Docling's TableFormer** *(IBM and Red Hat's open-source table-structure recognition model)* detects the two disjoint table bounding boxes first and reconstructs each grid's rows and columns independently into Markdown pipes. To balance CPU throughput on long annual reports, `10-compile-kfp-pipeline.py` switches to `TableFormerMode.FAST` above 20 pages while reserving `TableFormerMode.ACCURATE` for compact filings and bulletins.

Passing TableFormer's Markdown through our 4-line `compact_md()` whitespace normalizer then collapses ~480,000 pretty-printed alignment spaces, cutting TSMC's 92-page index from **1,412 to 641 clean chunks (54.6% fewer chunks)** with 100% intact column alignment.

---

## 3. C2 — ROC Years, Accounting Parentheses, & Detached Units (Cathay 2882)

Taiwan corporate statements stack four subtle layout traps inside the same financial tables, all visible in our 250-DPI crops of **Cathay FHC (`cathay-2882-2025-annual.pdf`) Pages 51 and 59**:

1. **ROC Calendar Years (民國114年度 = 2025, 113年度 = 2024):** Real analyst queries freely mix ROC and Western years.
2. **Wide-Spaced Accounting Parentheses:** On p.59 (*Cathay Life Vietnam*, 越南國泰人壽), negative costs appear as `(   2,969,734 )` with internal padding rather than `-2,969,734`.
3. **Detached Unit Captions & Red Corporate Chop Seals (印鑑):** On p.51, 單位：新台幣仟元，惟每股盈餘為元 floats in the upper-right margin outside the table grid, while three official red chop seals sit below.
4. **Detached Statement & Subsidiary Headings (Our Initial Miss):** On p.51 and p.59, Docling emitted standalone statement headings (such as 越南國泰人壽保險有限公司 簡明綜合損益表) separately from the numeric tables below, causing our initial benchmark run to rank the heading #1 and miss the numbers entirely.

![C2 Ground Truth multi-region real 250-DPI crop of Cathay FHC 2882 p.51 showing Code 41000 337,809,583 plus red corporate chop seals and p.59 showing detached Vietnam Cathay Life heading, unit caption, and accounting parentheses (2,969,734)](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/pdf-c2-cathay-tables-seals.png?v=2)

_Figure 3: Multi-region 250-DPI crop of `cathay-2882-2025-annual.pdf` pp. 51 & 59 — isolating Code 41000 (NT$337,809,583 thousand), detached 單位：新台幣仟元 (Amber), detached subsidiary heading (Blue), accounting parentheses ( 2,969,734 ), and official red corporate chop seals (印鑑)._

Solving this cleanly took a matched **Ingestion + Retrieval pair**. During ingestion (Plane 1), `10-compile-kfp-pipeline.py` stamps every FSC TableFormer table chunk with a 6-field zh-TW metadata header, a sequential table `clause_id` (`2882-T1`, `2882-T2`, ...), and Taiwan FSC's static default currency annotation (`單位:新台幣仟元(若未另註)`):

```text
[領域:FSC | 對象:2882 | 條次:2882-T1 | 年度/生效日:114/12/31 | 來源:cathay-2882-2025-annual.pdf p.51 | 表格#1(TableFormer) 單位:新台幣仟元(若未另註)]
```

*(Lab-vs.-production note: stamping the standard Taiwan FSC default unit works cleanly across NT$-thousand statements, while production pipelines handling multi-currency subsidiaries or mixed per-share tables should override that default with a per-page unit-extraction regex.)*

Rather than blindly merging headings and full multi-row tables into oversized chunks (which would overflow both our 384-token embedder and 2,048-token 8 GB GPU budget), our Plane 2 retrieval layer runs a < 3 ms **Same-Page Companion Lookup** (`source_file` + `page_num`). That lookup stitches sibling table chunks back onto heading hits selectively, turning our Cathay p.51 Code 41000 query (FSC-05) from an initial miss straight into verbatim **新台幣337,809,583仟元**. Meanwhile, Cathay Life Vietnam on p.59 (FSC-06) exposed a 1-page printed-vs.-PDF offset outside same-page scope — a real residual miss we track transparently in Part 3 (Post #06) and close with a bounded 2-hop lookup in [Post #08](https://dev.to/michlin0825/debugging-silent-http-200-failures-in-enterprise-ai-agents-mlflow-314-tracing-langgraph-mcp-4pmp).

---

## 4. C3 — 0-Byte Scanned CPA Audit Reports (會計師查核報告)

In Taiwan financial filings and bank credit packages, stamped **CPA Audit Reports (會計師查核報告)** are routinely embedded as flat raster scans inside otherwise digital PDFs. To test this honestly, we rasterized Cathay FHC p.48 at 200 DPI (0 embedded text bytes) and uploaded `fsc/cathay-2882-cpa-scanned-ocr.pdf` straight to S3.

![C3 Ground Truth real 250-DPI crop of Cathay FHC 2882 p.48 CPA Audit Report showing Audit Title, CPA Opinion, and Key Audit Matters with PyPDF 0 chars vs Docling plus Tesseract 5 chi_tra 3,379 chars verdict](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/pdf-c3-cathay-cpa-ocr.png)

_Figure 4: Real 250-DPI crop of `cathay-2882-cpa-scanned-ocr.pdf` (p.48 CPA Audit Report) — Red = Audit Title, Green = CPA Opinion, Blue = Key Audit Matters (關鍵查核事項)._

Running full-page OCR blindly across all 293 pages would waste 5× CPU unnecessarily. Instead, our Stage 1 triage step (`download_and_triage`) measures each page's embedded character count in under a second and appends any page with `len(txt) < 40` to `scan_pages`. Checking `< 40` rather than `== 0` is deliberate: many corporate scans still contain a 10–25 character digital header or footer that fools an `== 0` check.

Stage 2 (`docling_parse_normalize`) then computes `scan_ratio = len(scan_pages) / n_pages` and activates `TesseractCliOcrOptions(lang=["chi_tra", "eng"], force_full_page_ocr=True)` whenever `scan_ratio >= 0.5`. That document-level gate prevents a single blank section divider inside a 92-page digital annual report from triggering full-document OCR, while immediately routing our 1-page synthetic CPA scan (`scan_ratio = 1.0`) through **Tesseract 5 (`chi_tra+eng`, Apache 2.0, Non-PRC OCR engine)** — replacing Docling's default RapidOCR/PaddleOCR to satisfy regulated procurement rules.

*(Lab-vs.-production note: for production pipelines ingesting mixed PDFs where 2–3 scanned CPA pages sit inside an 80-page digital report, we recommend splitting out and OCRing only the flagged `scan_pages` subset per page rather than gating the entire PDF on `scan_ratio >= 0.5`.)*

Because we synthesized `cathay-2882-cpa-scanned-ocr.pdf` directly from digital p.48 (`1,916` non-whitespace ground-truth chars via `pdftotext`, `1,997` raw), we measured exact OCR quality directly against the original text: Tesseract 5 (`chi_tra+eng`) recovered **`1,909` non-whitespace chars** (`1,968` raw) with a **Character Error Rate (CER) of `3.55%`** whitespace-normalized (`68 / 1,916` Levenshtein edits; `4.76%` raw including whitespace) — producing **8 active Milvus chunks totaling 3,379 raw indexed characters** (reflecting Docling's inter-CJK word-box spacing plus our 6-field metadata headers) in 10.85 seconds where PyPDF returned 0 characters, while preserving 會計師查核報告, 查核意見, and 關鍵查核事項.

---

## 5. C4 — Nested NHIA Clinical Exclusions & Adjacent-Drug Bleed (第9節)

Healthcare compliance (健保給付規定) creates a completely different hazard from financial spreadsheets: **multiple high-cost cancer drugs packed tightly onto the exact same page**. Look closely at **Page 1 of real `nhia-sec9-1151123.pdf`** (第9節 抗癌瘤藥物, *Chapter 9: Antineoplastic Drugs*):

- **9.1.1. Exemestane:** Cannot be combined with tamoxifen or another aromatase inhibitor, and usage **must not exceed 3 years** (不得超過三年).
- **Adjacent 9.1.2. Anastrozole (five lines below):** Principle duration **not exceeding 5 years** (不超過五年為原則).
- **Adjacent 9.1.3. Letrozole (bottom of the same page):** Maximum daily dose **2.5 mg**, usage **must not exceed 4 years** (不得超過四年).

![C4 Ground Truth real 250-DPI crop of NHIA Chapter 9 p.1 showing 9.1.1 Exemestane exclusion and 3-year limit in green and red vs neighboring 9.1.2 Anastrozole 5-year and 9.1.3 Letrozole 2.5mg 4-year trap clauses in orange](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/pdf-c4-nhia-exemestane.png)

_Figure 5: Real 250-DPI crop of `nhia-sec9-1151123.pdf` p.1 — illustrating how naive fixed-character chunking bleeds 9.1.2's **5-year** cap and 9.1.3's **4-year** cap directly into 9.1.1 Exemestane's **3-year** statutory rule._

Without RAG, our local 8 GB GPU generator (Llama-3.2-3B-Instruct) fabricated a nonexistent contraindication (*"cannot be combined with Methoxyflurane"*).

To keep neighboring drugs isolated, our NHIA chunker splits strictly on statutory clause headings (`^(9\.\d+(?:\.\d+)?)\.` for Chapter 9, generalized to `^\d+\.\d+(?:\.\d+)?\.` across all NHIA chapters in production) and groups page text by `(pg, cur_clause, cur_sec)`. Because sub-clauses (1) and (2) never reset `cur_clause`, they remain bound to their parent drug's `clause_id` in Milvus — and if a long drug rule exceeds the 750-character chunk ceiling, every continuation chunk repeats that exact parent header. With that boundary in place, Llama-3.2-3B returned the verbatim statutory rule for 9.1.1 Exemestane with zero bleed from neighboring drugs.

---

## 6. C7 (The Crown Jewel) — Borderless 2-Col NHIA Amendments (bbox.l < 48%) & Live Superseding

This final document-engineering hurdle is the one no out-of-the-box cloud or open-source RAG pipeline handles automatically. On **December 11, 2026**, Taiwan's NHIA issued official bulletin **健保審字第1150058724號** updating **Clause 9.67 Ponatinib (Iclusig)** effective **116/01/01 (Jan 1, 2027)**. The amendment expanded reimbursement to newly diagnosed **Ph+ ALL** *(Philadelphia chromosome-positive acute lymphoblastic leukemia)* adult patients combined with chemotherapy, paired with a price-change table (BC27269100 15 mg: NT$1,674 -> NT$1,215).

The official amendment PDF (`nhia-amend-967-v2-1160101.pdf`) prints a **two-column side-by-side comparison table (修訂對照表)**: **Revised Rules (修訂後給付規定)** on the left and **Original Repealed Rules (原給付規定)** on the right. Because NHIA bulletins often insert Chinese kerning spaces (修 訂 後) and omit inner grid borders, even TableFormer sometimes sees free-floating text columns (`doc.tables == []`). Indexing both columns together hands clinicians contradictory rules for the exact same drug.

![C7 Ground Truth real 250-DPI Left-Right crop of NHIA 9.67 Ponatinib amendment showing bold crimson dashed vertical spatial cut at x=48 percent keeping Col 0 Active 116/01/01 and dropping Col 1 Legacy on the left plus Drug Price Table locking Row 1 BC27269100 15mg 1,674 to 1,215 on the right](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/pdf-c7-nhia-967-spatial-cut.png?v=3)

_Figure 6: Real 250-DPI Left-Right ground-truth proof for **C7** — **Left:** Bold crimson dashed cut at x = 48% (Docling `prov[0].bbox.l < 0.48 * pg_w`) keeps **Col 0 (修訂後給付規定, Green)** while physically discarding **Col 1 (原給付規定, Red X)**. **Right:** Row 1 price lock (BC27269100 15 mg: NT$1,674 -> NT$1,215) cleanly separated from Row 2 (45 mg: NT$4,941 -> NT$3,280)._

Our deterministic fix leverages a quiet superpower inside Docling: **every extracted text element carries exact PDF page coordinates (`item.prov[0].bbox.l` in points)**. When an NHIA amendment table lacks inner borders (`doc.tables == []`), we fall back to spatial coordinates and discard every element whose left edge starts past 48% of page width (`pg_w * 0.48`), leaving a 2% safety margin left of the center divider. In production, we recommend deriving that cut dynamically from the 原給付規定 header cell's `bbox.l` whenever present, falling back to `0.48 * pg_w`.

Finally, instead of permanently deleting outdated regulations (which breaks medical-legal audit trails), Stage 3 (`embed_milvus_delta_upsert`) performs a **clause-level soft-supersede** in Milvus 2.5. It flips only the two outdated 9.67 chunks inside the 109-page base PDF to `status="superseded"` while leaving the other 316 chunks active:

```python
# Condensed excerpt from manifests/lab-a3/10-compile-kfp-pipeline.py
# Pure-ASCII \uXXXX escapes keep KFP v2 component source valid inside RHOAI's latin1 MariaDB
md_ns = re.sub(r"\s+", "", full_md)
is_amendment = ("\u4fee\u8a02\u5f8c\u7d66\u4ed8\u898f\u5b9a" in md_ns and "\u539f\u7d66\u4ed8\u898f\u5b9a" in md_ns)

# Stage 2: Extract Col 0 from TableFormer tables, falling back to spatial bbox.l < 48% on borderless gazettes
if domain == "nhia" and is_amendment:
    active_col_lines = []
    for tbl in doc.tables:
        df = tbl.export_to_dataframe(doc=doc)
        if df.shape[1] >= 2:
            active_col_lines.append("\n".join(str(v).strip() for v in df.iloc[:, 0].tolist() if str(v).strip()))
    if not active_col_lines:
        for item, _lvl in doc.iterate_items():
            txt, prov = (getattr(item, "text", "") or "").strip(), getattr(item, "prov", None)
            if txt and prov:
                pg_no = prov[0].page_no
                pg_w = doc.pages[pg_no].size.width if pg_no in doc.pages else 595.0
                if prov[0].bbox.l < pg_w * 0.48:  # Keep Left Col (Revised); drop Right Col (Legacy)
                    active_col_lines.append(txt)

# Stage 3 (embed_milvus_delta_upsert): Soft-supersede prior active rows (auto_id=True -> delete + re-insert)
for cid in stats.get("supersede_clauses", []):
    old_rows = client.query(collection_name, filter=f'domain == "{domain}" and clause_id == "{cid}" and status == "active"', output_fields=["id", ...])
    if old_rows:
        client.delete(collection_name=collection_name, ids=[r["id"] for r in old_rows])
        client.insert(collection_name=collection_name, data=[{**{k: v for k, v in r.items() if k != "id"}, "status": "superseded"} for r in old_rows])
```

**Critical Production Staging Caveat (Dec 2026 vs. Effective Date 116/01/01):** Because our lab immediately marked the prior active rows `status="superseded"` upon uploading the Dec 11, 2026 bulletin, the Jan 1, 2027 (`116/01/01`) rule went active three weeks early and retired the clause still legally in force during December. Our lab proves the spatial cut and Milvus mutation mechanic — **not** production cutover timing. In live hospital deployments, pipelines must assign deterministic primary keys (avoiding `auto_id=True` delete-then-insert non-atomicity), **insert new rows first**, and pair `status == "active"` with an **`effective_date <= query_date`** filter so pre-published bulletins activate precisely on 116/01/01.

Dropping `nhia-amend-967-v2-1160101.pdf` into S3 produced this exact live Milvus verification:

![Live WSL2 terminal output showing Milvus 2.5 taiwan_sovereign_rag with nhia-sec9-1151123 having 316 ACTIVE and 2 SUPERSEDED chunks, nhia-amend-967-v2-1160101 ACTIVE 116/01/01, C7 Docling Col 0 only diff vs PyPDF soup, and C3 PyPDF 0 chars vs Docling Tesseract chi_tra recovery](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/04-milvus-delta-and-docling-diff.png)

_Figure 7: Live terminal proof — Milvus 2.5 (1,970 total chunks across our 293 PDF pages plus 617 Taiwan Ministry of Justice statutory articles evaluated in Part 3) immediately flipped the 2 legacy 9.67 chunks inside the 109-page base PDF to **SUPERSEDED** while leaving 316 chunks **ACTIVE** (demonstrating the immediate supersede mechanic; production requires the `effective_date <= query_date` staging filter above), with zero 原給付規定 contamination and Tesseract 5 CPA OCR recovery (3.55% CER)._

Two authentic details visible in Figure 7 are worth calling out directly: the 3 superseded rows under `nhia-amend-967-v2-1160101.pdf` come from an earlier pre-spatial-cut test pass cleanly retired by our final `bbox.l < 48%` run, and `nhia-price-967-v2-1160101.pdf` shows NHIA's `115/11/23` fallback metadata date because the tabular price sheet omits the prose `自 116 年 1 月 1 日生效` header while preserving `116/01/01` verbatim inside each extracted price row.

> **Key Takeaway:** Pairing PDF bounding-box geometry (`bbox.l < 48%`) with clause-level `status="superseded"` metadata lets regulated teams ingest live policy amendments safely without losing historical auditability.

---

## What's Next & Join the Conversation

With Plane 1 turning 292 untouched Taiwan PDF pages plus 1 synthetic 0-byte CPA scan into clean, version-governed UTF-8 chunks inside Milvus 2.5, **[Part 3 (Post #06)](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4)** puts **Plane 2** to the test — proving 40% -> 90% Recall@3, Naive 12/12 HTTP 400 vs. Hero 83.3%, 4.80× vLLM prefix caching, and our honest Taiwan **TMMLU+** *(Traditional Chinese legal/academic benchmark)* Context-Poisoning discovery.

What is the trickiest real-world PDF layout your team has had to parse for RAG — multi-column regulatory amendments, multi-page landscape financial tables, or scanned stamps? Drop your war stories in the comments.

**Series Navigation:** **[<- Previous: Post #04 — Sovereign zh-TW RAG Platform](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k)** · *Part 05 (You are here)* · **[Next: Post #06 — Retrieval Precision, Milvus ICU, & Closing TMMLU+ ->](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4)**

### Reproducible Code & Manifests
All declarative manifests, KFP v2 Docling/Tesseract ingestion pipelines, and `bbox.l < 48%` delta scripts live in **[`manifests/lab-a3/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a3)**.
