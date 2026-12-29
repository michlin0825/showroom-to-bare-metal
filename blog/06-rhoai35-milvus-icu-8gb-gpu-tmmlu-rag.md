---
title: "Retrieval Precision Before Parameter Scale on OpenShift AI 3.5"
published: true
description: "Online RAG & 8 GB GPU serving physics on RHOAI 3.5.6 using Cathay Financial (2882): 6-stage Milvus retrieval (Chinese BM25 94.4% in 2.2 ms), real 2x2 matrix (3B+RAG 50% vs 120B No-RAG 20%, p=0.0078 within 3B), 4.79x vLLM prefix caching, and 2,048-token budget planning."
tags: openshift, ai, rag, benchmarks
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/06-cover.png?v=4
---

When enterprise RAG answers drift, scaling up to a 10× larger model is often the first reflex, even when broken Chinese tokenization or bloated prompts are the real culprit. Under tight 8 GB GPU limits where sloppy chunking fails fast instead of hiding behind cloud headroom, dumping 10 naive PDF chunks into a prompt crashed **20 out of 20 times** with HTTP 400 context overflows.

Using Cathay Financial Holding (ticker 2882) 82-page 2025 Annual Report plus its 1-page scanned Certified Public Accountant (CPA) audit report on Red Hat OpenShift AI (RHOAI) 3.5.6, we isolated each retrieval and serving layer end to end. Switching Milvus 2.5 to its built-in Chinese analyzer lifted Recall@3 from **0.0% to 94.4% in 2.2 ms**, tuned retrieval boosted a local 8 GB 3B model from 10.0% to **50.0%** (vs. 20.0% on an ungrounded 120B model), and vLLM prefix caching cut warm Time-to-First-Token (TTFT) **4.79×** (273.6 ms to 57.1 ms).

*(Part 06 of our ["Showroom to Bare Metal"](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) series and Part 3 of our 3-part Sovereign RAG deep dive — written to stand completely on its own.)*

---

## 1. Plane 2 Architecture: Zero Margin for Sloppy Retrieval on 8 GB VRAM

On a 200K-token cloud API, stuffing 10 loose PDF chunks into a prompt hides weak retrieval behind a quietly inflated token bill. On an 8 GB on-prem GPU, there is zero margin for waste: because Llama-3.2-3B-Instruct and its KV cache (`--max-model-len=2048`) occupy 7,475 / 8,188 MiB, every prompt character and CPU millisecond has to earn its place.

Here in Plane 2 (Online Retrieval & Serving), we test how retrieval tokenization, prompt-budget discipline, model scale (3B vs. 120B), and vLLM KV-cache reuse interact under real financial reporting queries. Tightening prompts on a constrained lab card exercises the exact serving discipline that scales directly onto enterprise L40S, H100, and H200 clusters.

> **Testbed & Context at a Glance**
>
> - Hardware & Serving Stack: One Minisforum MS-01 running Single Node OpenShift (SNO) 4.20 on ESXi 8 (8 vCPU, 52 GB RAM, 1× 8 GB / 50 W RTX A1000 passthrough) with RHOAI 3.5.6, Milvus 2.5.27, Granite 278M, CPU mMARCO reranker, vLLM v0.24.0 (Llama-3.2-3B-Instruct), and MLflow 3.14.0. This lab runs below Red Hat's 32 vCPU / 128 GiB SNO minimum; our external 120B arm calls NVIDIA Inference Microservices (NIM, `nvidia/nemotron-3.5-super-vl-120b-a12b`) on identical chunks.
> - Single-Company Financial Workload: Cathay Financial Holding (2882) 2025 Annual Report (`cathay-2882-2025-annual.pdf`, 82 pages) plus its 1-page 200-DPI scanned CPA audit report (`cathay-2882-cpa-scanned-ocr.pdf`, p.48). Evaluation spans 20 questions (10 Dev + 10 Unseen Held-Out, including 2 scanned CPA queries and 2 unanswerable abstention traps), hand-audited against verbatim outputs in `lab_a3_results.json`.

Figure 1 maps the six online retrieval, gating, and serving hops we benchmark below.

