---
title: "Why Good Retrieval Isn't Enough: 3B vs. 120B RAG on OpenShift AI"
published: true
description: "Stratified 60-question Cathay Financial (2882) RAG benchmark on OpenShift AI 3.5.6: same chinese BM25 chunks (3.4 ms) caused 3B to invent 13 wrong figures vs 120B's 1 (p=0.00049), 7-stage Sent-Text Recall@3, and 8 GB GPU budget physics."
tags: openshift, ai, rag, benchmarks
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/06-cover.png?v=6
---

We gave two models the exact same retrieved pages from a bank's annual report. When a requested figure was missing or cut off mid-number, the large model flagged the gap and refused to answer. The small model filled in another subsidiary's revenue — and on one missing-detail trap, fabricated a 32.6% non-performing loan ratio that would signal bank insolvency.

A popular RAG assumption holds that once retrieval fetches the right chunk, even a tiny model can simply copy the answer out. Testing **60 pre-committed, difficulty-stratified questions** against Cathay Financial Holding (2882) on Red Hat OpenShift AI (RHOAI) 3.5.6 proved otherwise. Milvus's built-in Chinese BM25 matched a 1.15-second hybrid reranker at 336× lower latency (**3.4 ms**), yet on identical retrieved chunks a local 8 GB 3B model invented **13 wrong numbers** (15 confident wrong facts) versus **1** for a 120B model (**p = 0.00049**).

*(Part 06 of our ["Showroom to Bare Metal"](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) series and Part 3 of our 3-part Sovereign RAG deep dive — written to stand completely on its own.)*

---

## 1. The Query & Serving Pipeline on 8 GB VRAM

On a 200K-token cloud API, stuffing 10 loose PDF chunks into a prompt hides weak retrieval behind an inflated token bill. On an 8 GB on-premises GPU, there is zero slack: Llama-3.2-3B-Instruct and its KV cache (`--max-model-len=2048`) already consume 7,475 / 8,188 MiB, so sloppy chunking crashes immediately with HTTP 400.

Here in the Query & Serving Pipeline (building on the Ingestion Pipeline from [Part 04](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k) and [Part 05](https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402)), we put every retrieval hop on trial, wire the winning retriever directly into our 3B vs. 120B test, and measure where compact models hold up versus where reasoning capacity separates safe refusal from invented figures.

> **Testbed & Context at a Glance**
>
> - Hardware & Serving Stack: Minisforum MS-01 running Single Node OpenShift (SNO) 4.20 on ESXi 8 (8 vCPU, 52 GB RAM, 1× 8 GB / 50 W RTX A1000 passthrough) with RHOAI 3.5.6, Milvus 2.5.27, Granite 278M, CPU mMARCO reranker, vLLM v0.24.0 (Llama-3.2-3B-Instruct), and MLflow 3.14.0. This lab runs below Red Hat's 32 vCPU / 128 GiB SNO minimum; our external 120B arm calls NVIDIA Inference Microservices (NIM, `nvidia/nemotron-3.5-super-vl-120b-a12b`, 120B total / ~12B active MoE parameters) on identical chunks.
> - Workload: Cathay Financial Holding (2882) 2025 Annual Report (`cathay-2882-2025-annual.pdf`, 82 pages) plus its 1-page 200-DPI scanned Certified Public Accountant (CPA) audit report (`cathay-2882-cpa-scanned-ocr.pdf`, p.48). All 60 questions (48 real + 12 realistic traps) and uniform grading rules were pre-committed in `cathay_2882_eval_60.json` before running any query.

Taiwan banking teams routinely ask why we chose these components over alternatives like `BAAI/bge-m3`, Qwen, Elasticsearch, or Cohere. Every hop reflects explicit licensing, latency, and internal procurement trade-offs (separating internal enterprise supply-chain policies from statutory Financial Supervisory Commission [FSC] mandates):

