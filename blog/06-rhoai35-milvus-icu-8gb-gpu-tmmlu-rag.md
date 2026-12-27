---
title: "Retrieval Precision Before Parameter Scale: Milvus 2.5 ICU Hybrid RAG, 8 GB VRAM Prefix Caching, & Closing Taiwan TMMLU+"
published: true
description: "Plane 2 empirical proofs on RHOAI 3.5.6 + RTX A1000 8 GB: 4-stage Milvus 2.5 ICU retrieval breakdown (40% to 90% Recall@3, 0.850 MRR), Naive 12/12 HTTP 400 vs Hero 83.3%, 4.80x vLLM prefix caching, 59.7% CPU rerank cut, Adaptive TMMLU+ closure, and MLflow 3.14 audit."
tags: openshift, ai, rag, benchmarks
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/06-cover.png
---

When enterprise RAG answers drift, scaling up to a larger model is often the first reflex, even when broken Chinese tokenization, split financial tables, or bloated prompts are the real culprit. Under tight VRAM limits where prompt waste fails fast instead of hiding behind cloud headroom, default chunking crashed **12 out of 12 times** with HTTP 400 context overflows.

Tightening retrieval and inference engineering on an on-premises `platform: none` **Red Hat OpenShift AI (RHOAI) 3.5.6** testbed lifted Recall@3 from **40% to 90%**, raised compliance accuracy on our 12-question development bank from **16.7% (No-RAG) to 83.3% (Hero RAG)** — while Naive `top_k=10` crashed **12/12 times** with HTTP 400 context overflows before generating a single answer — and cut Time-to-First-Token (TTFT) by **79.2%** (4.80× faster). The same tests also drew an honest boundary where a 40× larger 120B cloud model and deterministic tool calling still win.

*(Part 06 of our ["Showroom to Bare Metal"](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) series and Part 3 of our 3-part Sovereign RAG deep dive, written to stand completely on its own.)*

---

## 1. Plane 2 Architecture: Zero Margin for Sloppy Retrieval on 8 GB VRAM

On a 200K-token cloud API, dumping 10 loose PDF chunks into a prompt hides bad retrieval behind a quietly inflated token bill. On an 8 GB bare-metal GPU, there is zero margin for waste: because Llama-3.2-3B-Instruct and its KV cache (`--max-model-len=2048`) already occupy 7,475 / 8,188 MiB, every single prompt token and CPU millisecond has to earn its keep.

Here in **Plane 2 (Online Retrieval & Inference)**, we test the five online retrieval, gating, and GPU challenges from our 10-challenge Taiwan RAG rubric: **C5** Chinese, Japanese, and Korean (CJK) lexical search, **C6** cross-entity isolation, **C8** out-of-scope abstention, **C9** 8 GB VRAM context limits and latency, and **C10** 10-digit arithmetic. Enforcing tight prompt budgets on a constrained lab card exercises the exact VRAM discipline that scales straight onto enterprise L40S, H100, and H200 clusters.