![Plane 2 online RAG and 8 GB serving architecture on RHOAI 3.5.6 showing scalar pre-filter, Milvus 2.5 Chinese BM25 and ICU hybrid search, CPU mMARCO confidence gate, context budget cap, vLLM 8 GB prefix caching, and MLflow 3.14 audit](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/00b-plane2-rag-inference-architecture.png?v=7)

_Figure 1: Plane 2 online retrieval and serving pipeline on RHOAI 3.5.6 — scalar company pre-filtering, Milvus 2.5 search, mMARCO confidence gate, context budget cap, 8 GB vLLM prefix caching, and MLflow 3.14 logging._

---

## 2. Step-by-Step Milvus 2.5 Retrieval Comparison: Why Tokenization Won

Traditional Chinese financial queries mix continuous space-free prose (國泰人壽自留滿期保費收入) with alphanumeric metrics (NT$7,364.2億元, 54.6%). We evaluated six retrieval configurations under an identical Taiwan Financial Supervisory Commission (FSC) scalar pre-filter (`status == "active" and domain == "fsc" and company_code == "2882"`) across all 18 answerable Cathay 2882 questions. Each stage tracks Recall@1, Recall@3, Mean Reciprocal Rank (MRR@3), and query latency — comparing International Components for Unicode (ICU) tokenization, Reciprocal Rank Fusion (RRF), dense Granite vectors, CPU reranking, and Milvus's built-in Chinese analyzer:

| Retrieval Stage | Recall@1 | Recall@3 (Wilson 95% CI) | MRR@3 / Latency |
| :--- | ---: | ---: | ---: |
| Standard BM25 (`standard` analyzer) | 0.0% | 0.0% [0.0, 17.6] | 0.000 / 3.1 ms |
| Dense Only (Granite 278M HNSW) | 22.2% | 50.0% [29.0, 71.0] | 0.324 / 1.7 ms |
| ICU Hybrid (ICU BM25 + Granite RRF) | 44.4% | 61.1% [38.6, 79.7] | 0.519 / 2.8 ms |
| ICU BM25 Only (`icu` analyzer) | 50.0% | 83.3% [60.8, 94.2] | 0.657 / 2.6 ms |
| Hybrid + CPU mMARCO Rerank | 66.7% | 83.3% [60.8, 94.2] | 0.741 / 1,211.9 ms |
| **Chinese BM25 (`chinese` analyzer)** | **66.7%** | **94.4% [74.2, 99.0]** | **0.787 / 2.2 ms** |

Two counterintuitive findings jump off that table. First, Milvus's default `standard` analyzer scored **0.0% Recall@3 (0/18)** on continuous Traditional Chinese prose. Switching one schema parameter to Milvus's built-in `chinese` analyzer hit **94.4% Recall@3 (17/18, MRR 0.787) in 2.2 ms** — **551× faster** than CPU cross-encoder reranking (where 1,211.9 ms wraps full `retrieve_hero()` execution including ~50 ms embedding, while `dense_only` and `icu_hybrid` time Milvus lookup after embedding). Second, equal-weight RRF (`icu_hybrid`, 61.1%) actually *underperformed* pure lexical `icu_bm25` (83.3%) on exact financial tables because weaker dense hits diluted exact Chinese accounting terms until the cross-encoder re-ordered them.

Figure 2 plots all six retrieval stages side by side.

![Step-by-step 6-stage Milvus 2.5 retrieval comparison on Cathay Financial 2882 showing Standard BM25 0%, Dense 50%, ICU Hybrid 61.1%, ICU BM25 83.3%, Hybrid plus CPU Rerank 83.3% at 1212 ms, and built-in Chinese BM25 winning at 94.4% in 2.2 ms](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/07b-milvus-6stage-retrieval.png?v=2)

_Figure 2: Symmetric company-filtered retrieval comparison on Cathay 2882 (N = 18) — Milvus built-in `chinese` BM25 hit 94.4% Recall@3 in 2.2 ms, beating CPU cross-encoder reranking on both recall and speed._