| Pipeline Hop | Active Component | Alternatives & Why (Taiwan Enterprise + Support Context) |
| :--- | :--- | :--- |
| Keyword Search | Milvus 2.5 built-in `chinese` BM25 (3.4 ms) | Avoids dual-DB sync drift vs. Elasticsearch on 52 GB SNO; dictionary segmentation fixes default `standard` 0% recall on space-free Chinese. Milvus is Community/Self-Managed (SLA teams pair Zilliz or OpenSearch/pgvector). |
| Semantic Embedder | `ibm-granite/granite-embedding-278m-multilingual` (Apache 2.0, US) | Aligns with Taiwan enterprise internal policies preferring non-PRC open weights (over `BAAI/bge-m3`) while keeping drafts off SaaS APIs; runs offline on CPU with zero GPU VRAM tax. |
| Cross-Encoder Reranker | `mmarco-mMiniLMv2-L12-H384-v1` (Apache 2.0, EU) | Same non-PRC, offline posture (over `bge-reranker-v2-m3` or Cohere API); our 7-stage test measures directly when its ~1.14 s CPU cost earns its keep vs. fast BM25. |
| Generator LLM | Red Hat ModelCar Llama-3.2-3B (vLLM GA) vs. Nemotron 120B control | Same non-PRC posture + ModelCar fitting inside 8 GB VRAM; on enterprise L40S/H100 clusters, the same RHOAI ServingRuntime scales to 70B–120B on-premises for safe refusal without external APIs. |

Figure 1 maps the unified fast path we tested end to end across all 60 queries.

![Query and serving pipeline architecture on OpenShift AI 3.5.6 showing active 5-step path with scalar pre-filter, Milvus chinese BM25 at 3.4 ms, row-aware context cap, 8 GB vLLM 3B vs external 120B NIM refusal gate, stateful MLflow 3.14 audit ledger, and bypassed CPU mMARCO reranker](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/00b-plane2-rag-inference-architecture.png?v=9)

_Figure 1: Unified Query & Serving Pipeline on RHOAI 3.5.6 — scalar company pre-filter, Milvus `chinese` BM25 (3.4 ms), row-aware context cap, 3B vs. 120B refusal boundary, and MLflow 3.14 ledger._

---

## 2. Same Retrieved Pages, Different Failure Modes: Refusal vs. Guessing

Aggregate pass rates hide the failure mode that actually breaks regulated banking deployments: **how a model behaves when retrieved chunks are imperfect**. In real 82-page financial holding reports, top-3 chunks routinely place sibling subsidiaries side by side, omit a subsidiary title from a financial table, or land on a real page that discusses a topic without disclosing the requested ratio.

Inspecting verbatim 3B and 120B outputs on identical retrieved chunks across both our initial 20-question audit and our expanded 60-question run (`lab_a3_results.json`) surfaced four sharp failure classes:

1. **Mid-Number Truncation vs. Row-Aware Slicing (FSI-08, Cathay Century p.26):** In our initial run, slicing each chunk at 400 characters cut Cathay Century's NT$304.22億元 *(1 億元 = NT$0.1 billion)* total down to `"NT$3"`. Local 3B silently substituted Cathay Life's NT$7,364.2億元 from another chunk, while 120B spotted the cut (`僅顯示「NT$3」`) and refused (Figure 2, right). Switching to row-aware trimming (`trim_row_aware`, <= 520 chars) in our 60-question run cured FSI-08 — both 3B and 120B passed cleanly.
2. **Fabricated Banking Ratios on Missing-Detail Traps (HO-43, HO-44, HO-46):** When asked for Cathay United Bank's 2025 non-performing loan (NPL) ratio and bad-debt coverage — metrics *absent* from this summary report — `chinese` BM25 returned Cathay Life's p.14 revenue table. Local 3B repurposed Cathay Life's 54.6% retained-premium share as the bank's bad-debt coverage ratio and its 32.6% net investment income share as a **32.6% Bank NPL ratio** (Figure 2, left). On two other missing-detail traps, 3B invented a NT$1,000萬元 (NT$10M) salary for Chairman Tsai and a 12-month average employee bonus. On those exact same chunks, 120B refused cleanly on all three.
3. **Cross-Subsidiary Officer Mix-Ups (HO-18, Cathay Life vs. Cathay SITE):** Asking for Cathay Life's Chairman, Acting President, and CISO retrieved Cathay Life's p.13 table alongside Cathay SITE's p.33 table. Local 3B assigned Cathay SITE's CISO (張景裕) to Cathay Life. On the same chunks, 120B caught the mismatch verbatim — stating 張景裕 was Cathay SITE's CISO while Cathay Life's CISO was absent, and escalating to human review.
4. **The One Case Where 120B Failed Too (FSI-04, Unlabeled Table Chunk):** Across all 60 questions, 120B produced **1 wrong figure** (FSI-04). Docling indexed Cathay Century's p.26 revenue table as `表格#13(TableFormer)` without stamping the subsidiary name inside the table chunk, and `chinese` BM25 ranked p.26 above Cathay Life's p.14. Even a 120B model cannot disambiguate an unlabeled table ranked first — proving that ingestion-time header enrichment is just as critical as model scale.

