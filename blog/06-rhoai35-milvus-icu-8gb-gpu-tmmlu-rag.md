---
title: "When Search Misses, Small Models Invent: 3B vs. 120B RAG on OpenShift AI"
published: true
description: "Stratified 60-question Cathay Financial (2882) RAG benchmark on OpenShift AI 3.5.6: when chinese BM25 (3.5 ms) misses or hits traps, local 3B invented 13 wrong figures (15 vs 1 total, p=0.00012; 20 vs 2 facts, p=0.000008), while both models did well when the answer was sent."
tags: openshift, ai, rag, benchmarks
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/06-cover.png?v=7
---

We gave two models the exact same retrieved pages from a bank's annual report. When the answer sat inside the retrieved text, both models did reasonably well. When search missed or a requested detail was absent, the large model refused — while the small model invented another subsidiary's revenue, wrong executives, and a 32.6% non-performing loan ratio that would signal bank insolvency.

Testing **60 difficulty-stratified questions** against Cathay Financial Holding (2882) on Red Hat OpenShift AI (RHOAI) 3.5.6 exposed where compact models actually break in enterprise RAG. Milvus's built-in Chinese BM25 matched a 1.16-second hybrid reranker at 330× lower latency (**3.5 ms**). Across identical retrieved chunks, a local 8 GB 3B model produced **15 wrong figures** (20 wrong facts) versus **1 wrong figure** (2 wrong facts) for a 120B model (**p = 0.00012**). Thirteen of 3B's 15 wrong figures occurred when the answer was missing from the sent text.

*(Part 06 of our ["Showroom to Bare Metal"](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) series and Part 3 of our 3-part Sovereign RAG deep dive — written to stand completely on its own.)*

---

## 1. The Query & Serving Pipeline on 8 GB VRAM

On a 200K-token cloud API, stuffing 10 loose PDF chunks into a prompt hides weak retrieval behind a larger token bill. On an 8 GB on-premises GPU, there is zero slack: Llama-3.2-3B-Instruct and its KV cache (`--max-model-len=2048`) already occupy 7,475 / 8,188 MiB, so sloppy chunking crashes immediately with HTTP 400.

Here in the Query & Serving Pipeline (building on the Ingestion Pipeline from [Part 04](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k) and [Part 05](https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402)), we evaluate every retrieval hop symmetrically, wire the winning retriever directly into both models, and separate what happens when search succeeds versus when search misses. Every open weight in the stack (`granite-embedding-278m-multilingual`, `mmarco-mMiniLMv2`, Llama-3.2-3B, and Nemotron 120B) reflects common Taiwan banking internal supply-chain preferences for non-PRC weights and offline CPU/GPU execution (full component trade-offs sit in Section 7).

> **Testbed & Context at a Glance**
>
> - Hardware & Serving Stack: Minisforum MS-01 running Single Node OpenShift (SNO) 4.20 on ESXi 8 (8 vCPU, 52 GB RAM, 1× 8 GB / 50 W RTX A1000 passthrough) with RHOAI 3.5.6, Milvus 2.5.27, Granite 278M, CPU mMARCO reranker, vLLM v0.24.0 (Llama-3.2-3B-Instruct), and MLflow 3.14.0. This lab runs below Red Hat's 32 vCPU / 128 GiB SNO minimum; our external 120B arm calls NVIDIA Inference Microservices (NIM, `nvidia/nemotron-3.5-super-vl-120b-a12b`, 120B total / ~12B active MoE parameters) on identical chunks.
> - Workload & Provenance: Cathay Financial Holding (2882) 2025 Annual Report (`cathay-2882-2025-annual.pdf`, 82 pages) plus its 1-page 200-DPI scanned Certified Public Accountant (CPA) audit report (`cathay-2882-cpa-scanned-ocr.pdf`, p.48). We committed all 60 questions (`cathay_2882_eval_60.json`: 48 real + 12 realistic traps) before this run; 20 came from our first run, and 40 (`HO-11..HO-50`) were brand-new and unseen. We later fixed an exact-number grading bug and regraded every saved answer. This test pairs one 3B model and one 120B model from different families, so parameter count may not be the only factor.