For single-language Traditional Chinese financial lookups, Milvus's built-in `chinese` BM25 is the fastest first-line retriever. Hybrid search plus neural reranking earns its latency budget primarily when queries mix bilingual paraphrases or require a calibrated confidence score for abstention gating.

> **Key Takeaway:** Fixing Chinese tokenization inside the vector database delivered more recall than adding a 1.2-second neural reranker. Testing each retrieval layer under symmetric filters prevents over-engineering slow hybrid stacks blindly.

---

## 3. Real 2×2 Matrix: Retrieval Precision vs. Parameter Scale (3B vs. 120B)

Retrieval metrics only tell half the story. To test whether data engineering genuinely beats raw parameter count, we ran a controlled 2×2 matrix across both models (local 8 GB 3B vs. 40× larger 120B) and both grounding modes (No-RAG vs. identical Tuned RAG top-3 chunks). We also added two PyPDF baselines: Naive top-10 and a fair Naive top-3 sized to fit inside our 2,048-token window.

Every output across all 20 questions (10 Dev + 10 Unseen Held-Out) was graded with exact numeric-value and polarity rules, then audited by hand against raw answers in `lab_a3_results.json`. Hand auditing caught one automated-grader miss on `120b_no_rag` (it correctly refused FSI-10-ABST with *"不會揭露"*, which our initial keyword list omitted before we patched `grade_answer()`), lifting 120B No-RAG honestly from 3/20 to **4/20 (20.0%)**:

| Evaluation Arm | Dev (10) | Held-Out (10) | Total Pass (Exact McNemar) |
| :--- | ---: | ---: | ---: |
| 3B Naive PyPDF top-10 | 0 / 10 | 0 / 10 | 0 / 20 (20/20 HTTP 400 overflow) |
| 3B No-RAG | 1 / 10 | 1 / 10 | 2 / 20 (10.0%) |
| 120B No-RAG | 1 / 10 | 3 / 10 | 4 / 20 (20.0%) |
| 3B Fair Naive PyPDF top-3 | 4 / 10 | 0 / 10 | 4 / 20 (20.0%) |
| **3B Tuned RAG (8 GB local)** | **6 / 10** | **4 / 10** | **10 / 20 (50.0% · p = 0.0078 vs 3B No-RAG)** |
| 120B Tuned RAG (same chunks) | 8 / 10 | 5 / 10 | **13 / 20 (65.0% · p = 0.0039 vs 120B No-RAG)** |

The paired McNemar statistics separate proven signal from small-sample noise cleanly:
- Retrieval wins decisively at both model sizes: Adding tuned retrieval lifted 3B from 10.0% to 50.0% (p = 0.0078) and 120B from 20.0% to 65.0% (p = 0.0039). Local 3B + Tuned RAG also beat fair Naive top-3 cleanly (50.0% vs. 20.0%, p = 0.0313).
- Pre-cutoff scale cannot substitute for retrieval: Ungrounded 120B refused most 2025 earnings questions due to its training cutoff (*"2025年的財務報告尚未發布"*), illustrating why private or post-cutoff corporate filings require RAG. Local 3B + Tuned RAG beat 120B No-RAG by +30 points (50.0% vs. 20.0%; p = 0.0703 at N = 20, directional after crediting FSI-10-ABST).
- Held-out collapse on Naive top-3 & synthesis lift on 120B: Naive PyPDF top-3 dropped from 4/10 on Dev to **0/10** on unseen Held-Out tables and scanned CPA queries (with one terse *"無"* refusal on HO-10-ABST failing strict phrasing). On identical chunks, 120B added +15 points over 3B (65.0% vs. 50.0%, directional at p = 0.2500).

Figure 3 summarizes the full 2×2 matrix and statistical bounds at a glance.

![2x2 scale vs retrieval matrix chart on 20 Cathay Financial 2882 questions showing 3B Naive top-10 at 0% HTTP 400, 3B No-RAG 10%, 120B No-RAG 20%, 3B Fair Naive top-3 20%, 3B Tuned RAG 50% at p=0.008, and 120B Tuned RAG 65% at p=0.004](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/07a-scale-vs-retrieval-2x2-hero.png?v=2)