![Real Cathay Financial 2025 Annual Report p.14 and p.26 tables side by side with verbatim 3B vs 120B outputs showing 3B repurposing 54.6 percent and 32.6 percent into a fabricated Bank NPL ratio on HO-44 while 120B refused, plus FSI-08 cured by row-aware trimming](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/08-cathay-pdf-vs-model-proof.png?v=3)

_Figure 2: Real Cathay 2882 tables (p.14 & p.26) beside verbatim outputs — showing 3B fabricating Bank NPL ratios on HO-44 vs. 120B clean refusal, and how row-aware trimming cured FSI-08._

> **Key Takeaway:** Retrieval brings candidate pages into the prompt, yet real annual reports return noisy or incomplete chunks. Reasoning capacity separates honest refusal from confident fabrication when a detail is missing.

---

## 3. Putting Every Retrieval Hop on Trial Across 48 Real Queries

A skeptical architect should challenge every extra component in a RAG chain: do semantic vectors and a 1.15-second CPU cross-encoder reranker actually earn their complexity over database-native Chinese BM25?

To test that without blind spots, we evaluated all 7 retrieval stages across all **48 real Cathay 2882 questions** under an identical scalar pre-filter (`status == "active" and domain == "fsc" and company_code == "2882"`). Crucially, we measured **Sent-Text Recall@3** strictly on the row-aware characters sent to the LLM (`trim_row_aware`, <= 520 chars, zero hidden 4th companion chunk) alongside full-chunk Recall@3 (`lab_a3_results.json`):

| Retrieval Stage (N = 48 Real Qs) | SentR@3 [95% CI] | FullR@3 | Sent MRR@3 / Latency |
| :--- | ---: | ---: | ---: |
| Standard BM25 (`standard` analyzer) | 0.0% [0.0, 7.4] | 0.0% | 0.000 / 2.7 ms |
| Dense Only (Granite 278M HNSW) | 39.6% [27.0, 53.7] | 41.7% | 0.267 / 5.4 ms |
| ICU Hybrid RRF (ICU BM25 + Dense) | 47.9% [34.5, 61.7] | 52.1% | 0.399 / 4.0 ms |
| ICU BM25 Only (`icu` analyzer) | 58.3% [44.3, 71.2] | 62.5% | 0.424 / 2.4 ms |
| ICU Hybrid + CPU mMARCO (top-8 -> top-3) | 60.4% [46.3, 73.0] | 66.7% | 0.524 / 1,148.0 ms |
| **Chinese BM25 Only (`chinese` analyzer)** | **60.4% [46.3, 73.0]** | **64.6%** | **0.486 / 3.4 ms** |
| Chinese Hybrid + CPU mMARCO (top-8 -> top-3) | 62.5% [48.4, 74.8] | 68.8% | 0.545 / 1,141.9 ms |

Walking each checkpoint in the chain shows what earned its keep and what did not:

