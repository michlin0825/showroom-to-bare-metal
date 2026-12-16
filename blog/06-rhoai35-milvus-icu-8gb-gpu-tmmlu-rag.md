---
title: "Data Engineering Beats Parameter Count: Milvus 2.5 ICU Hybrid RAG, 8 GB GPU Prefix Caching, & Closing Taiwan TMMLU+"
published: true
description: "Plane 2 empirical proofs on RHOAI 3.5.6 + RTX A1000 8 GB: 4-stage Milvus 2.5 ICU retrieval breakdown (40% to 90% Recall@3, 0.850 MRR), Naive 12/12 HTTP 400 vs Hero 83.3%, 4.80x vLLM prefix caching, -59.7% CPU rerank fix, Adaptive TMMLU+ closure, and MLflow 3.14 audit."
tags: openshift, ai, rag, benchmarks
series: "Showroom to Bare Metal"
---

_In **[Post #03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel)**, scaling up **40×** in parameters (`3B -> 120B`) still left a `30%` local gap on Taiwan Traditional Chinese (`zh-TW`) compliance. In **[Part 1](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k)** and **[Part 2](https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402)**, we built a 100% Non-PRC `RHOAI 3.5.6` + `Milvus 2.5.27` ingestion plane across **293 full untouched real Taiwan PDF pages + 617 official MOJ statutory articles**. Now in **Part 3**, we prove **Plane 2** end-to-end on the exact same `$3K` **`8 GB` NVIDIA RTX A1000 (`Llama-3.2-3B-Instruct`)** — exposing why `Naive RAG` crashes **`12/12` (`100%`) with `HTTP 400`**, how `Milvus 2.5 ICU Hybrid + mMARCO + Same-Page Companion` jumps Recall@3 from **`40% -> 90%` (`0.850` MRR)** and accuracy from **`16.7% -> 83.3%`**, how `vLLM --enable-prefix-caching` slashes TTFT **`4.80×`**, and where RAG honestly stops so Agentic Tool Calling can take over._

---

## 1. Plane 2 Architecture & 30-Second Proof

On an **`8 GB` VRAM GPU** (`7,475 / 8,188 MiB` occupied by `Llama-3.2-3B-Instruct` + KV cache at `--max-model-len=2048`), you have **zero margin for sloppy retrieval**. Every single millisecond of latency and every single prompt token has to earn its place:

![Plane 2 Precision zh-TW Retrieval, 8 GB GPU Physics, and MLflow Proof Architecture showing Milvus 2.5 ICU Hybrid 4.3 ms, Same-Page Companion, mMARCO Reranker MRR 0.850, C8 Confidence Gate 0 GPU tokens, vLLM 8 GB 4.80x TTFT, and MLflow 3.14](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/00b-plane2-rag-inference-architecture.png?v=2)

_Figure 1: Plane 2 Online RAG & Inference Architecture on RHOAI `3.5.6` (`RTX A1000 8 GB / 50W`) — pairing `4.3 ms` `Milvus 2.5 ICU Hybrid` + `< 3 ms` Same-Page Companion Expansion + tuned `mMARCO` CPU reranking + `C8` zero-GPU-token abstention + `vLLM --enable-prefix-caching`._

Here are all four empirical Plane 2 proofs from [`lab_a3_results.json`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a3) in one executive snapshot before we unpack each boss (`C5`, `C6`, `C8`, `C9`, `C10`) and our `TMMLU+` closure:

![Plane 2 Empirical Proofs 2x2 chart showing 4-Stage Milvus 2.5 Retrieval Breakdown 40 to 90 percent Recall@3, 12-Q Showdown No-RAG 16.7 percent vs Naive 0 percent 12/12 HTTP 400 vs Hero 83.3 percent, vLLM Prefix Caching 383.5 ms to 79.9 ms 4.80x TTFT, and CPU Rerank Waterfall cut -59.7 percent](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/07-plane2-ablation-latency-gpu.png?v=3)

_Figure 2: All four live Plane 2 empirical proofs measured directly against our `293`-page Taiwan corpus on bare-metal `RTX A1000 8 GB` and logged to `MLflow 3.14`._

---

## 2. Deep Dive C5 — 4-Stage `Milvus 2.5` Retrieval Breakdown (`40% -> 90%` Recall@3)

**Goal:** Retrieve both exact Taiwan statutory/accounting codes (`41000`, `BC27269100`, `9.67`) and continuous Traditional Chinese prose inside one `< 5 ms` query.

Why did we refuse to settle for dense-only embeddings or default whitespace BM25? Because Taiwan compliance queries fuse **semantic Traditional Chinese prose** (*"newly diagnosed Ph+ ALL reimbursement"*, `"費城染色體陽性急性淋巴性白血病新診斷給付"`) with **exact alphanumeric statutory/accounting codes** (`41000`, `BC27269100`, `9.67`, `9.1.1`) — and Traditional Chinese has **no spaces between words**!

To prove each layer's exact marginal value on the same 293 untouched pages (`13-run-plane1-and-plane2-proofs.py`), we built a real baseline collection (`baseline_std_bm25` using Milvus's default `{"type": "standard"}` analyzer) alongside our production `taiwan_sovereign_rag` collection (`{"tokenizer": "icu", "filter": ["lowercase", "removepunct"]}`).