_Figure 3: Controlled 2×2 Cathay 2882 evaluation (10 Dev + 10 Held-Out) — tuned retrieval lifted both 3B (+40 pts) and 120B (+45 pts) cleanly, while 120B added +15 pts on identical chunks._

---

## 4. Real Source PDFs vs. Verbatim Model Outputs: Where 3B Broke & 120B Held

Aggregate percentages hide *how* models fail on financial filings. Inspecting the real Cathay Financial 2025 Annual Report tables — reported in **億元** *(hundred-million NT$, where 1 億元 = NT$0.1 billion)* — alongside verbatim 3B and 120B answers on identical retrieved chunks exposes three concrete failure classes (Figure 4):

1. **Cross-Subsidiary Mix-Up (FSI-04, Cathay Life p.14):** Both Cathay Life (p.14, Total NT$7,364.2億元 / NT$736.4B, Retained Earned Premium 54.6%) and Cathay Century (p.26, Retained Earned Premium NT$272.33億元 / NT$27.2B) appeared in the top-3 context. Local 3B grabbed p.14's total, divided it by p.26's subsidiary premium, and invented **27.12%** (both mis-computing 7,364.2 ÷ 272.33 = 27.04 and turning a 27× ratio into a percentage). On those exact same chunks, 120B isolated Cathay Life cleanly (NT$7,364.2億元, 54.6%).
2. **Silent Hallucination vs. Safe Refusal on Chunk Truncation (FSI-08, Cathay Century p.26):** Capping each context chunk to 400 characters sliced Cathay Century's total NT$304.22億元 (NT$30.4B) down to `"NT$3"`. Local 3B silently substituted Cathay Life's NT$7,364.2億元 from another chunk. By contrast, 120B flagged the cut (*"欄位被截斷，僅顯示「NT$3」"*) and refused to guess.
3. **Two-Part Scanned CPA Comprehension (FSI-09-OCR, HO-09-OCR):** On our scanned CPA audit page, direct Tesseract logged 11.49% digit Character Error Rate (46.53% full CER because the 1-page crop covered 1,906 of p.48's 3,344 chars), and both the OCR scan and digital p.48 co-ranked in top-3. On both two-part queries, 3B answered only the first half while 120B answered both halves verbatim.

![Real Cathay Financial 2025 Annual Report p.14 and p.26 revenue tables side by side with verbatim 3B vs 120B model outputs showing 3B cross-subsidiary mix-up on FSI-04 and hallucination on FSI-08 vs 120B clean isolation and safe refusal](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/08-cathay-pdf-vs-model-proof.png?v=2)

_Figure 4: Real Cathay 2882 tables (p.14 & p.26) beside verbatim model outputs — showing how 3B mixed subsidiaries and hallucinated across a truncated cell while 120B isolated tables and refused honestly._

Our unseen Held-Out set also caught a classic confidence-threshold overfitting trap. A static mMARCO gate (`top_score < 2.5 -> abstain`) passed both unanswerable traps cleanly (FSI-10-ABST in Dev and HO-10-ABST in Held-Out, spending 0 GPU tokens). However, that same 2.5 cutoff falsely abstained on two terse Held-Out Markdown tables (HO-02 at 1.91 and HO-06 at -0.77) even though Milvus had retrieved the right pages. Hard-coded cross-encoder thresholds tuned on Dev prose do not generalize untouched to terse financial tables.

> **Key Takeaway:** Retrieval gets the right pages into the prompt, yet small models still mix adjacent subsidiaries and guess across truncated cells. Auditing verbatim answers against source PDFs reveals failure modes that accuracy scores alone conceal.

---

## 5. 8 GB GPU Physics: 2,048-Token Budget Math, 4.79× Prefix Caching, & Latency Reality

Running Llama-3.2-3B-Instruct on an 8 GB RTX A1000 (`06-llama32-vllm-prefix-cache.yaml`) leaves almost no slack. Note that our lab manifest sets `security.opendatahub.io/enable-auth: "false"` strictly because vLLM runs ClusterIP-only with zero external Route (production enables KServe auth or Gateway OIDC):

```yaml
# Excerpt from manifests/lab-a3/06-llama32-vllm-prefix-cache.yaml
      args:
        - --dtype=half
        - --max-model-len=2048
        - --gpu-memory-utilization=0.88
        - --enforce-eager
        - --enable-prefix-caching
```

Live `nvidia-smi` inside the vLLM v0.24.0 pod confirms VRAM holding steady at **7,475 / 8,188 MiB** at 57°C under a 50 W power cap (Figure 5).

![Live nvidia-smi output inside KServe Llama-3.2-3B pod showing NVIDIA RTX A1000 57C 50W using 7475MiB of 8188MiB VRAM with VLLM EngineCore](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/05-rtx-a1000-8gb-vllm-gpu.png?v=3)

_Figure 5: Live `nvidia-smi` inside `llama-32-3b-instruct` (vLLM v0.24.0) — 7,475 / 8,188 MiB VRAM steady at 57°C under a 50 W cap._

### Planning a 2,048-Token Context Budget

Teams sizing self-hosted RAG often miscalculate how many chunks fit inside `--max-model-len=2048`, because that ceiling covers **input prompt tokens plus generated output tokens combined** (`prompt + max_tokens <= 2,048`). Measuring Llama-3.2-3B's 128K tokenizer directly on live Cathay 2882 Traditional Chinese chunks (`lab_a3_results.json`) gave **0.802–0.933 tokens per character** — far more compact (fewer tokens per character) than the 1.3–1.8 rule of thumb from older tokenizers:

> **Practical 2,048-Token Context-Budget Guide (Input + Output Combined)**
>
> - English workloads (~1.3–1.4 tokens/word): Fits roughly 1,400–1,500 English words total. After reserving 200 output tokens and a 150-token system prompt, roughly 1,150–1,250 words remain for retrieved RAG context.
> - Traditional Chinese workloads (0.80–0.93 tokens/char measured live): Fits roughly 2,200–2,500 zh-TW characters total. After reserving 200 output tokens and system instructions, roughly 1,600–1,800 characters remain for retrieved context.
> - Why chunk caps matter: Stuffing 10 PyPDF chunks (~7,000 zh-TW characters) blew past 2,048 tokens on 20/20 requests (HTTP 400). Capping tuned context to 3 chunks × 400 chars (~1,200 chars) kept every request below 1,800 prompt tokens (leaving 248+ tokens for output inside 2,048) with zero overflows — while showing that mid-row slicing caused the FSI-08 `"NT$3"` cut above.

### Controlled Prefix-Caching A/B (4.79× Warm TTFT) & Isolated Rerank Cut (2.47×)

To isolate vLLM prefix caching cleanly without confounding cold startup, we ran five different Cathay 2882 questions sharing an identical 1,400-character system and filing-context prefix — first with `--no-enable-prefix-caching` and then with `--enable-prefix-caching` (`lab_a3_results.json`):
- Prefix Cache OFF (`--no-enable-prefix-caching`): Cold pass 1 took 327.4 ms; warm passes 2–5 averaged **273.6 ms** (range 261.0–296.9 ms).
- Prefix Cache ON (`--enable-prefix-caching`): Cold pass 1 took 256.7 ms; warm passes 2–5 averaged **57.1 ms** (range 49.5–79.1 ms) — **4.79× faster (79.1% lower warm TTFT)**.

We also ran an isolated CPU reranker benchmark (`rerank_isolated_ab` in `lab_a3_results.json`, N = 9 Dev answerable queries with adjacent-page `p.N+1` companion lookup held constant). Trimming mMARCO from top-15 × 1,000 chars to top-8 × 550 chars cut reranking from **2,821.7 ms to 1,141.6 ms (2.47× faster / 59.5% lower)** at identical 88.9% Recall@3 (8/9 on Dev with companion active, vs. 83.3% across all 18 queries without companion in Section 2). Figure 6 pairs both measured latency proofs.

![Controlled 5-pass vLLM prefix-caching A/B chart on RTX A1000 8 GB showing warm TTFT dropping from 273.6 ms with --no-enable-prefix-caching to 57.1 ms with --enable-prefix-caching (4.79x faster), plus isolated 2.47x CPU rerank cut](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/07c-prefix-cache-ab-latency.png?v=2)

_Figure 6: Controlled 5-pass prefix-caching A/B on RTX A1000 8 GB — warm TTFT dropped 4.79× (273.6 ms to 57.1 ms), alongside an isolated 2.47× CPU rerank cut._

**Honest End-to-End Latency vs. Part 03's 500 ms Inference SLA:** Across our 10 Dev queries on 3B Tuned RAG, end-to-end latency averaged **3,821.5 ms** (51.5 ms Granite embed + 9.0 ms Milvus + 1,084.6 ms CPU rerank + 2,676.4 ms 3B decode). Held-Out averaged 2,594.2 ms (~1.03 s pre-LLM) because three zero-millisecond abstentions (HO-02, HO-06, HO-10-ABST) skipped vLLM decode versus one in Dev (FSI-10-ABST). CPU cross-encoder reranking alone (~1.08 s) already exceeds [Part 03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel)'s 500 ms pure-inference TTFT SLA before vLLM generates a single token. In production, sub-500 ms end-to-end TTFT requires switching Chinese lookups straight to `chinese` BM25 (2.2 ms) or offloading the cross-encoder onto a dedicated GPU pod.

---

## 6. Auditable MLflow 3.14 Ledger & Why 65% Still Needs Guardrails + Agents

Figure 7 displays our live monochrome scorecard receipt exported directly from `lab_a3_results.json`, verifying every retrieval stage, 2×2 arm, and prefix-caching number in one place.

![Live monochrome terminal scorecard printout of Cathay 2882 FSI suite showing 6-stage Milvus retrieval comparison, 2x2 Dev and Held-Out matrix, and 4.79x vLLM warm prefix-caching A/B](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/09-plane2-live-scorecard-terminal.png?v=6)

_Figure 7: Live Cathay 2882 scorecard receipt (`lab_a3_results.json`) — verifying 0% to 94.4% Recall@3, hand-audited 2×2 Dev and Held-Out pass counts, and 4.79× warm prefix-cache speedup._

Every benchmark run is also persisted inside OpenShift AI's embedded MLflow 3.14 ledger (`cathay-2882-rag-evals`, Figure 8). Prior runs — including the pre-audit 0% `matrix-dev-120b_no_rag` run superseded after crediting FSI-10-ABST — are tagged `audit_status = superseded` rather than deleted, and `retrieval_recall_at_3_pct` stays intentionally blank on No-RAG rows so retrieval metrics never pollute non-RAG baselines.

![Live Red Hat OpenShift AI 3.5.6 MLflow 3.14 dashboard showing cathay-2882-rag-evals Dev evaluation ledger with six current 2x2 runs including 120B No-RAG at 10 percent, two superseded runs retained for audit, and blank recall columns on No-RAG rows](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/03-mlflow-rag-evals.png?v=4)

_Figure 8: Live RHOAI 3.5.6 MLflow 3.14 audit ledger (`cathay_2882_dev`) — comparing all six current 2×2 runs side by side, retaining superseded runs cleanly, and leaving recall blank on No-RAG rows._

Even with 120B hitting **65.0% (13/20)** on identical chunks, single-pass RAG is not production-ready for regulated banking workflows on its own. Four gaps still remain open right at the boundary of this post:
- Hard-coded confidence thresholds falsely abstained on terse Held-Out tables (HO-02, HO-06).
- Fixed 400-character chunk slicing cut a total mid-digit (FSI-08), causing 3B to hallucinate across subsidiaries.
- Unchecked PII and unit scale slips still pass straight through raw RAG without boundary guardrails — the exact focus of [Part 07 (Taiwan Personal Data Protection Act [PDPA] Guardrails)](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7).
- Multi-page financial synthesis and deterministic arithmetic (such as reconciling subsidiary statements across pages or verifying ratio math) exceed single-pass RAG — handing off directly to our bounded LangGraph + Model Context Protocol (MCP) agent in [Part 08](https://dev.to/michlin0825/debugging-silent-http-200-failures-in-enterprise-ai-agents-mlflow-314-tracing-langgraph-mcp-4pmp).

> **Key Takeaway:** Tuned retrieval lifts an 8 GB model past a 40× larger ungrounded model, yet single-pass RAG still breaks on truncated tables and multi-page financial math. Production sign-off requires boundary guardrails and deterministic tool calling.

---

## 7. Production Support Posture & Guardrails

Every in-cluster online retrieval and serving component exercised here maps cleanly to the [Red Hat OpenShift AI 3.5 release notes](https://docs.redhat.com/en/documentation/red_hat_openshift_ai_self-managed/3.5/html/release_notes/index) support posture:

| In-Cluster Serving Component | RHOAI 3.5 Support Tier | Role in This Build |
| :--- | :--- | :--- |
| **KServe RawDeployment & vLLM** | GA | Serves Llama-3.2-3B-Instruct on 8 GB RTX A1000 with `--enable-prefix-caching` |
| **MLflow 3.14** | GA (Managed component since 3.4) | Tracks 2×2 accuracy, latency, and `current` vs. `superseded` audit tags |
| **Milvus 2.5.27 (Standalone)** | Community / Self-Managed | Runs scalar pre-filtering, `chinese` / `icu` BM25, and Granite HNSW search |

Our external 120B NVIDIA NIM endpoint sits strictly outside the OpenShift cluster as a controlled parameter-scale comparison arm rather than an in-cluster RHOAI component. Scaling these Plane 2 serving patterns from a single-company lab benchmark onto regulated enterprise clusters requires four specific production upgrades:

> **Production Guardrails Beyond This Benchmark**
>
> - **RBAC/ABAC Vector Pre-Filtering:** Production routers inject verified OIDC/JWT group claims (`array_contains_any(acl_groups, ...)`) into every Milvus scalar pre-filter so unauthorized issuer or customer chunks never enter candidate pools.
> - **GPU-Backed Reranking or Native Chinese BM25 Fast Path:** Moving mMARCO off CPU onto a dedicated inference GPU — or routing single-language zh-TW queries straight through `chinese` BM25 (2.2 ms) — brings end-to-end RAG TTFT back inside a 500 ms SLA.
> - **Row-Aware Table Chunking & Per-Page Unit Parsing:** Replacing fixed 400-char string slices with complete-row table chunks and per-page currency extraction prevents mid-number truncation (`"NT$3"`) and removes reliance on static FSC unit stamps.
> - **Multi-Company Held-Out Regression Suites:** Expanding beyond one financial holding company to a multi-issuer, 100+-question unseen held-out test set narrows confidence intervals and calibrates reranker abstention thresholds across both prose and terse tables.

All three Sovereign RAG episodes are now complete: ingestion control plane (Part 04), healthcare parsing and temporal staging (Part 05), and financial retrieval plus 8 GB GPU physics (Part 06). Next, [Part 07](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7) tackles the Monday-morning security gate: stopping Taiwan PDPA Article 6 leaks at the model boundary with NVIDIA NeMo Guardrails.

In your own RAG evaluations, have you ever found a simpler database analyzer (like built-in language BM25) outperforming a slower hybrid + reranker pipeline? Share what surprised you in the comments.

**Series Navigation:** **[<- Previous: Post #05 — Taming Healthcare PDFs for Sovereign RAG](https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402)** · *Part 06 (You are here)* · **[Next: Post #07 — Stopping Taiwan PDPA Leaks with NeMo Guardrails ->](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7)**

### Full Retina Edition & Declarative Manifests
- **Full Retina Edition (GitHub Pages):** [Retrieval Precision Before Parameter Scale on OpenShift AI 3.5](https://michlin0825.github.io/showroom-to-bare-metal/track-a/06-milvus-icu-8gb-gpu-tmmlu-rag/)
- **Reproducible Code & Manifests:** All declarative manifests, retrieval harnesses, and committed `lab_a3_results.json` answers live in **[`manifests/lab-a3/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a3)**.