- **Scalar Pre-Filter (0 ms):** Masks out repealed rules and other issuers before scoring starts, preventing cross-company pollution inside a shared collection.
- **Database Analyzer (`standard` -> `icu` -> `chinese`):** Milvus's default `standard` tokenizer scored 0.0% (0/48) on space-free Chinese. Switching one schema parameter to `chinese` BM25 hit **60.4% SentR@3 (64.6% Full) in 3.4 ms**, tying the 1,148 ms `icu_hybrid_rerank` pipeline (p = 1.0) at 338× lower latency.
- **Equal-Weight Hybrid RRF (12 lexical + 12 dense -> top-8):** Adding Granite dense vectors via unweighted RRF actually *hurt* pure lexical `icu_bm25` (58.3% down to 47.9%) because weaker vector matches diluted exact Chinese accounting terms.
- **CPU Cross-Encoder Reranker (mMARCO, top-8 -> top-3):** Adding Granite dense plus CPU mMARCO on top of `chinese` BM25 took 1,141.9 ms (336× slower) for just +1 net hit out of 48 (60.4% to 62.5%, p = 1.0), though Rank-1 ordering rose from 39.6% to 47.9%. Auditing the static `top_score < 2.5` abstention gate across all 60 queries exposed why we dropped it: it blocked 9/12 traps while **falsely blocking 7/48 (14.6%) valid banking questions** like terse tables HO-02 and HO-06.
- **Why overall recall settled near 60–62%:** Two factors drove the drop from our earlier 18-query slice. First, measuring strictly on sent text shaved 2.1–6.3 points off full-chunk recall across every stage. Second, our expanded 48-query suite pulled in condensed subsidiary financial statements (p.50–81) where Docling emitted table chunks without repeating the owning subsidiary name inside the table chunk itself.

Figure 3 plots all seven stages alongside the mMARCO gate audit.

![Symmetric 7-stage Milvus 2.5 retrieval comparison across 48 real Cathay 2882 queries showing Standard BM25 0%, Dense 39.6%, ICU Hybrid 47.9%, ICU BM25 58.3%, ICU Hybrid plus mMARCO 60.4% at 1148 ms, Chinese BM25 60.4% at 3.4 ms, and Chinese Hybrid plus mMARCO 62.5% at 1142 ms](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/07b-milvus-6stage-retrieval.png?v=3)

_Figure 3: Symmetric 7-stage retrieval comparison (N = 48 real queries, Sent-Text Recall@3) — `chinese` BM25 (3.4 ms) matched hybrid reranking at 336× lower latency, while `mMARCO < 2.5` falsely blocked 7/48 valid questions._

Because `chinese` BM25 matched hybrid reranking at 3.4 ms without the brittle 2.5 false-block penalty, we wired `chinese` BM25 (top-3, row-aware, zero-hit floor plus LLM refusal) directly into our 60-question model matrix so the retriever we recommend is the exact retriever both models used.

---

## 4. Stratified 60-Question Matrix: Where 3B Holds and Where It Invents

To keep the test free of post-hoc grading drift, we pre-committed 60 stratified Cathay 2882 questions (`cathay_2882_eval_60.json`: 10 Dev + 50 Held-Out) with uniform grading rules across all models (terse single-character "無" fails for every model; explicit auditable refusal wording is required).

We report three distinct banking metrics per arm: correct answers on the 48 real questions, correct refusals on the 12 traps (4 wrong-year, 4 missing-detail, 4 wrong-company), and hand-audited wrong numeric figures across all 60 queries (`lab_a3_results.json`):

| Evaluation Arm (N = 60 Stratified Qs) | Real (48) | Traps (12) | Total Pass / Wrong Figures |
| :--- | ---: | ---: | ---: |
| 3B Naive PyPDF top-10 | 0 / 48 | 0 / 12 | 0 / 60 (0.0% · 60/60 HTTP 400) |
| 3B No-RAG | 0 / 48 | 12 / 12 | 12 / 60 (20.0% · 3 auto-flagged) |
| 120B No-RAG | 2 / 48 | 12 / 12 | 14 / 60 (23.3% · 7 auto-flagged) |
| 3B Fair Naive PyPDF top-3 | 13 / 48 | 7 / 12 | 20 / 60 (33.3% · 23 auto-flagged) |
| 3B Chinese BM25 RAG (8 GB local) | 24 / 48 | 8 / 12 | 32 / 60 (53.3% · 13 wrong figs) |
| **120B Chinese BM25 RAG (same chunks)** | **27 / 48** | **12 / 12** | **39 / 60 (65.0% · 1 wrong fig)** |