**Quick Metric Guide (Plain English):**
- **`Recall@3`:** Did the exact ground-truth chunk appear anywhere inside the top 3 retrieved results?
- **`MRR` (Mean Reciprocal Rank):** How close to **#1** did the right chunk land (`1.0` = always #1, `0.5` = #2, `0.33` = #3)?
- **`RRF` (Reciprocal Rank Fusion):** Combines keyword (`ICU BM25`) and semantic (`Granite`) lists by rank order rather than raw scores — eliminating brittle manual `0.6 / 0.4` weight tuning.

| Retrieval Stage | Engine Configuration | Recall@3 | MRR | Key Diagnostic Takeaway |
| :--- | :--- | :---: | :---: | :--- |
| **Stage 1: Default Whitespace BM25** | `Milvus` `standard` analyzer only | **40.0%** | **0.400** | Matches English/numeric codes (`BC27269100`), fails miserably on continuous `zh-TW` legal & accounting terms! |
| | | | | |
| **Stage 2: Dense-Only Semantic** | `IBM Granite 278M` (`768`-dim `HNSW` Cosine) | **70.0%** | **0.567** | Strong semantic recall (`+30 pts`), but blurs near-identical codes (`41000` vs `51000`, `15mg` vs `45mg`). |
| | | | | |
| **Stage 3: `Milvus 2.5` Native `ICU` Hybrid** | Unicode `ICU` BM25 + `Granite 278M` + server-side `RRFRanker` | **80.0%** | **0.750** | Best of both worlds inside ONE `4.3 ms` Milvus query (`+0.183` MRR jump!). |
| | | | | |
| **Stage 4: Hero (`+ mMARCO + Same-Page Companion`)** | `ICU` Hybrid -> `mMARCO` Cross-Encoder -> `< 3 ms` sibling table lookup | **90.0%** | **0.850** | **`2.25×` Recall@3** and **`2.13×` MRR** over default BM25! |