> **Testbed & Context at a Glance (From [Part 1](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k) & [Part 2](https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402))**
> - **Constrained On-Premises Lab:** One ~$3K Single Node OpenShift (SNO) 4.20 VM on Free ESXi 8 (Intel i9-13900HK, 8 vCPU cap, 52 GB RAM, 1× 8 GB / 50 W NVIDIA RTX A1000 via PCIe passthrough) — strictly a compact proving ground for VRAM sizing discipline, while production workloads run on multi-GPU enterprise clusters.
> - **Non-PRC Model Weights & OCR Stack:** RHOAI 3.5.6 with Kubeflow Pipelines v2 (KFP v2), Milvus 2.5.27, `ibm-granite/granite-embedding-278m-multilingual` (Apache 2.0), `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` (mMARCO reranker, Apache 2.0 on CPU), Docling 2.x (IBM-trained final layout checkpoint; per `arXiv:2509.11720`, `docling-layout-heron`'s `RT-DETRv2` architecture and pre-trained ResNet-vd ImageNet backbone initialization trace to Baidu/PekingU — see Post #04 §4 Model-BOM note), Tesseract 5 (`chi_tra+eng`), and local Llama-3.2-3B-Instruct on vLLM.
> - **Public Corpus (292 Untouched Pages + 1 Synthetic 0-Byte Scan + 617 Statutes):** Taiwan **FSC** *(Financial Supervisory Commission)* 2025 annual reports for TSMC (2330, 92p) and Cathay **FHC** *(Financial Holding Company)* ticker 2882 (82p + 1p synthetic 200-DPI 0-byte scanned **CPA** — Certified Public Accountant — report), Taiwan **NHIA** *(National Health Insurance Administration)* Chapter 9 cancer-drug rules (109p + 9p Dec 2026 live amendments), plus 617 official Ministry of Justice (MOJ) statutory articles.
> - **Plane 1 Already Solved (C1–C4, C7):** Docling TableFormer + `compact_md()` tamed double-page spreads (C1) and FSC unit headers (C2), Tesseract 5 OCR recovered 0-byte CPA scans (C3), clause-aware chunking stopped adjacent drug bleed (C4), and spatial cutting (`bbox.l < 48%`) + soft-superseding handled borderless 2-column amendments (C7).

![Plane 2 Precision zh-TW Retrieval, 8 GB GPU Physics, and MLflow Proof Architecture showing Milvus 2.5 ICU Hybrid 4.3 ms, mMARCO Reranker MRR 0.850, C8 Confidence Gate 0 GPU tokens, FSC Page Companion under 3 ms, vLLM 8 GB 4.80x TTFT, and MLflow 3.14](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/00b-plane2-rag-inference-architecture.png?v=4)

_Figure 1: Plane 2 Online RAG & Inference Architecture on RHOAI 3.5.6 (RTX A1000 8 GB / 50 W) in exact execution order: 4.3 ms Milvus 2.5 **ICU** (International Components for Unicode) Hybrid search -> tuned mMARCO CPU reranking -> C8 zero-GPU-token Confidence Gate -> < 3 ms FSC Same-Page Companion -> vLLM `--enable-prefix-caching`._

Before unpacking each Plane 2 challenge and our **Taiwan TMMLU+** *(Taiwan Massive Multitask Language Understanding Plus, a Traditional Chinese academic and legal bar-exam benchmark)* closure, here are all four live empirical Plane 2 proofs from `lab_a3_results.json` (generated by the harness linked at the bottom) in one snapshot:

![Plane 2 Empirical Proofs 2x2 chart showing 4-Stage Milvus 2.5 Retrieval Breakdown 40 to 90 percent Recall@3, 12-Q Showdown No-RAG 16.7 percent vs Naive 0 percent 12/12 HTTP 400 vs Hero 83.3 percent, vLLM Prefix Caching 383.5 ms to 79.9 ms 4.80x TTFT, and CPU Rerank Waterfall cut by 59.7 percent](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/07-plane2-ablation-latency-gpu.png?v=5)

_Figure 2: All four live Plane 2 empirical proofs measured against our 293-page Taiwan corpus on bare-metal RTX A1000 8 GB and logged to MLflow 3.14._

---

## 2. Hybrid Retrieval: Lifting Milvus 2.5 Recall@3 from 40% to 90%

Taiwan compliance queries blend **continuous Traditional Chinese prose** (which has no spaces between words) with **exact alphanumeric codes** like accounting code 41000, drug code BC27269100, or clause 9.67 (hurdle **C5**). Neither default whitespace keyword search nor dense semantic vectors alone handle both reliably.

To measure each layer's marginal value on the exact same 293-page corpus, we evaluated a **12-question compliance development bank**: 6 FSC financial probes (FSC-01–FSC-06), 4 NHIA oncology probes (NHIA-01–NHIA-04), and 2 unanswerable abstention traps (ABST-01–ABST-02), measuring **Recall@3** and **MRR** across the **10 answerable questions**. *(In-sample tuning note: Iteration 1 -> Iteration 2 retrieval tuning was developed and tested on this same 12-question bank rather than an unseen held-out split; production releases require freezing an unseen held-out test set.)*

- **Recall@3:** Whether the ground-truth chunk appeared anywhere inside the top 3 retrieved results.
- **MRR (Mean Reciprocal Rank):** How close to rank #1 the right chunk landed (1.0 = always #1, 0.5 = #2).
- **RRF (Reciprocal Rank Fusion):** Combines BM25 keyword matches and dense semantic vectors by rank order rather than brittle manual score weights.

| Retrieval Stage | Engine Configuration | Recall@3 | MRR | Diagnostic Takeaway |
| :--- | :--- | :---: | :---: | :--- |
| **Stage 1: Default Whitespace BM25** | Milvus `standard` analyzer on active non-law chunks (no domain/company filter) | 40.0% | 0.400 | Matches alphanumeric codes (BC27269100), yet misses continuous zh-TW legal and accounting terms. |
| **Stage 2: Dense-Only Semantic** | IBM Granite 278M (768-dim HNSW graph vector index, Cosine, `status == "active"`) | 70.0% | 0.567 | Strong semantic lift (+30 pts), yet blurs near-identical codes (Cathay 41000 vs. 51000, Ponatinib 15 mg vs. 45 mg). |
| **Stage 3: Milvus 2.5 Native ICU Hybrid** | Unicode ICU BM25 + Granite 278M + `RRFRanker` (`status == "active"`) | 80.0% | 0.750 | Combines lexical codes and semantic recall inside one 4.3 ms query (+0.183 MRR jump). |
| **Stage 4: Hero (Filter + mMARCO + Companion)** | `domain` / `company_code` pre-filter -> ICU Hybrid -> mMARCO reranker -> < 3 ms FSC companion | **90.0%** | **0.850** | **2.25× Recall@3** and **2.13× MRR** over default BM25. |

*(Scope note: Stages 2–3 queried all active rows including the 617 MOJ law articles, whereas Stage 4 adds `domain`/`company_code` pre-filtering, mMARCO reranking, and Same-Page Companion Lookup. Cloud parallel: Amazon OpenSearch Serverless defaults to Lucene `standard` and unlocks the same CJK lift with its prepackaged `analysis-icu` plugin.)*

In our live Hero configuration (Stage 4), every incoming query therefore runs through a **three-stage retrieval funnel** before a single token reaches vLLM:

1. **Pre-Filtered Dual Search (4.3 ms inside Milvus):** Runs Unicode ICU BM25 keyword search and IBM Granite 278M dense vector search simultaneously against the pre-filtered corpus.
2. **Rank Fusion (`RRFRanker` — math-only combiner, not an ML model):** Merges both candidate pools by the reciprocal-rank formula `1 / (k + rank)` inside Milvus so exact statutory codes and semantic paraphrases both survive into one shortlist.
3. **Single Neural Cross-Encoder Reranker (mMARCO):** Re-scores the merged shortlist by reading each query-and-chunk pair jointly to place the sharpest evidence at rank #1 — and short-circuit irrelevant matches before calling vLLM.

---

## 3. Pre-Filtering, Companion Lookup, & Zero-GPU Abstention

In our Hero retrieval path — `retrieve_hero()` in `13-run-plane1-and-plane2-proofs.py` — every Milvus search enforces **scalar pre-filtering** *before* BM25 or vector scoring (hurdle **C6**): `status == "active"` plus `domain`, and for FSC financial filings an additional `company_code` filter (`status == "active" and domain == "fsc" and company_code == "2882"`). That guarantees TSMC chunks cannot leak into Cathay FHC queries and superseded NHIA rules never surface alongside newly effective clauses.

*Lab-vs.-production note: our benchmark passes `domain` and `company_code` from test metadata; in production, a query router supplies scope filters while verified OIDC/JWT claims inject mandatory `array_contains_any(acl_groups, [<user_groups>])` RBAC/ABAC pre-filters so unauthorized chunks never enter `top_k`.*

Tracking our runs inside MLflow also caught a revealing **Iteration 1** behavior: adding mMARCO reranking alone temporarily dipped MRR from 0.750 to **0.683**, because the cross-encoder favored clean detached statement headings over raw numeric tables. On FSC-05 (*Cathay p.51 Code 41000 Interest Income*), the heading ranked #1 while the numeric table below it dropped outside the top 3.

Adding a compact **15-line, < 3 ms Same-Page Companion Lookup** — triggered strictly on FSC queries clearing the 2.5 reranker confidence gate (`domain == "fsc" and top_score >= 2.5`) to pull sibling table chunks sharing the lead hit's `source_file` and `page_num` — immediately propelled **Iteration 2**:

```python
# Condensed from manifests/lab-a3/13-run-plane1-and-plane2-proofs.py (retrieve_hero)
flt = f'status == "active" and domain == "{domain}"'
if company and domain == "fsc":
    flt += f' and company_code == "{company}"'

d_req = AnnSearchRequest(data=[qvec], anns_field="dense_vec", param={"metric_type": "COSINE"}, limit=12, expr=flt)
s_req = AnnSearchRequest(data=[query], anns_field="sparse_bm25", param={"metric_type": "BM25"}, limit=12, expr=flt)
res = client.hybrid_search(COL, reqs=[d_req, s_req], ranker=RRFRanker(), limit=8, output_fields=["text", "source_file", "page_num", ...])

scores = reranker.predict([[query, c["text"][:550]] for c in cands])
scored = sorted(zip(scores, cands), key=lambda x: float(x[0]), reverse=True)
top_score, top_docs = float(scored[0][0]), [c for _, c in scored[:top_k]]

if domain == "fsc" and top_docs and top_score >= 2.5:  # Same-Page Companion (< 3 ms)
    lead = top_docs[0]
    sibs = client.query(COL, filter=f'status == "active" and source_file == "{lead["source_file"]}" and page_num == {int(lead["page_num"])}', limit=12)
    # Prioritize sibling Markdown table / unit-header chunks matching query digits
```

- **Recall@3** climbed from 80.0% to **90.0%** (MRR: 0.683 -> 0.850).
- **FSC-05** flipped from a miss straight to verbatim **新台幣337,809,583仟元**.
- **Overall Showdown Accuracy** jumped from **66.7% to 83.3%** (10 / 12: FSC 4/6, NHIA 4/4, ABST 2/2).

Next, we tested **two deliberately unanswerable traps (C8)**: ABST-01 (*TSMC's 2028 2nm wafer pricing*, absent from the 2025 report) and ABST-02, testing nonexistent 2027 NHIA coverage for all benign-tumor **NGS** *(Next-Generation Sequencing)* screening. Without RAG, Llama-3.2-3B confidently fabricated full 2027 benign-tumor NGS reimbursement under Chapter 9 in 1,771.1 ms — a severe compliance hazard.

With our **Confidence Gate**, mMARCO *(whose raw unbounded logits go negative for irrelevant matches and rise above 2.5 for solid grounding)* scored ABST-01 at **-0.71 < 2.5** and short-circuited **before calling vLLM**, returning *"Not recorded in source documents; escalate for human review"* with **0 GPU tokens spent (0.0 ms GPU time)**. On ABST-02, because the query overlapped genuine Chapter 9 oncology NGS terminology, it cleared the 2.5 gate (score 4.34) and was caught cleanly by our second defense layer: grounded LLM refusal in **621.6 ms** (2 / 2 = 100%). *(In production, model-specific logit thresholds such as 2.0–2.5 are calibrated on held-out in-domain vs. out-of-domain validation sets.)*

![C8 Live Proof showing ABST-01 mMARCO logit -0.71 short-circuiting the Confidence Gate before vLLM with 0 GPU tokens and 0.0 ms compute alongside ABST-02 comparing No-RAG fabricated benign-tumor NGS coverage vs Hero Sovereign RAG grounded refusal](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/08-c8-abstention-gate-proof.png?v=2)

_Figure 3: Live C8 Abstention & Hallucination Proof — **Left (ABST-01):** mMARCO logit -0.71 < 2.5 short-circuits before vLLM (0 GPU tokens, 0.0 ms). **Right (ABST-02):** No-RAG fabricates 2027 benign-tumor NGS coverage (1,771.1 ms) while Hero Sovereign RAG cleanly refuses (621.6 ms)._

---

## 4. 8 GB GPU Physics: Naive 12/12 HTTP 400, 4.80× Prefix Caching, & CPU Rerank Tuning

Here is the exact KServe `InferenceService` argument profile (`06-llama32-vllm-prefix-cache.yaml`) and live `nvidia-smi` inside our vLLM v0.24.0 pod on bare metal (hurdle **C9**):

```yaml
# Excerpt from manifests/lab-a3/06-llama32-vllm-prefix-cache.yaml
      storageUri: oci://quay.io/redhat-ai-services/modelcar-catalog:llama-3.2-3b-instruct
      args:
        - --dtype=half
        - --max-model-len=2048
        - --gpu-memory-utilization=0.88
        - --enforce-eager
        - --enable-prefix-caching
```

![Live nvidia-smi output inside KServe Llama-3.2-3B pod showing NVIDIA RTX A1000 57C 50W using 7475MiB of 8188MiB VRAM with VLLM EngineCore](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/05-rtx-a1000-8gb-vllm-gpu.png)

_Figure 4: Live `nvidia-smi` inside `llama-32-3b-instruct` (vLLM v0.24.0, CUDA 13.2) — **7,475 / 8,188 MiB** VRAM steady at 57°C (50 W cap)._

Three concrete performance lessons came straight out of those 8 GB constraints:

1. **Why Naive RAG Scored 0% (12 / 12 HTTP 400 Context Overflows — Not a Retrieval-Quality Comparison):** Because Traditional Chinese tokenizes at roughly 1.3–1.8 tokens per character in Llama 3, stuffing `top_k=10` PyPDF chunks into vLLM blew past our 2,048-token ceiling on every single query — so Naive RAG's 0% reflects 12/12 HTTP 400 context-window crashes rather than an equal-token-budget quality test. By contrast, our **Precision top-3 (Hero RAG)** averaged **1,411.5 prompt tokens** across the 11 queries reaching vLLM (excluding ABST-01's 0-token gate short-circuit) with 0 overflows and **83.3%** accuracy (NHIA 4/4, ABST 2/2). On a 200K-window cloud API, sloppy `top_k=10` would not crash — it would quietly inflate monthly token spend, whereas moving from 10 chunks down to 3 trims retrieved-context token volume by roughly 70%.
2. **vLLM `--enable-prefix-caching` (4.80× Faster TTFT):** Analysts rarely ask one isolated question; they interrogate the same financial table or NHIA bulletin repeatedly under the same zh-TW system prompt. Enabling prefix caching let vLLM hash and reuse prefilled KV-cache blocks directly in VRAM, cutting TTFT from **383.5 ms (cold) down to 79.9 ms (warm, 79.2% lower)**.
3. **Instrumenting the Latency Waterfall (59.7% CPU Rerank Cut):** Run-1 profiling showed embedding (65.1 ms) and Milvus hybrid search (4.3 ms) were tiny, while CPU mMARCO reranking (top-15 candidates × 1,000 chars) on our Intel i9-13900HK consumed **2,606.2 ms — 43.6% of total end-to-end latency and 97.4% of pre-LLM retrieval time**. Tightening the rerank window to **top-8 × 550 chars** cut CPU reranking to **1,049.8 ms (2.48× faster)** with zero accuracy loss, and paired with Companion Lookup, MRR reached 0.850.

---

## 5. Closing the Taiwan Law (TMMLU+) Cliffhanger: Context Poisoning & Where Parameter Count Still Matters

Returning to our open cliffhanger from [Post #03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel), where an illustrative N = 10 Taiwan Administrative Law smoke probe scored **40%** (4/10) on local Llama-3.2-3B versus **70%** (7/10) on a 120B **NVIDIA Inference Microservices (NIM)** cloud-burst model, we indexed **8 official Taiwan Administrative Law statutes (617 verbatim articles)** directly from Taiwan's Ministry of Justice (`law.moj.gov.tw`) into Milvus 2.5.

What followed was one of the most revealing lessons of the entire series:

- **Ungated RAG Dropped 3B Below Baseline (Context Poisoning):** Inspecting the 10 TMMLU+ exam items showed the benchmark mixes in Criminal Law (Q04, `top_score = -4.13`) and Civil Code inheritance (Q08, `top_score = 0.16`). Forcing irrelevant Administrative Law text into a 3B model's prompt dropped exploratory ungated accuracy from 40% to **20%** (and Iteration 1's partially tuned run logged **30%** in MLflow, visible in Figure 6 below).
- **Adaptive Confidence-Gated RAG (`top_score < 2.0 -> skip retrieval`) Restored 40%:** Unlike regulated FSC/NHIA compliance queries — where low confidence (< 2.5) must hard-abstain rather than guess — general legal reasoning on TMMLU+ uses a slightly looser gate (< 2.0) to bypass noisy retrieval and fall back safely to the LLM's parametric knowledge. Gating eliminated Context Poisoning while drawing an honest architectural line: on **lookup-heavy enterprise compliance** (FSC + NHIA), data engineering drove a **+66.6 pt jump (16.7% -> 83.3%)** on 3B, whereas on **multi-hop legal bar-exam hypotheticals**, a 3B model still hits its reasoning ceiling — validating why [Post #02](https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i)'s hybrid cloud burst (120B = 70%) remains valuable alongside sovereign RAG. It also reinforces why public exams like TMMLU+ serve only as an illustrative regional screening floor — production release gates belong on a private golden-answer dataset tailored to internal workflows (like our FSC and NHIA compliance bank), never mistaking a passing public benchmark for production sign-off.

---

## 6. Live MLflow 3.14 Audit & Why 83.3% Is Not Production-Ready Yet

An **83.3% (10 / 12)** in-sample single-pass RAG score proves our retrieval foundation, yet three specific edge cases keep it short of regulated banking or oncology sign-off — motivating deterministic boundary guardrails ([Post #07](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7)) and agentic LangGraph + **Model Context Protocol (MCP)** tool calling ([Post #08](https://dev.to/michlin0825/debugging-silent-http-200-failures-in-enterprise-ai-agents-mlflow-314-tracing-langgraph-mcp-4pmp)):

1. **10-Digit Mental Arithmetic (+7 basis points, or 0.07 percentage points — Separate C10 Stress Probe):** Given TSMC's exact 2025 Standalone Net Revenue of 3,784,388,760 仟元 and Cost of Goods Sold (COGS) of 1,564,313,067 仟元, Llama-3.2-3B calculated Gross Profit accurately at 2,220,075,693 仟元, then computed the gross margin as **58.73%** instead of deterministic Python's **58.66%**. For CFO-grade arithmetic, delegating math to deterministic **Agentic Tool Calling** ([Post #08](https://dev.to/michlin0825/debugging-silent-http-200-failures-in-enterprise-ai-agents-mlflow-314-tracing-langgraph-mcp-4pmp)) is essential.
2. **Unit & Page-Offset Edges Inside the 12-Question Showdown (FSC-01 & FSC-06):** On FSC-01 (TSMC Standalone Net Revenue), 3B echoed 3,784,388,760 verbatim while dropping "仟" (*thousands*, a 1,000× scale slip guarded deterministically in [Post #07](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7)). On FSC-06, targeting Cathay Life Vietnam's negative operating cost of (2,969,734) 仟元 on p.59, a 1-page printed-vs.-PDF offset left the p.59 table outside same-page scope; the query cleared our confidence gate (`top_score = 5.11`), retrieved p.58, and emitted *"$ 0 (未有明確數據)"* (*no explicit data*) — a silent-zero edge case we eliminate with a bounded 2-hop lookup in [Post #08](https://dev.to/michlin0825/debugging-silent-http-200-failures-in-enterprise-ai-agents-mlflow-314-tracing-langgraph-mcp-4pmp).

### End-to-End 3-Part Sovereign RAG Scorecard (C1–C10)

| Challenge Group | Hurdles | Plane | Measured Status Across Posts #04–#06 |
| :--- | :---: | :---: | :--- |
| **Ingestion & Layout Taming** | **C1, C3, C4** | Plane 1 | **Closed:** 54.6% TSMC chunk cut, 3.55% CER CPA OCR, zero NHIA adjacent-drug bleed |
| **Units & Temporal Amendments** | **C2, C7** | Plane 1 + 2 | **Partially Closed:** FSC-05 fixed (< 3 ms companion) & `bbox.l < 48%` cut proven; FSC-01 unit guard -> Post #07, FSC-06 2-hop -> Post #08, `effective_date` staging -> Post #05 §6 |
| **Precision Retrieval & 8 GB VRAM** | **C5, C6, C8, C9** | Plane 2 | **Closed:** 40% -> 90% Recall@3 (0.850 MRR), entity pre-filter, 2/2 abstention (0 GPU tok on ABST-01), 4.80× TTFT prefix cache |
| **10-Digit Financial Arithmetic** | **C10** | Agentic Tool | **Delegated:** 3B 58.73% vs. exact 58.66% (+7 bps) -> deterministic MCP tool in Post #08 |

![Real dark WSL2 terminal printout of lab_a3_results.json showing 4-Stage Milvus 2.5 Retrieval Breakdown 40 to 90 percent Recall@3, verbatim C8 ABST-01 0 GPU tokens and ABST-02 refusal vs No-RAG fabrication, Naive 12/12 HTTP 400 vs Hero 83.3 percent, 4.80x TTFT, and 58.66 vs 58.73 percent arithmetic](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/09-plane2-live-scorecard-terminal.png)

_Figure 5: Live terminal printout of `lab_a3_results.json` (RTX A1000 8 GB) — verifying all four retrieval stages (40% -> 90%), ABST-01 (-0.71, 0 GPU tok), 4.80× prefix-cached TTFT, and the honest 58.66% vs. 58.73% arithmetic boundary._

Recording every run directly into OpenShift AI's embedded **MLflow 3.14** ledger turns those raw JSON numbers into an auditable Iteration 1 -> Iteration 2 progression across all three baselines (Figure 6):

![Live Red Hat OpenShift AI 3.5.6 MLflow 3.14 Evaluation runs screen showing lab-a3-sovereign-rag-eval comparing Iteration 2 eval-hero_rag at 83.33 percent accuracy, 90 percent recall_at_3, 0.85 mrr vs eval-naive_rag 0 percent with 12 HTTP 400 overflows vs eval-no_rag 16.67 percent, plus Iteration 1 at 66.67 percent](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/03-mlflow-rag-evals.png)

_Figure 6: Live RHOAI 3.5.6 MLflow 3.14 (`lab-a3-sovereign-rag-eval`, 6 runs across Iterations 1 & 2) showing progression from **Iteration 1** (`eval-hero_rag`: 66.67% accuracy, 0.683 MRR, 30% TMMLU+) to **Iteration 2** (`eval-hero_rag`: **83.33% accuracy, 90% Recall@3, 0.85 MRR, 40% TMMLU+** vs. `eval-naive_rag`: 0% with 12 HTTP 400s vs. `eval-no_rag`: 16.67%). Note that `log_all_to_mlflow()` logs the `dense_only` retrieval baseline (70% / 0.567 in Iter 2) into the `eval-no_rag` and `eval-naive_rag` rows for side-by-side comparison._

> **Key Takeaway:** On factual compliance retrieval, disciplined retrieval and KV-cache engineering (ICU hybrid search, same-page companion lookup, confidence gating, and prefix caching) lifted our 8 GB testbed's 3B baseline from 16.7% to 83.3% on our 12-question dev bank (while avoiding Naive `top_k=10`'s 12/12 HTTP 400 overflows). That proves the prompt-budget discipline needed on enterprise GPU clusters while making clear why standalone single-pass RAG is not enough for regulated production — larger reasoning models, deterministic guardrails ([Post #07](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7)), and agentic tool calling ([Post #08](https://dev.to/michlin0825/debugging-silent-http-200-failures-in-enterprise-ai-agents-mlflow-314-tracing-langgraph-mcp-4pmp)) are required to close the remaining unit, multi-hop, and arithmetic failure modes.

---

## What's Next & Join the Conversation

At 83.3%, single-pass RAG has proven its retrieval foundation — yet closing the remaining gap to regulated production sign-off starts with Monday morning's security review: how do we stop Taiwan **Personal Data Protection Act (PDPA)** Article 6 medical charts, National IDs, and 1,000× unit slips at the model boundary with zero cloud egress and without burning scarce GPU VRAM on routine traffic? That is the story of **[Post #07 — Sovereign AI Guardrails: NVIDIA NeMo Guardrails & Taiwan PDPA](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7)**, before **[Post #08](https://dev.to/michlin0825/debugging-silent-http-200-failures-in-enterprise-ai-agents-mlflow-314-tracing-langgraph-mcp-4pmp)** adds agentic LangGraph + MCP tool calling to close the specific arithmetic, unit, and cross-page failure modes surfaced here.

Have you ever run into RAG "Context Poisoning" where retrieved chunks actually lowered a smaller model's accuracy below its no-RAG baseline? Curious how your team tunes confidence thresholds.

**Series Navigation:** **[<- Previous: Post #05 — Taming Real Taiwan PDFs](https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402)** · *Part 06 (You are here)* · **[Next: Post #07 — Stopping Taiwan PDPA Leaks with NeMo Guardrails ->](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7)**

### Full Retina Edition & Declarative Manifests
- **Full Retina Edition (GitHub Pages):** [Data Engineering Beats Parameter Count: Milvus 2.5 ICU Hybrid RAG & 8 GB GPU Prefix Caching](https://michlin0825.github.io/showroom-to-bare-metal/track-a/06-milvus-icu-8gb-gpu-tmmlu-rag/)
- **Reproducible Code & Manifests:** All single-pass manifests, KFP v2 pipelines, and benchmark harnesses for this 3-part Sovereign RAG build live in **[`manifests/lab-a3/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a3)**.