Hand-auditing the automated wrong-figure flags (19 on 3B, 2 on 120B) confirmed 120B's HO-18 was an honest refusal naming Cathay SITE's CISO only to explain why Cathay Life's was absent. That leaves **1 true wrong figure** on 120B versus **13 wrong numeric figures** plus 2 executive swaps (15 confident wrong facts) on 3B.

With N = 60, every major statistical comparison cleared p < 0.05 under exact two-sided paired McNemar tests:
- **Refusal vs. Fabrication (p = 0.00049):** On identical chunks, 3B produced 13 wrong numeric figures versus 1 for 120B (12 vs. 0 discordant pairs; 15 vs. 1 confident wrong facts at p = 0.00012).
- **The Missing-Detail Trap Paradox:** Without RAG, 3B refused 12/12 traps (0/48 real). Adding RAG degraded 3B's trap safety to 8/12, baiting it into fabricating numbers on **3 of 4 missing-detail traps** whenever search landed on a related Cathay page. On those same pages, 120B held 12/12 (100%) trap refusal.
- **Grounded 3B vs. Ungrounded 120B (p = 0.00091):** A local 8 GB model with the right retrieved page beat an ungrounded 120B model (32/60 vs. 14/60; 24/48 vs. 2/48 on real questions), and beat fair Naive top-3 (32/60 vs. 20/60, p = 0.0290). On identical chunks, 120B led 3B by +11.7 points overall (39/60 vs. 32/60, p = 0.0654).

Figure 4 summarizes the full 60-question comparison and wrong-figure gap.

![Stratified 60-question Cathay Financial 2882 benchmark chart comparing all six arms showing 120B Chinese BM25 RAG at 65.0% with 1 wrong figure vs 3B Chinese BM25 RAG at 53.3% with 13 wrong figures at p=0.00049 and the missing-detail trap paradox](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/07a-scale-vs-retrieval-2x2-hero.png?v=4)

_Figure 4: Pre-committed 60-question Cathay 2882 benchmark (48 real + 12 traps) — `chinese` BM25 lifted both models cleanly, while 120B cut confident wrong numbers from 13 down to 1 (p = 0.00049)._

### Where 3B Is Viable vs. Where Reasoning Scale Matters

Breaking those 60 results down by question difficulty turns an aggregate percentage into a practical routing guide (3–15 questions per bucket show directional patterns, while full N = 60 anchors the statistical claims):

| Question Category (N = 60) | 3B RAG Pass (Wrong Figs) | 120B RAG Pass (Wrong Figs) | Operational Pattern |
| :--- | ---: | ---: | :--- |
| Normal text facts (Easy, 9) | 7 / 9 (0) | 8 / 9 (0) | 3B matches closely with zero fabrications |
| Single table figure (Easy, 15) | 6 / 15 (6) | 5 / 15 (0) | Unlabeled tables: 3B guessed; 120B refused (even on HO-07) |
| Two figures / parts (Med, 12) | 7 / 12 (2) | 8 / 12 (0) | 3B mixed holding vs. subsidiary lines (FSI-07, HO-12) |
| Similar subsidiary names (Hard, 9) | 4 / 9 (2 num / 4 fact) | 4 / 9 (1) | 3B swapped executives (HO-18/20); 120B tripped on unlabeled p.26 |
| Scanned CPA page (Hard, 3) | 0 / 3 (0) | 2 / 3 (0) | 3B dropped second half of two-part audit questions |
| **Missing-detail traps (Trap, 4)** | **1 / 4 (3)** | **4 / 4 (0)** | **3B invented 32.6% NPL, NT$10M salary, 12-mo bonus; 120B refused all 4** |
| Wrong-year / Wrong-co traps (8) | 7 / 8 (0) | 8 / 8 (0) | Both models handled obvious year/company mismatches cleanly |