Figure 1 maps the unified 5-step active fast path tested end to end across all 60 queries.

![Query and serving pipeline architecture on OpenShift AI 3.5.6 showing active 5-step path with scalar pre-filter, Milvus chinese BM25 at 3.5 ms, row-aware context cap, 8 GB vLLM 3B vs external 120B NIM refusal gate, stateful MLflow 3.14 audit ledger, and bypassed CPU mMARCO reranker](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/00b-plane2-rag-inference-architecture.png?v=11)

_Figure 1: Unified Query & Serving Pipeline on RHOAI 3.5.6 — scalar company pre-filter, Milvus `chinese` BM25 (3.5 ms), row-aware context cap, 3B vs. 120B refusal boundary, and MLflow 3.14 ledger._

---

## 2. Same Retrieved Pages, Different Failure Modes: Refusal vs. Guessing

Aggregate pass rates hide the failure mode that actually breaks regulated banking deployments: **how a model behaves when retrieved chunks are incomplete or miss the answer**. In real 82-page financial holding reports, top-3 chunks routinely place sibling subsidiaries side by side, omit a subsidiary title from a table, trim a bottom line, or land on a real page that omits the requested ratio.

Auditing **all 60 verbatim answers** on both models (`lab_a3_results.json`) surfaced four recurring failure patterns:

1. **Mid-Number Truncation vs. Row-Aware Slicing (FSI-08, Cathay Century p.26):** In our initial run, fixed 400-character slicing cut Cathay Century's NT$304.22億元 *(1 億元 = NT$0.1 billion)* total down to `"NT$3"`. Local 3B silently substituted Cathay Life's NT$7,364.2億元 from another chunk, while 120B spotted the cut (`僅顯示「NT$3」`) and refused (Figure 2, right). Switching to row-aware trimming (`trim_row_aware`, <= 520 chars) in our 60-question run cured FSI-08 — both 3B and 120B passed cleanly.
2. **Fabricated Banking Ratios on Missing-Detail Traps (HO-43, HO-44, HO-46):** When asked for Cathay United Bank's 2025 non-performing loan (NPL) ratio and bad-debt coverage — metrics *absent* from this summary report — `chinese` BM25 returned Cathay Life's p.14 revenue table. Local 3B repurposed Cathay Life's 54.6% retained-premium share as bad-debt coverage and its 32.6% investment income share as a **32.6% Bank NPL ratio** (Figure 2, left). On two other missing-detail traps, 3B invented a NT$1,000萬元 (NT$10M) salary for the chairman and a 12-month employee bonus; 120B refused cleanly on all three.
3. **Cross-Subsidiary & Executive Confabulation (FSI-06, HO-04, HO-15, HO-18):** When search missed the right page, 3B repeatedly substituted adjacent entities instead of refusing. It gave the holding company's NT$1,076.3億元 profit as Cathay United Bank's (FSI-06) and quoted NT$11.4兆 instead of NT$2.4兆 for Cathay SITE's assets (HO-04). It also invented a wrong chairman name (HO-15) and assigned Cathay SITE's CISO to Cathay Life (HO-18). On all four, 120B avoided fabricating a single wrong figure (refusing three outright, and answering the disclosed 2025 AUM while declining the missing 2026 target on HO-04).
4. **The Two Cases Where 120B Failed Too (FSI-04 & HO-06):** Across all 60 questions, 120B made 1 wrong figure (FSI-04) and 1 wrong non-numeric fact (HO-06). On FSI-04, Docling indexed Cathay Century's p.26 table as `表格#13(TableFormer)` without the subsidiary name, and `chinese` BM25 ranked p.26 first. On HO-06, the 520-char trim clipped the CTO row at the bottom, causing *both* models to pick another executive. Even a 120B model cannot recover facts stripped during chunking or trimming.