*(Cloud Parallel from Part 1: Amazon OpenSearch Serverless defaults to Lucene's `standard` analyzer too — you get the exact same jump by explicitly enabling its prepackaged `analysis-icu` plugin!)*

---

## 3. Deep Dive C6 & C8 — Cross-Entity Isolation, Same-Page Companion Expansion, & Zero-GPU-Token Abstention

**Goal:** Block cross-company leaks, re-attach detached financial tables in `< 3 ms`, and auto-refuse unanswerable questions before burning a single GPU token.

### C6: Strict Scalar Isolation + The Same-Page Companion Discovery
Every Milvus hybrid query enforces scalar metadata pre-filtering (`status == "active" and domain == "fsc" and company_code == "2882"`), guaranteeing **TSMC (`2330`) chunks can never leak into Cathay FHC (`2882`) queries** and **superseded NHIA `115/11/23` rules can never leak into active `116/01/01` queries**.

Even better, **MLflow Iteration Tracking** caught a subtle real-world bug on **Iteration 1**: on `FSC-05` (*Cathay `p.51` Code `41000` Interest Income*), `mMARCO` ranked the page's short header chunk #1 (`649` prompt tokens total) while leaving the numeric table body below it out of `top_3` — causing `Llama-3.2-3B` to miss `337,809,583`!

Adding a **12-line Same-Page Heading-to-Table Companion Lookup** (`< 3 ms` Milvus scalar query on `source_file == lead.source_file and page_num == lead.page_num` prioritizing sibling chunks containing `|` or `單位`/`仟元`) immediately transformed **Iteration 2**:
- **Recall@3:** `80.0%` -> **`90.0%`** (**`MRR`: `0.683` -> `0.850`**)
- **`FSC-05` (`Cathay p.51`):** Jumped from hallucination -> verbatim *"Per Cathay FHC (2882) 2025 Consolidated Income Statement, FY114 Code 41000 Interest Income is NT$337,809,583 thousand"* (`根據國泰金控（2882）2025年合併綜合損益表，114年度代碼41000利息收入為新台幣337,809,583仟元。`)
- **Overall Showdown Accuracy:** **`66.7%` -> `83.3%` (`10 / 12`)**!

### C8: Out-of-Scope Abstention Gate (`0` GPU Tokens Spent!)
When we asked **two unanswerable trap questions** — `ABST-01` (*TSMC's 2028 2nm wafer pricing*, not disclosed in the 2025 annual report) and `ABST-02` (*Does NHIA Chapter 9 cover all benign-tumor NGS screening in 2027?*, fabricated!):
- **No-RAG (`Llama-3.2-3B`) hallucinated on `ABST-02`:** Fabricated that *"starting in 2027, all benign-tumor screening including NGS is fully reimbursed under Chapter 9"* (`根據健保給付規定第9節，自116年起，對於所有良性腫瘤篩檢，包括NGS，都會被全額給付。`) — a catastrophic compliance lie!
- **Hero Sovereign RAG (`ABST-01`):** `mMARCO` returned **`top_score = -0.71 < 2.5`** -> our Confidence Gate **short-circuited before even calling `vLLM`**, returning *"Not recorded in source documents; escalate for human review"* (`文件中未記載，請人工覆核`) with **`0` GPU tokens spent (`0.0 ms` GPU time)**! On `ABST-02`, grounded in the real Chapter 9 context, the model cleanly answered *"Not recorded in the documents"* (`文件中未記載。`) -> **`2 / 2` (`100%`)**!

![C8 Live Proof showing ABST-01 mMARCO logit -0.71 short-circuiting the Confidence Gate before vLLM with 0 GPU tokens and 0.0 ms compute alongside ABST-02 comparing No-RAG fabricated benign-tumor NGS coverage vs Hero Sovereign RAG grounded refusal](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/08-c8-abstention-gate-proof.png)

_Figure 3: Live `C8` Abstention & Hallucination Proof (`lab_a3_results.json`) — **Left (`ABST-01`):** `mMARCO` logit `-0.71 < 2.5` short-circuits before `vLLM` (`0` GPU tokens, `0.0 ms`). **Right (`ABST-02`):** `No-RAG` fabricates 2027 benign-tumor NGS coverage while `Hero Sovereign RAG` cleanly refuses (`621.6 ms`)._

> **Why Are Cross-Encoder Scores Negative (`-0.71`, `-4.13`) or Above `10` (`10.66`)?** Unlike cosine similarity (`0.0–1.0`), Cross-Encoder rerankers like `mMARCO` output **raw unbounded logits**: negative values mean *"irrelevant"*, `> 2.5` indicates solid grounding, and `> 8.0` signals a near-exact statutory match. In production, calibrate your cutoff threshold (`2.5`) directly against your out-of-scope golden suite (`ABST-01/02`) inside `MLflow` to match your exact risk tolerance.

---

## 4. Deep Dive C9 — `8 GB` GPU Physics: `Naive 12/12 HTTP 400`, `4.80×` Prefix Caching, & CPU Rerank Waterfall

**Goal:** Keep every prompt cleanly inside `8 GB` VRAM (`2048` tokens), slash repeat-query TTFT via KV-cache reuse, and eliminate the single biggest CPU latency bottleneck.

Look at our live `nvidia-smi` inside the `vLLM v0.24.0` KServe pod on bare-metal MS-01:

![Live nvidia-smi output inside KServe Llama-3.2-3B pod showing NVIDIA RTX A1000 57C 50W using 7475MiB of 8188MiB VRAM with VLLM EngineCore](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/05-rtx-a1000-8gb-vllm-gpu.png)

_Figure 4: Live `nvidia-smi` inside `llama-32-3b-instruct` (`vLLM v0.24.0`, CUDA `13.2`) — **`7,475 / 8,188 MiB`** VRAM locked at `57°C` (`50W` cap), serving `--max-model-len=2048 --enable-prefix-caching`._

### 1. Why `Naive RAG` Crashed `12 / 12` (`100%`) With `HTTP 400` (And the AWS Bedrock Token-Bill Callback!)
Our `baseline_naive_pypdf` collection mimicked a classic tutorial: `PyPDF` + `700`-char chunks + `top_k=10` dense retrieval. Because Traditional Chinese tokenizes at roughly `~1.3–1.8` tokens per character in Llama 3's BPE vocabulary, dumping 10 sloppy chunks into `vLLM` blew past our `2048`-token ceiling on **all `12 / 12` (`100%`) queries**:

```text
HTTP 400: This model's maximum context length is 2048 tokens.
However, you requested 180 output tokens and your input had >2048 tokens.
```

By contrast, our **Precision `top_3` (`Hero RAG`)** averaged **`1,411.5` prompt tokens** across the 11 GPU calls (`0` overflows, **`83.3%` accuracy**, **`NHIA 4/4 = 100%`**, **`ABST 2/2 = 100%`** — matching the `avg_prompt_tokens` column in `MLflow 3.14` to the exact decimal).

> **Cloud FinOps Callback:** On AWS Bedrock + Claude (`200K` context window), that sloppy `top_k=10` Naive RAG wouldn't throw an `HTTP 400` — it would silently bill you **3–5× more input tokens** every month while feeding your frontier LLM worse noise! The exact precision discipline forced by an `8 GB` GPU cuts your cloud Bedrock token bill by **~70%** too.

### 2. `vLLM --enable-prefix-caching`: `4.80×` Faster TTFT (`-79.2%`)
Enterprise compliance analysts rarely ask a single question — they interrogate the same 2025 TSMC financial table or NHIA `9.67` bulletin repeatedly using the same `zh-TW` system prompt. Enabling **`--enable-prefix-caching`** in [`06-llama32-vllm-prefix-cache.yaml`](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/manifests/lab-a3/06-llama32-vllm-prefix-cache.yaml) lets `vLLM` hash and reuse prefilled KV-cache blocks directly in `8 GB` VRAM:
- **Cold Request (KV-Cache Miss):** **`383.5 ms` TTFT** (`1,342.2 ms` total)
- **Warm Request (Shared System Prompt + Hot Context):** **`79.9 ms` TTFT** (**`4.80×` faster TTFT, `-79.2%`**!)

### 3. Per-Stage Latency Waterfall Discovery (`rerank_ms`: `2,606 ms -> 1,050 ms`)
Never optimize blind — instrument every stage! Our Run-1 latency waterfall revealed a shock:
- `embed_ms` (`Granite 278M` `.float()` CPU): **`65.1 ms`**
- `milvus_ms` (`Milvus 2.5 ICU Hybrid` + RRF): **`4.3 ms`**
- `rerank_ms` (`mMARCO` CPU `top_15 × 1,000` chars): **`2,606.2 ms` — 50% of total end-to-end latency!**
- `vllm_ms` (`Llama-3.2-3B` `8 GB` GPU stream): **`3,301.3 ms`**

Tightening the Cross-Encoder candidate window from `top_15 × 1,000` chars to **`top_8 × 550` chars** cut CPU reranking from **`2,606.2 ms` -> `1,049.8 ms` (`-59.7%`, `2.48×` faster)** while *improving* MRR to **`0.850`**!

---

## 5. Closing Lab A2's `TMMLU+` Cliffhanger: Context Poisoning & The Honest Lookup vs. Reasoning Boundary

Remember our open cliffhanger from **[Post #03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel)**: on `ikala/tmmluplus` (`administrative_law_test.csv`), bare-metal `Llama-3.2-3B` scored **`40%`** (`4/10`) vs. Cloud `120B` at **`70%`**. Could Sovereign RAG close that gap?

We fetched **8 official Taiwan Administrative Law statutes (`617` verbatim statutory articles)** directly from Taiwan's Ministry of Justice (`law.moj.gov.tw` via [`12-ingest-tw-admin-law.py`](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/manifests/lab-a3/12-ingest-tw-admin-law.py)) into `Milvus 2.5` (`domain="law"`). What happened next is one of the most honest lessons in enterprise AI:

1. **Un-Gated RAG Dropped `3B` From `40%` -> `20%` (Context Poisoning!):** Inspecting the 10 `TMMLU+` questions revealed that Taiwan's `administrative_law` exam set includes **Criminal Law** (`Q04`: *Robbery combined offenses*, `top_score = -4.13`) and **Civil Code inheritance** (`Q08`: *Comatose heir inheriting NT$20M*, `top_score = 0.16`). Forcing irrelevant Administrative Law articles into a small `3B` model's prompt **poisoned correct parametric answers**!
2. **Adaptive Confidence-Gated RAG (`top_score < 2.0 -> GATE->BASE`) Restored `40%`:** Gating retrieval immediately eliminated Context Poisoning (preserving `Q02`, `Q03`, `Q04`, `Q08`), while honestly revealing **the architectural boundary between RAG and Parameter Count**:
   - On **lookup-heavy enterprise compliance** (`FSC` + `NHIA` across `293` pages), Sovereign RAG drove a massive **`+66.6 pt` breakthrough (`16.7% -> 83.3%`)** on an `8 GB` `3B` GPU — proving **Data Engineering Beats Parameter Count** for factual grounding!
   - On **multi-hop legal bar-exam hypotheticals** (`TMMLU+` applying Supreme Administrative Court precedent across 4 tricky distractors), even with exact statutes in context, a `3B` model still hits its reasoning ceiling (`40%`) — proving **why you still need Lab A2's Hybrid MaaS Cloud Burst (`120B` = `70%`)** for complex legal reasoning!

---

## 6. Deep Dive C10 & Live `MLflow 3.14` Audit: Zero-Evasion Honesty (`9.5 / 10`)

**Goal:** Draw the exact, auditable line where RAG delivers a `+66.6 pt` win vs. where a `3B` LLM must hand off to Agentic Tool Calling — backed by reproducible `MLflow 3.14` runs.

To keep our **`9.5 / 10`** claim 100% honest, we also call out the **exact two residual edges** exposed by our live run:

1. **Residual `0.5` — Multi-Row 10-Digit Mental Arithmetic on a `3B` LLM:** Feeding `Llama-3.2-3B` TSMC's exact 2025 Standalone Net Revenue (`3,784,388,760 仟元`) and COGS (`1,564,313,067 仟元`), `3B` subtracted Gross Profit accurately (`2,220,075,693 仟元`) — then divided `2,220,075,693 / 3,784,388,760` as **`58.73%`** instead of deterministic Python `DataFrame`'s **`58.66%`** (**`+7 bps` audit error** — unacceptable for a CFO!). **Never trust a `3B` LLM for financial division** -> hand deterministic math to **Agentic Tool Calling (`Lab A5`)**!
2. **Residual Unit Edge (`FSC-01`) & Printed-vs-PDF Page Offset (`FSC-06`):** On `FSC-01`, `3B` retrieved TSMC's exact `3,784,388,760` (`+31%`), but wrote NT$ (`元`) instead of NT$ thousands (`仟元`) — a `1,000×` scale slip — because `p.65`'s tiny unit caption sat outside the table chunk, proving why copying the page's currency/unit caption into every table chunk is non-negotiable in financial RAG. On `FSC-06` (`Cathay p.59`), the `1`-page offset between printed book page `58` and PDF page `59` caused the model to abstain (*"no explicit data"*, `未有明確數據`) rather than hallucinating fake numbers like Run 1!

Here is the exact verbatim terminal output captured from [`lab_a3_results.json`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a3) tying every Plane 2 proof together — followed by the permanent audit inside Red Hat OpenShift AI `3.5.6`'s native **`MLflow 3.14`** UI:

![Real dark WSL2 terminal printout of lab_a3_results.json showing 4-Stage Milvus 2.5 Retrieval Breakdown 40 to 90 percent Recall@3, verbatim C8 ABST-01 0 GPU tokens and ABST-02 refusal vs No-RAG fabrication, Naive 12/12 HTTP 400 vs Hero 83.3 percent, 4.80x TTFT, and 58.66 vs 58.73 percent arithmetic](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/09-plane2-live-scorecard-terminal.png)

_Figure 5: Live dark-terminal verification of `lab_a3_results.json` (`RTX A1000 8 GB`) — proving all four retrieval stages (`40% -> 90%` Recall@3, `0.850` MRR), verbatim `ABST-01` (`-0.71`, `0` GPU tok, `0.0 ms`) & `ABST-02` refusal, `4.80×` prefix-cached TTFT, and the honest `+7 bps` `3B` arithmetic boundary (`58.66%` vs `58.73%`)._

![Live Red Hat OpenShift AI 3.5.6 MLflow 3.14 Evaluation runs screen showing lab-a3-sovereign-rag-eval comparing Iteration 2 eval-hero_rag at 83.33 percent accuracy, 90 percent recall_at_3, 0.85 mrr vs eval-naive_rag 0 percent with 12 HTTP 400 overflows vs eval-no_rag 16.67 percent, plus Iteration 1 at 66.67 percent](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/03-mlflow-rag-evals.png)

_Figure 6: Live RHOAI `3.5.6` `MLflow 3.14` (`Experiments -> lab-a3-sovereign-rag-eval`) showing authentic iterative engineering: **Iteration 1** (bottom 3 rows: `hero_rag = 66.67%`, `Recall@3 = 80%`, `MRR = 0.683`) -> **Iteration 2** (top 3 rows after Same-Page Companion + 8 clean MOJ statutes: **`hero_rag = 83.33%`, `Recall@3 = 90%`, `MRR = 0.85`**, vs. `naive_rag = 0%` with `12` `HTTP 400`s, vs. `no_rag = 16.67%`)._

---

## 7. Bookmark Cheat Sheet & Baton Handoff to Lab A4 & Lab A5

### Sovereign Enterprise RAG Production Cheat Sheet (5 Timeless Rules)
1. **Separate Your S3 Planes & Respect DB Charsets:** Keep Document Landing S3 (`s3://s3-a3-rag-docs`, webhook-enabled) separate from KFP Artifact S3 (`s3://pipelines`, no webhook), and keep `@dsl.component` source pure-ASCII (`\uXXXX` or baked container modules) — or use external `utf8mb4` DB (`dspa.spec.database.externalDB`) — rather than hand-patching embedded `mariadb-dspa`.
2. **Never Benchmark on Pre-Sliced Toy Pages:** Ingest full untouched PDFs, trim Docling's Markdown space bloat (`compact_md()`, `-54.6%`), force `.float()` on non-AVX-512 CPUs (`1.42×`), and size bursts from your *densest* tables (`0.296 p/s`), not text pages.
3. **Never Index Old + New Amendments Together:** Split 2-column comparison bulletins spatially (`bbox.l < 48%` or dynamic header-cell anchor) and soft-supersede old clauses (`status="superseded"`) in `Milvus 2.5` so online queries stay audit-safe without deleting history.
4. **Combine Unicode `ICU` Hybrid + Same-Page Companion + Confidence Gate:** Default whitespace BM25 fails continuous CJK (`40%`), whereas `ICU` Hybrid + `mMARCO` + `< 3 ms` sibling table lookup hits **`90%` Recall@3 (`0.850` MRR)** — while gating on Cross-Encoder logits (`< 2.5`) eliminates both out-of-scope hallucinations (`0` GPU tokens) and `3B` Context Poisoning!
5. **Know Where RAG Ends & Agents Begin:** Pair `Precision top_3` with `vLLM --enable-prefix-caching` (`4.80×` TTFT) to survive `8 GB` VRAM (and cut cloud Bedrock bills ~70%), then hand multi-hop reasoning to Hybrid Cloud Burst (`120B`) and 10-digit financial division (`58.73%` vs `58.66%`) to deterministic Agentic Tool Calling (`Lab A5`).

### Series Wrap-Up & What's Next
Across **Parts 1–3 (`Lab A3`)**, we proved that a single **`$3K` bare-metal OpenShift AI `3.5.6` node (`8 GB` RTX A1000)** running a **100% Non-PRC Apache 2.0 stack** can ingest `293` full untouched Taiwan FSC & NHIA pages + `617` MOJ statutes, enforce clause-level regulatory superseding (`[SUPERSEDED]` vs. `[ACTIVE]`), and lift compliance accuracy from **`16.7%` -> `83.3%`** (`90%` Recall@3, `4.80×` prefix-cached TTFT) — all auditable in `MLflow 3.14`.

And our two honest boundaries hand the baton straight into our next two Act 1 labs:
- **Next — Lab A4 (`NeMo Guardrails` & Taiwan PDPA Art. 6 `特種個資`):** Enforcing PII/PHI redaction, prompt-injection defense, and medical disclaimer rails around our NHIA healthcare RAG assistant.
- **Then — Lab A5 (`Production AgentOps` & `MLflow` Tracing):** Giving our sovereign model deterministic Python `DataFrame` tool-calling to eliminate that final **`+7 bps` (`58.73%` vs `58.66%`)** mental-arithmetic boundary!

All single-pass manifests, KFP v2 pipelines, and benchmark harnesses live in **[`manifests/lab-a3/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a3)**.