Notice HO-07 in the single-table row (and HO-05 in two-figures): 120B refused cautiously because the retrieved chunk omitted explicit subsidiary attribution, whereas 3B guessed and happened to land on the right numbers. That precision-vs.-recall trade-off maps straight onto three real workloads inside the same bank:

| Banking Workload (Cathay 2882) | Optimize First | Recommended RAG Configuration |
| :--- | :--- | :--- |
| Statutory KPIs & Earnings Disclosure (EPS, subsidiary revenue, capital ratios) | **Precision** (safe refusal beats wrong numbers) | Scalar pre-filter + row-aware top-3 + refusal-safe 70B–120B model (or calibrated gate) + human review |
| Audit, Credit Risk, & Analyst Diligence (CPA footnotes, governance, ESG) | Recall (human analyst reads every citation) | Hybrid search + wider top-10 window on larger-context GPUs + looser gate + direct PDF page links |
| Internal Banker / RM Quick Lookup (branches, executive roster, plain-text facts) | Speed + Cost (sub-500 ms retrieval) | Native `chinese` BM25 (3.4 ms) + local 8 GB 3B–8B model + prefix caching on repeated queries |

> **Key Takeaway:** One RAG setting does not fit every banking workload. Compact 3B models handle plain-text lookups cheaply with zero fabrications, while high-stakes financial tables and missing-detail queries require refusal-safe scale.

---

## 5. 8 GB Context Budgets, Prefix Caching Scope, and Latency Reality

Running Llama-3.2-3B-Instruct on an 8 GB RTX A1000 (`06-llama32-vllm-prefix-cache.yaml`) leaves almost no VRAM slack. Our lab manifest sets `security.opendatahub.io/enable-auth: "false"` strictly because vLLM runs ClusterIP-only with zero external Route (production enables KServe auth or Gateway OIDC):

```yaml
# Excerpt from manifests/lab-a3/06-llama32-vllm-prefix-cache.yaml
      args:
        - --dtype=half
        - --max-model-len=2048
        - --gpu-memory-utilization=0.88
        - --enforce-eager
        - --enable-prefix-caching
```

Live `nvidia-smi` inside the vLLM v0.24.0 pod holds steady at 7,475 / 8,188 MiB at 57°C under a 50 W power cap (Figure 5).

![Live nvidia-smi output inside KServe Llama-3.2-3B pod showing NVIDIA RTX A1000 57C 50W using 7475MiB of 8188MiB VRAM with VLLM EngineCore](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/05-rtx-a1000-8gb-vllm-gpu.png?v=3)

_Figure 5: Live `nvidia-smi` inside `llama-32-3b-instruct` (vLLM v0.24.0) — 7,475 / 8,188 MiB VRAM steady at 57°C under a 50 W cap._

### Sizing Prompts Inside 2,048 Tokens

Remember that `--max-model-len=2048` caps input prompt tokens plus generated output tokens combined. Measuring Llama-3.2-3B's 128K tokenizer on live Cathay 2882 Traditional Chinese chunks gave 0.802–0.933 tokens per character (`lab_a3_results.json`), leaving roughly 1,600–1,800 zh-TW characters for retrieved context after system instructions and 200 output tokens (about 1,150–1,250 English words).

- Naive PyPDF top-10 (~7,000 zh-TW chars) blew past 2,048 tokens on 60/60 requests (HTTP 400).
- Row-aware `chinese` BM25 top-3 (`<= 520` chars/chunk) averaged 1,003 prompt tokens (range 396–1,428), achieving **0/60 overflows** while keeping every table row intact.

### Prefix Caching Scope & End-to-End Latency Breakdown