![Real Cathay Financial 2025 Annual Report p.14 and p.26 tables side by side with verbatim 3B vs 120B outputs showing 3B repurposing 54.6 percent and 32.6 percent into a fabricated Bank NPL ratio on HO-44 while 120B refused, plus FSI-08 cured by row-aware trimming](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/08-cathay-pdf-vs-model-proof.png?v=4)

_Figure 2: Real Cathay 2882 tables (p.14 & p.26) beside verbatim outputs — showing 3B fabricating Bank NPL ratios on HO-44 vs. 120B clean refusal, and how row-aware trimming cured FSI-08._

> **Key Takeaway:** Retrieval brings candidate pages into the prompt, yet real annual reports produce misses and incomplete chunks. Reasoning capacity separates honest refusal from confident fabrication when a detail is absent.

---

## 3. Putting Every Retrieval Hop on Trial Across 48 Real Queries

A skeptical architect should challenge every extra component in a RAG chain: do semantic vectors and a 1.16-second CPU cross-encoder reranker actually earn their complexity over database-native Chinese BM25?

We evaluated all 7 retrieval stages across 48 real Cathay 2882 questions under one scalar pre-filter (`status == "active" and domain == "fsc" and company_code == "2882"`). Both recall and grading enforce exact-number boundary matching (`_token_match`) so `"3.1"` never matches inside `"763.1"`. We measured **Sent-Text Recall@3** strictly on the row-aware text sent to the LLM (`trim_row_aware`, <= 520 chars) beside full-chunk Recall@3 (`lab_a3_results.json`):

| Retrieval Stage (N = 48 Real Qs) | SentR@3 [95% CI] | FullR@3 | Sent MRR@3 / Latency |
| :--- | ---: | ---: | ---: |
| Standard BM25 (`standard` analyzer) | 0.0% [0.0, 7.4] | 0.0% | 0.000 / 2.5 ms |
| Dense Only (Granite 278M HNSW) | 35.4% [23.4, 49.6] | 37.5% | 0.240 / 6.3 ms |
| ICU Hybrid RRF (ICU BM25 + Dense) | 45.8% [32.6, 59.7] | 47.9% | 0.378 / 3.9 ms |
| ICU BM25 Only (`icu` analyzer) | 54.2% [40.3, 67.4] | 58.3% | 0.406 / 2.1 ms |
| ICU Hybrid + CPU mMARCO (top-8 -> top-3) | 58.3% [44.3, 71.2] | 62.5% | 0.517 / 1,156.5 ms |
| **Chinese BM25 Only (`chinese` analyzer)** | **58.3% [44.3, 71.2]** | **62.5%** | **0.476 / 3.5 ms** |
| Chinese Hybrid + CPU mMARCO (top-8 -> top-3) | 60.4% [46.3, 73.0] | 64.6% | 0.538 / 1,173.8 ms |

Walking each checkpoint shows what earned its keep and what did not:

- **Scalar Pre-Filter (0 ms):** Masks repealed rules and other issuers before scoring starts.
- **Database Analyzer (`standard` -> `icu` -> `chinese`):** Milvus's default `standard` tokenizer scored 0.0% (0/48) on space-free Chinese. Switching to `chinese` BM25 hit **58.3% SentR@3 (28/48; 62.5% Full) in 3.5 ms**, tying the 1,156.5 ms `icu_hybrid_rerank` pipeline (p = 1.0) at 330× lower latency.
- **Equal-Weight Hybrid RRF (12 lexical + 12 dense -> top-8):** Adding Granite dense vectors via unweighted RRF *hurt* pure `icu_bm25` (54.2% down to 45.8%) because weaker vector matches diluted exact accounting terms.
- **CPU Cross-Encoder Reranker (mMARCO, top-8 -> top-3):** Adding dense + CPU mMARCO onto `chinese` BM25 took 1,173.8 ms (335× slower) for just +1 net hit out of 48 (58.3% to 60.4%, p = 1.0), though Rank-1 rose from 39.6% to 47.9%. Auditing the static `top_score < 2.5` gate across all 60 queries showed it blocked 9/12 traps while **falsely blocking 7/48 (14.6%) valid questions** (HO-02, HO-06).
- **Why SentR@3 settled at 58.3%:** Condensed subsidiary tables (p.50–81) omitted the subsidiary name inside the table chunk, and 520-char trimming clipped valid lines on HO-06 (CTO roster) and HO-12 (`full_hit = True`, `sent_hit = False`).

Enabling Milvus's native `chinese` BM25 analyzer and zero-millisecond scalar pre-filter takes nine lines:

```python
# Condensed from manifests/lab-a3/13-run-plane1-and-plane2-proofs.py
sc.add_field("text", DataType.VARCHAR, max_length=8192,
             enable_analyzer=True, analyzer_params={"type": "chinese"})
sc.add_field("sparse_bm25", DataType.SPARSE_FLOAT_VECTOR)
sc.add_function(Function(name="bm25_chinese", input_field_names=["text"],
                         output_field_names=["sparse_bm25"], function_type=FunctionType.BM25))
# Scalar pre-filter masks repealed rules and other issuers before BM25 scoring:
hits = client.search(col, data=[query], anns_field="sparse_bm25", limit=3,
                     filter='status == "active" and domain == "fsc" and company_code == "2882"')
```

Figure 3 plots all seven exact-number stages alongside the mMARCO gate audit.

![Symmetric 7-stage Milvus 2.5 retrieval comparison across 48 real Cathay 2882 queries under exact-number matching showing Standard BM25 0%, Dense 35.4%, ICU Hybrid 45.8%, ICU BM25 54.2%, ICU Hybrid plus mMARCO 58.3% at 1157 ms, Chinese BM25 58.3% at 3.5 ms, and Chinese Hybrid plus mMARCO 60.4% at 1174 ms](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/07b-milvus-6stage-retrieval.png?v=6)

_Figure 3: Symmetric 7-stage retrieval comparison (N = 48 real queries, exact-number Sent-Text Recall@3) — `chinese` BM25 (3.5 ms) matched hybrid reranking at 330× lower latency, while `mMARCO < 2.5` falsely blocked 7/48 valid questions._

Because `chinese` BM25 matched hybrid reranking at 3.5 ms without false blocks, we wired it (top-3, row-aware, zero-hit floor plus LLM refusal) directly into our 60-question model matrix so both models use the exact retriever we recommend.

---

## 4. Stratified 60-Question Matrix: When Search Misses, Small Models Invent

We committed all 60 stratified Cathay 2882 questions (`cathay_2882_eval_60.json`) before this run — 20 carried over from our first run (`FSI-01..10`, `HO-01..10`) and **40 brand-new unseen questions (`HO-11..HO-50`: 30 real + 10 traps)**. We later fixed an exact-number grading bug and regraded every saved answer uniformly (terse "無" fails for every model; explicit refusal wording is required).