Two serving micro-benchmarks clarify where latency actually goes (Figure 6):
- **Controlled Prefix-Caching A/B (4.79× Warm TTFT — Shared Filings Only):** Across five questions sharing an identical 1,400-character system + filing prefix, toggling `--no-enable-prefix-caching` to `--enable-prefix-caching` cut warm Time-to-First-Token (TTFT) from **273.6 ms to 57.1 ms**. Single-turn RAG queries that retrieve *different* chunks share only ~106 characters of system prompt and will not see a 4.79× gain — prefix caching pays off on multi-turn analyst sessions or repeated queries over the same filing.
- **Isolated Rerank Cut (2.47×) & End-to-End Latency:** Trimming CPU mMARCO from top-15 × 1,000 chars to top-8 × 550 chars cut reranking from 2,821.7 ms to 1,141.6 ms at 88.9% companion-assisted Dev recall (that earlier micro-bench allowed a 4th adjacent-page chunk, unlike our strict 3-chunk SentR@3 test in Section 3). Switching to `chinese` BM25 drops pre-LLM retrieval to **3.4 ms** — well inside [Part 03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel)'s 500 ms TTFT SLA. Answered-only total LLM latency (prompt prefill plus decode across 60 queries) averaged 2,761.0 ms on local 8 GB 3B versus 763.1 ms on hosted 120B NIM.

![Controlled 5-pass vLLM prefix-caching A/B chart for Llama-3.2-3B on RTX A1000 8 GB showing warm TTFT dropping from 273.6 ms to 57.1 ms (4.79x faster) on a shared 1,400-char filing prefix, plus isolated 2.47x CPU rerank cut](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/07c-prefix-cache-ab-latency.png?v=3)

_Figure 6: Controlled 5-pass prefix-caching A/B on RTX A1000 8 GB (4.79× warm TTFT on shared filing context), paired with the isolated 2.47× CPU rerank reduction._

---

## 6. Live Audit Ledger in MLflow 3.14 and What Still Needs Guardrails

Figure 7 shows the live monochrome CLI scorecard exported straight from `lab_a3_results.json`, verifying all 7 retrieval stages, the mMARCO 2.5 gate audit, the 60-question 2×2 matrix, and the exact McNemar p-values in one terminal view.

![Live monochrome terminal scorecard printout of Cathay 2882 60-question stratified benchmark showing 7-stage Milvus Sent-Text Recall@3, mMARCO 2.5 gate audit, unified chinese_bm25 2x2 matrix with 13 vs 1 wrong figures, and exact McNemar p-values](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/09-plane2-live-scorecard-terminal.png?v=7)

_Figure 7: Live Cathay 2882 60-question scorecard (`lab_a3_results.json`) — verifying 7-stage Sent-Text Recall@3, mMARCO gate false blocks, 13 vs. 1 wrong figures, and paired McNemar statistics._

Every evaluation run is persisted inside OpenShift AI's managed MLflow 3.14 ledger (`cathay-2882-rag-evals`, Figure 8). All six current 60-question arms (`n60-*`) sit at the top with `sent_recall_at_3_pct` blank (`-`) on No-RAG baselines, while earlier 20-question runs remain visible underneath tagged `audit_status = superseded` rather than deleted.

![Live Red Hat OpenShift AI 3.5.6 MLflow 3.14 dashboard showing cathay-2882-rag-evals 60-question evaluation ledger with 120B Chinese BM25 RAG at 65 percent and 12 of 12 traps, 3B Chinese BM25 RAG at 53.3 percent and 8 of 12 traps, blank recall on No-RAG rows, and prior runs retained as superseded](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/03-mlflow-rag-evals.png?v=5)

_Figure 8: Live RHOAI 3.5.6 MLflow 3.14 audit ledger (`cathay_2882_60`) — separating `real_passed_48` and `trap_refused_12`, leaving recall blank on No-RAG rows, and preserving superseded runs._