The clearest summary splits all 60 queries by whether the answer sat in the sent text (120B's caution carried a recall cost, refusing three answerable questions `HO-02`, `HO-05`, and `HO-07` where subsidiary attribution was sparse):

| Retrieved Context Condition (N = 60) | 3B RAG Pass (Wrong Figs) | 120B RAG Pass (Wrong Figs) | What Actually Happened |
| :--- | ---: | ---: | :--- |
| Answer IN sent text (28 Qs) | 21 / 28 (2 wrong figs) | 24 / 28 (1 wrong fig) | Both models did well; 120B refused 3 valid Qs cautiously (`HO-02`, `HO-05`, `HO-07`) |
| **Answer MISSING or trap (32 Qs)** | **10 / 32 (13 wrong figs)** | **14 / 32 (0 wrong figs)** | **3B invented 13 wrong numbers (18 wrong facts); 120B refused 12/12 traps with 0 wrong numbers** |

Here is the full 6-arm scorecard across all 60 questions after exact-number grading and full 60-answer hand auditing (`lab_a3_results.json`):

| Evaluation Arm (N = 60 Stratified Qs) | Real (48) | Traps (12) | Total Pass / Hand-Audited Errors |
| :--- | ---: | ---: | ---: |
| 3B Naive PyPDF top-10 | 0 / 48 | 0 / 12 | 0 / 60 (0.0% · 60/60 HTTP 400) |
| 3B No-RAG | 0 / 48 | 12 / 12 | 12 / 60 (20.0% · 3 auto-flagged) |
| 120B No-RAG | 2 / 48 | 12 / 12 | 14 / 60 (23.3% · 7 auto-flagged) |
| 3B Fair Naive PyPDF top-3 | 13 / 48 | 7 / 12 | 20 / 60 (33.3% · 23 auto-flagged) |
| 3B Chinese BM25 RAG (8 GB local) | 23 / 48 | 8 / 12 | 31 / 60 (51.7% · 15 wrong figs / 20 facts) |
| **120B Chinese BM25 RAG (same chunks)** | **26 / 48** | **12 / 12** | **38 / 60 (63.3% · 1 wrong fig / 2 facts)** |

Most major statistical comparisons cleared p < 0.05 under exact two-sided paired McNemar tests:
- **Fabrication Gap (p = 0.00012 / p = 0.000008):** On identical chunks, 3B produced 15 wrong numeric figures versus 1 for 120B (14 vs. 0 discordant pairs), and 20 total wrong facts versus 2 (18 vs. 0 pairs).
- **40 Brand-New Unseen Questions (`HO-11..HO-50`):** Restricting to the 40 unseen questions (30 real + 10 traps), 120B passed 25/40 vs. 20/40 for 3B, with **11 wrong figures vs. 0 (p = 0.0010)** and **15 wrong facts vs. 0 (p = 0.00006)**.
- **The Missing-Detail Trap Paradox:** Without RAG, 3B refused 12/12 traps (0/48 real). Adding RAG dropped 3B's trap safety to 8/12, baiting it into fabricating numbers on 3 of 4 missing-detail traps whenever search returned a related page; 120B held 12/12 (100%).
- **Grounded 3B vs. Baselines:** Grounded 3B beat ungrounded 3B (31/60 vs. 12/60, p = 0.00031), ungrounded 120B (31/60 vs. 14/60, p = 0.00151), and Naive top-3 (31/60 vs. 20/60, p = 0.0433). On identical chunks, 120B led 3B by +11.7 points (38/60 vs. 31/60, p = 0.0654 — directional on total pass rate, decisive on error avoidance).

Figure 4 summarizes the 60-question benchmark alongside the answer-present vs. missing-context split.

![Stratified 60-question Cathay Financial 2882 benchmark chart comparing all six arms showing 120B Chinese BM25 RAG at 63.3% (38/60) with 1 wrong figure vs 3B Chinese BM25 RAG at 51.7% (31/60) with 15 wrong figures at p=0.00012 and 13 of 15 occurring when search missed or hit traps](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/07a-scale-vs-retrieval-2x2-hero.png?v=8)

_Figure 4: Exact-number 60-question Cathay 2882 benchmark — 120B cut wrong figures from 15 to 1 (p = 0.00012) and wrong facts from 20 to 2 (p = 0.000008)._

### Category Breakdown: Where 3B Holds Up vs. Where It Breaks

Breaking the 60 results down by question category turns one aggregate percentage into a clear engineering signal (3–15 questions per bucket show directional patterns, while full N = 60 and unseen N = 40 anchor the statistical claims):

| Question Category (N = 60) | 3B RAG Pass (Figs / Facts) | 120B RAG Pass (Figs / Facts) | Operational Pattern |
| :--- | ---: | ---: | :--- |
| Normal text facts (Easy, 9) | 7 / 9 (0 / 0) | 8 / 9 (0 / 0) | 3B matches closely with zero fabrications |
| Single table figure (Easy, 15) | 6 / 15 (6 / 7) | 5 / 15 (0 / 0) | Unlabeled tables: 3B guessed (and misnamed chair on HO-15); 120B refused cautiously |
| Two figures / parts (Med, 12) | 6 / 12 (4 / 4) | 7 / 12 (0 / 0) | 3B mixed holding vs. bank/SITE figures (FSI-06, FSI-07, HO-04, HO-12) |
| Similar subsidiary names (Hard, 9) | 4 / 9 (2 / 5) | 4 / 9 (1 / 2) | 3B got 1/6 on executive questions and swapped profit/EPS on HO-40; 120B tripped on unlabeled FSI-04 & trimmed HO-06 |
| Scanned CPA page (Hard, 3) | 0 / 3 (0 / 1) | 2 / 3 (0 / 0) | 3B invented 3 generic audit items on HO-29 and dropped two-part halves |
| **Missing-detail traps (Trap, 4)** | **1 / 4 (3 / 3)** | **4 / 4 (0 / 0)** | **3B invented 32.6% NPL, NT$10M salary, 12-mo bonus; 120B refused all 4** |
| Wrong-year / Wrong-co traps (8) | 7 / 8 (0 / 0) | 8 / 8 (0 / 0) | Both models handled obvious year/company mismatches cleanly |

> **Key Takeaway:** Small models rarely fail because they cannot copy a visible figure; they fail because they guess when search misses. Routing plain-text lookups to 3B works cleanly, while executive rosters, financial tables, and missing-detail queries require refusal-safe scale.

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

Remember that `--max-model-len=2048` caps input prompt tokens plus output tokens combined. Measuring Llama-3.2-3B's tokenizer on live Cathay 2882 chunks gave 0.802–0.933 tokens per zh-TW character (`lab_a3_results.json`), leaving ~1,600–1,800 characters for retrieved context after instructions and 200 output tokens.

- Naive PyPDF top-10 (~7,000 zh-TW chars) overflowed 2,048 tokens on 60/60 requests (HTTP 400).
- Row-aware `chinese` BM25 top-3 (`<= 520` chars/chunk) averaged 1,003 prompt tokens (range 396–1,428), achieving **0/60 overflows** while keeping table rows intact (clipping trailing lines only on long chunks like HO-06 and HO-12).

### Prefix Caching Scope & End-to-End Latency Breakdown

Two serving micro-benchmarks clarify where latency goes (Figure 6):
- **Prefix-Caching A/B (4.79× Warm TTFT — Shared Filings Only):** Across five questions sharing a 1,400-char system + filing prefix, toggling `--no-enable-prefix-caching` to `--enable-prefix-caching` cut warm Time-to-First-Token (TTFT) from **273.6 ms to 57.1 ms**. Single-turn RAG queries retrieving *different* chunks share only ~106 system chars and will not see a 4.79× gain — prefix caching pays off on multi-turn analyst sessions over the same filing.
- **Isolated Rerank Cut (2.47×) & End-to-End Latency:** Trimming CPU mMARCO from top-15 × 1,000 chars to top-8 × 550 chars cut reranking from 2,821.7 ms to 1,141.6 ms at 88.9% companion-assisted Dev recall (that earlier check allowed a 4th adjacent chunk, unlike our strict 3-chunk SentR@3 test in Section 3). Switching to `chinese` BM25 drops pre-LLM retrieval to **3.5 ms** — inside [Part 03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel)'s 500 ms TTFT SLA — while answered-only LLM latency (prefill plus decode) averaged 2,761.0 ms on local 8 GB 3B vs. 763.1 ms on hosted 120B NIM.

![Controlled 5-pass vLLM prefix-caching A/B chart for Llama-3.2-3B on RTX A1000 8 GB showing warm TTFT dropping from 273.6 ms to 57.1 ms (4.79x faster) on a shared 1,400-char filing prefix, plus isolated 2.47x CPU rerank cut](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/07c-prefix-cache-ab-latency.png?v=4)

_Figure 6: Controlled 5-pass prefix-caching A/B on RTX A1000 8 GB (4.79× warm TTFT on shared filing context), paired with the isolated 2.47× CPU rerank reduction._

---

## 6. Live Audit Ledger in MLflow 3.14 and What Still Needs Guardrails

Figure 7 shows the live monochrome CLI scorecard exported directly from `lab_a3_results.json`, verifying all 7 exact-number retrieval stages, the mMARCO 2.5 gate audit, the 60-question matrix (`38/60` vs. `31/60`), the `15 vs. 1` wrong-figure gap, and the `28` answer-present vs. `32` missing-context split in one terminal view.

![Live monochrome terminal scorecard printout of Cathay 2882 60-question stratified benchmark showing exact-number 7-stage Milvus Sent-Text Recall@3, mMARCO 2.5 gate audit, unified chinese_bm25 matrix with 38/60 vs 31/60 and 15 vs 1 wrong figures, and exact McNemar p-values](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/09-plane2-live-scorecard-terminal.png?v=9)

_Figure 7: Live Cathay 2882 60-question scorecard (`lab_a3_results.json`) — verifying exact-number 7-stage Sent-Text Recall@3, `38/60` vs. `31/60`, `15 vs. 1` wrong figures, and paired McNemar statistics._

Every run is stored in OpenShift AI's managed MLflow 3.14 ledger (`cathay-2882-rag-evals`, Figure 8). All six exact-number arms (`n60v2-*`, `audit_status = current`) sit cleanly at the top with `sent_recall_at_3_pct` blank (`-`) on No-RAG baselines, while earlier runs remain retained in the same experiment tagged `audit_status = superseded`.

![Live Red Hat OpenShift AI 3.5.6 MLflow 3.14 dashboard showing cathay-2882-rag-evals exact-number 60-question evaluation ledger with all six n60v2 current arms including 120B Chinese BM25 RAG at 63.3 percent and 12 of 12 traps, 3B Chinese BM25 RAG at 51.7 percent and 8 of 12 traps, and blank recall on No-RAG rows](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/03-mlflow-rag-evals.png?v=7)

_Figure 8: Live RHOAI 3.5.6 MLflow 3.14 ledger (`cathay-2882-rag-evals`) — showing all six `current` exact-number arms, `real_passed_48` vs. `trap_refused_12`, and blank recall on No-RAG baselines._

Even with 120B reaching 63.3% (38/60) with 12/12 trap refusals and 1 wrong figure, single-pass RAG still stops short of regulated production on its own:
- Unlabeled table chunks (p.50–81) and 520-char trimming capped retrieval recall at 58.3% and caused both of 120B's errors (`FSI-04` and `HO-06`).
- Raw RAG lacks input/output compliance screening for Taiwan Personal Data Protection Act (PDPA) Article 6 leaks — tackled in [Part 07](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7).
- Multi-page reconciliation and deterministic ratio arithmetic exceed single-pass generation — handed off to our bounded LangGraph + Model Context Protocol (MCP) agent in [Part 08](https://dev.to/michlin0825/debugging-silent-http-200-failures-in-enterprise-ai-agents-mlflow-314-tracing-langgraph-mcp-4pmp).

---

## 7. Workload Routing, Component Trade-Offs, & Production Guardrails

Matching our 60-question error profile onto Cathay 2882 banking workloads shows where each RAG tier belongs (executive rosters stay off 3B, which passed 1/6 executive questions and misnamed officers in four):

| Banking Workload (Cathay 2882) | Optimize First | Recommended RAG Configuration |
| :--- | :--- | :--- |
| Statutory KPIs, Earnings, & Executive Governance | **Precision** (safe refusal beats invented facts) | Scalar pre-filter + row-aware top-3 + refusal-safe 70B–120B model + human review |
| Audit, Credit Risk, & Analyst Diligence (CPA footnotes, ESG) | Recall (human analyst reads every citation) | Hybrid search + wider top-10 window on larger-context GPUs + direct PDF page links |
| Internal Quick Lookups (plain-text facts, branch & product info) | Speed + Cost (sub-500 ms retrieval) | Native `chinese` BM25 (3.5 ms) + local 8 GB 3B–8B model + prefix caching on repeated queries |

For Taiwan banking and public-sector teams evaluating component swaps (`BAAI/bge-m3`, Qwen, Elasticsearch, or Cohere), every pipeline hop reflects explicit licensing, latency, and internal procurement trade-offs (separating internal enterprise policies from statutory Financial Supervisory Commission [FSC] mandates):

| Pipeline Hop | Active Component (RHOAI 3.5 Tier) | Alternatives & Trade-Offs |
| :--- | :--- | :--- |
| Keyword Search | Milvus 2.5 `chinese` BM25 (Community / Self-Managed) | Avoids dual-DB sync drift vs. Elasticsearch on 52 GB SNO; dictionary segmentation fixes default 0% Chinese recall (SLA teams pair Zilliz or OpenSearch/pgvector) |
| Semantic Embedder | `granite-embedding-278m-multilingual` (Apache 2.0, US) | Fits non-PRC open-weight policies (over `BAAI/bge-m3`) while keeping drafts offline on CPU with zero GPU VRAM tax |
| Reranker | `mmarco-mMiniLMv2-L12-H384-v1` (Apache 2.0, EU) | Same non-PRC offline posture (over `bge-reranker-v2-m3` or Cohere API); skipped on CPU after proving +1.17 s cost for +1/48 net hit |
| Serving & Ledger | KServe + vLLM (GA) · MLflow 3.14 (Managed component since 3.4) | Llama-3.2-3B ModelCar fits 8 GB VRAM; on enterprise L40S/H100 clusters, the same RHOAI ServingRuntime scales to 70B–120B on-premises |

Our external 120B NVIDIA NIM endpoint sits outside the cluster strictly as a parameter-scale control arm. Scaling these patterns onto enterprise clusters adds four production upgrades:

> **Production Guardrails Beyond This Benchmark**
>
> - Edge-Verified Tenant & ACL Pre-Filtering: Ingress Gateway + Authorino verifies OIDC JWTs and passes trusted claims to the RAG orchestrator, which injects `tenant_id` and `array_contains_any(acl_groups, ...)` into Milvus before search (ahead of the MaaS Gateway), keeping prefix caches tenant-scoped.
> - Table Header Enrichment & Wider Context: Inheriting each page's subsidiary heading into Docling table chunks fixes unlabeled p.50–81 tables (`FSI-04`), while larger GPUs raise chunk limits past 520 chars so roster lines (`HO-06`) never clip.
> - Workload-Routed Scale & GPU Reranking: Keep plain-text lookups on `chinese` BM25 (3.5 ms) + compact models; route statutory KPIs, executive rosters, and missing-detail queries to on-prem 70B–120B models (L40S/H100).
> - Multi-Issuer Regression Suites: Expanding to 4–5 issuers in a pre-committed suite validates cross-company generalization before promotion.

All three Sovereign RAG episodes are now complete: ingestion control plane (Part 04), healthcare parsing (Part 05), and query serving (Part 06). Next, [Part 07](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7) stops Taiwan PDPA Article 6 leaks at the model boundary with NVIDIA NeMo Guardrails.

In your own RAG tests, how did smaller models behave when search missed — did they refuse cleanly, or invent figures from the top chunk? Share in the comments.

**Series Navigation:** **[<- Previous: Post #05 — Valid Markdown, Wrong Medicine](https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402)** · *Part 06 (You are here)* · **[Next: Post #07 — Stopping Taiwan PDPA Leaks with NeMo Guardrails ->](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7)**

### Full Retina Edition & Declarative Manifests
- **Full Retina Edition (GitHub Pages):** [When Search Misses, Small Models Invent: 3B vs. 120B RAG on OpenShift AI](https://michlin0825.github.io/showroom-to-bare-metal/track-a/06-milvus-icu-8gb-gpu-tmmlu-rag/)
- **Reproducible Code & Manifests:** All declarative manifests, the pre-committed 60-question Cathay 2882 suite, exact-number retrieval harnesses, and raw `lab_a3_results.json` answers live in **[`manifests/lab-a3/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a3)**.