Even with 120B reaching 65.0% (39/60) with 12/12 trap refusals and 1 wrong figure, single-pass RAG still stops short of regulated production on its own:
- Unlabeled table chunks (p.50–81) capped retrieval recall near 60–62% across every retriever and caused 120B's sole wrong figure (FSI-04).
- Raw RAG lacks input/output compliance screening for Taiwan Personal Data Protection Act (PDPA) Article 6 leaks — tackled in [Part 07](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7).
- Multi-page reconciliation and deterministic ratio arithmetic exceed single-pass generation — handed off to our bounded LangGraph + Model Context Protocol (MCP) agent in [Part 08](https://dev.to/michlin0825/debugging-silent-http-200-failures-in-enterprise-ai-agents-mlflow-314-tracing-langgraph-mcp-4pmp).

> **Key Takeaway:** Good retrieval is necessary, never sufficient. Production banking RAG pairs database-native tokenization and enriched table headers with refusal-safe models, boundary guardrails, and deterministic tool calling.

---

## 7. Production Support Posture & Guardrails

Every in-cluster online retrieval and serving component exercised here maps cleanly to the [Red Hat OpenShift AI 3.5 release notes](https://docs.redhat.com/en/documentation/red_hat_openshift_ai_self-managed/3.5/html/release_notes/index) support posture:

| In-Cluster Serving Component | RHOAI 3.5 Support Tier | Role in This Build |
| :--- | :--- | :--- |
| KServe RawDeployment & vLLM | GA | Serves Llama-3.2-3B-Instruct on 8 GB RTX A1000 with `--enable-prefix-caching` |
| MLflow 3.14 | Managed component (since 3.4) | Tracks 60-question pass rates, trap refusals, and `current` vs. `superseded` audit tags |
| Milvus 2.5.27 (Standalone) | Community / Self-Managed | Runs scalar pre-filtering, `chinese` / `icu` BM25, and Granite HNSW search |

Our external 120B NVIDIA NIM endpoint sits outside the cluster strictly as a parameter-scale control arm. Scaling these patterns onto enterprise clusters requires four production upgrades:

> **Production Guardrails Beyond This Benchmark**
>
> - Edge-Verified Tenant & ACL Pre-Filtering: Ingress Gateway + Authorino verifies the caller's OIDC JWT and passes trusted claims to the RAG orchestrator, which stamps ACL metadata at ingest and injects `tenant_id` and `array_contains_any(acl_groups, ...)` into Milvus before search runs (ahead of the MaaS Gateway), while keeping vLLM prefix-cache contexts tenant-scoped.
> - Ingestion-Time Table Header Enrichment: Inheriting each page's owning subsidiary or section heading into every Docling table chunk fixes the unlabeled p.50–81 table recall ceiling and prevents cross-subsidiary collisions like FSI-04.
> - Workload-Routed Model Scale & GPU Reranking: Route plain-text lookups through fast `chinese` BM25 (3.4 ms) and compact local models; route statutory financial KPIs and missing-detail queries to on-prem 70B–120B models (L40S/H100) or calibrated GPU rerankers.
> - Multi-Issuer Held-Out Regression Suites: Expanding beyond one issuer to 4–5 companies in a pre-committed suite validates cross-company generalization before promotion.

All three Sovereign RAG episodes are now complete: the ingestion control plane (Part 04), healthcare parsing and rule staging (Part 05), and query & serving physics (Part 06). Next, [Part 07](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7) tackles the Monday-morning security gate: stopping Taiwan PDPA Article 6 leaks at the model boundary with NVIDIA NeMo Guardrails.

In your own RAG evaluations, have you ever found that adding retrieved context actually caused a small model to hallucinate *more* on missing-detail questions than it did without RAG? Share what surprised you in the comments.

**Series Navigation:** **[<- Previous: Post #05 — Valid Markdown, Wrong Medicine](https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402)** · *Part 06 (You are here)* · **[Next: Post #07 — Stopping Taiwan PDPA Leaks with NeMo Guardrails ->](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7)**

### Full Retina Edition & Declarative Manifests
- **Full Retina Edition (GitHub Pages):** [Why Good Retrieval Isn't Enough: 3B vs. 120B RAG on OpenShift AI](https://michlin0825.github.io/showroom-to-bare-metal/track-a/06-milvus-icu-8gb-gpu-tmmlu-rag/)
- **Reproducible Code & Manifests:** All declarative manifests, the pre-committed 60-question Cathay 2882 suite, retrieval harnesses, and raw `lab_a3_results.json` answers live in **[`manifests/lab-a3/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a3)**.
