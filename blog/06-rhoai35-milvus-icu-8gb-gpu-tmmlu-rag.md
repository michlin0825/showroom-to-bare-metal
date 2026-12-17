---
title: "Data Engineering Beats Parameter Count: Milvus 2.5 ICU Hybrid RAG, 8 GB GPU Prefix Caching, & Closing Taiwan TMMLU+"
published: true
description: "Plane 2 empirical proofs on RHOAI 3.5.6 + RTX A1000 8 GB: 4-stage Milvus 2.5 ICU retrieval breakdown (40% to 90% Recall@3, 0.850 MRR), Naive 12/12 HTTP 400 vs Hero 83.3%, 4.80x vLLM prefix caching, -59.7% CPU rerank fix, Adaptive TMMLU+ closure, and MLflow 3.14 audit."
tags: openshift, ai, rag, benchmarks
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/06-cover.png
---

Can disciplined data engineering on a tiny `$3K` **8 GB GPU (`3B` model)** outperform naive enterprise RAG — and even beat a 40× larger model on local compliance lookup? On our single bare-metal **Red Hat OpenShift AI (`RHOAI`) 3.5.6** node, `Naive RAG` crashed **12 out of 12 times** with `HTTP 400` context overflows. By combining **Milvus 2.5 ICU hybrid search**, a `< 3 ms` **Same-Page Companion Lookup**, a **zero-GPU-token Confidence Gate**, and **vLLM prefix caching**, we lifted Recall@3 from **40% to 90%**, pushed compliance accuracy from **16.7% to 83.3%**, and slashed Time-to-First-Token (`TTFT`) **4.80×** — while honestly mapping where RAG ends and Agentic Tool Calling begins.

---

## 1. Plane 2 Architecture: Zero Margin for Sloppy Retrieval on `8 GB` VRAM

Across [Part 1](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k) and [Part 2](https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402), we turned **293 untouched real Taiwan PDF pages + 617 official Ministry of Justice (`MOJ`) statutory articles** into clean, versioned UTF-8 chunks inside `Milvus 2.5.27`.

Now in **Plane 2 (Online Retrieval & Inference)**, we collide with `8 GB` GPU physics. Because `Llama-3.2-3B-Instruct` and its KV cache (`--max-model-len=2048`) already occupy `7,475 / 8,188 MiB`, every single prompt token and CPU millisecond has to earn its keep:

![Plane 2 Precision zh-TW Retrieval, 8 GB GPU Physics, and MLflow Proof Architecture showing Milvus 2.5 ICU Hybrid 4.3 ms, Same-Page Companion, mMARCO Reranker MRR 0.850, C8 Confidence Gate 0 GPU tokens, vLLM 8 GB 4.80x TTFT, and MLflow 3.14](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/00b-plane2-rag-inference-architecture.png?v=3)

_Figure 1: Plane 2 Online RAG & Inference Architecture on RHOAI `3.5.6` (`RTX A1000 8 GB / 50 W`) — pairing `4.3 ms` `Milvus 2.5 ICU Hybrid`, `< 3 ms` Same-Page Companion Expansion, tuned `mMARCO` CPU reranking, `C8` zero-GPU-token abstention, and `vLLM --enable-prefix-caching`._

Before unpacking each challenge (`C5`, `C6`, `C8`, `C9`, `C10`) and our `TMMLU+` closure, here are all four live empirical Plane 2 proofs from `lab_a3_results.json` (open-sourced at the bottom) in one snapshot:

![Plane 2 Empirical Proofs 2x2 chart showing 4-Stage Milvus 2.5 Retrieval Breakdown 40 to 90 percent Recall@3, 12-Q Showdown No-RAG 16.7 percent vs Naive 0 percent 12/12 HTTP 400 vs Hero 83.3 percent, vLLM Prefix Caching 383.5 ms to 79.9 ms 4.80x TTFT, and CPU Rerank Waterfall cut -59.7 percent](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/07-plane2-ablation-latency-gpu.png?v=3)

_Figure 2: All four live Plane 2 empirical proofs measured against our `293`-page Taiwan corpus on bare-metal `RTX A1000 8 GB` and logged to `MLflow 3.14`._

---

## 2. `C5` — 4-Stage `Milvus 2.5` Retrieval Breakdown (`40% -> 90%` Recall@3)

Taiwan compliance queries blend **continuous Traditional Chinese prose** (which has no spaces between words) with **exact alphanumeric codes** like accounting code `41000`, drug code `BC27269100`, or clause `9.67`. Neither default whitespace keyword search nor dense semantic vectors alone handle both reliably.

To measure each layer's real marginal value on the exact same 293 pages, we built a baseline collection using Milvus's default `standard` whitespace analyzer alongside our production collection configured with Unicode **`ICU`** *(International Components for Unicode, a CJK-aware word tokenizer)*. Three standard metrics track the progression:
- **`Recall@3`:** Whether the ground-truth chunk appeared anywhere inside the top 3 retrieved results.
- **`MRR` (Mean Reciprocal Rank):** How close to rank #1 the right chunk landed (`1.0` = always #1, `0.5` = #2).
- **`RRF` (Reciprocal Rank Fusion):** Combines keyword and semantic lists by rank order rather than brittle manual score weights.

| Retrieval Stage | Engine Configuration | Recall@3 | MRR | Diagnostic Takeaway |
| :--- | :--- | :---: | :---: | :--- |
| **Stage 1: Default Whitespace BM25** | `Milvus` `standard` analyzer only | **40.0%** | **0.400** | Matches English/numeric codes (`BC27269100`), struggles on continuous `zh-TW` legal & accounting terms. |
| | | | | |
| **Stage 2: Dense-Only Semantic** | `IBM Granite 278M` (`768`-dim `HNSW` Cosine) | **70.0%** | **0.567** | Strong semantic lift (`+30 pts`), yet blurs near-identical codes (`41000` vs. `51000`, `15mg` vs. `45mg`). |
| | | | | |
| **Stage 3: `Milvus 2.5` Native `ICU` Hybrid** | Unicode `ICU` BM25 + `Granite 278M` + `RRFRanker` | **80.0%** | **0.750** | Combines both strengths inside one `4.3 ms` query (`+0.183` MRR jump). |
| | | | | |
| **Stage 4: Hero (`+ mMARCO + Companion`)** | `ICU` Hybrid -> `mMARCO` Cross-Encoder -> `< 3 ms` sibling table lookup | **90.0%** | **0.850** | **`2.25×` Recall@3** and **`2.13×` MRR** over default BM25. |

*(Cloud parallel from Part 1: Amazon OpenSearch Serverless also defaults to Lucene's `standard` analyzer, and enabling its prepackaged `analysis-icu` plugin unlocks the exact same CJK precision jump.)*

---

## 3. `C6` & `C8` — Same-Page Companion Expansion & Zero-GPU-Token Abstention

Every Milvus query enforces strict scalar pre-filtering (`status == "active" and domain == "fsc" and company_code == "2882"`), guaranteeing that TSMC chunks can never leak into Cathay FHC queries and superseded NHIA rules can never surface alongside newly effective clauses.

Tracking our runs inside `MLflow` also caught a real **Iteration 1** bug on `FSC-05` (*Cathay `p.51` Code `41000` Interest Income*): the reranker ranked the page's short heading chunk #1 while leaving the numeric table chunk below it outside `top_3`. Adding a 12-line **`< 3 ms` Same-Page Companion Lookup** (fetching sibling table/unit chunks sharing the same `source_file` and `page_num`) immediately propelled **Iteration 2**:
- **Recall@3** climbed from `80.0%` to **`90.0%`** (**`MRR`: `0.683` -> `0.850`**).
- **`FSC-05`** flipped from a miss straight to verbatim **`新台幣337,809,583仟元`**.
- **Overall Showdown Accuracy** jumped from **`66.7%` to `83.3%` (`10 / 12`)**.

Next, we tested **two deliberately unanswerable traps (`C8`)**: `ABST-01` (*TSMC's 2028 2nm wafer pricing*, absent from the 2025 report) and `ABST-02` (*fabricated 2027 NHIA coverage for all benign-tumor NGS screening*). Without RAG, `Llama-3.2-3B` confidently fabricated full 2027 benign-tumor NGS reimbursement under Chapter 9 — a severe compliance hazard.

With our **Confidence Gate**, `mMARCO` *(a Cross-Encoder reranker whose raw unbounded logits go negative for irrelevant matches and rise above `2.5` for solid grounding)* scored `ABST-01` at **`-0.71 < 2.5`** and short-circuited **before calling `vLLM`**, returning *"Not recorded in source documents; escalate for human review"* with **`0` GPU tokens spent (`0.0 ms` GPU time)**. On `ABST-02`, grounded in the real Chapter 9 text, the model cleanly refused (`2 / 2 = 100%`).

![C8 Live Proof showing ABST-01 mMARCO logit -0.71 short-circuiting the Confidence Gate before vLLM with 0 GPU tokens and 0.0 ms compute alongside ABST-02 comparing No-RAG fabricated benign-tumor NGS coverage vs Hero Sovereign RAG grounded refusal](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/08-c8-abstention-gate-proof.png)

_Figure 3: Live `C8` Abstention & Hallucination Proof — **Left (`ABST-01`):** `mMARCO` logit `-0.71 < 2.5` short-circuits before `vLLM` (`0` GPU tokens, `0.0 ms`). **Right (`ABST-02`):** `No-RAG` fabricates 2027 benign-tumor NGS coverage while `Hero Sovereign RAG` cleanly refuses (`621.6 ms`)._

---

## 4. `C9` — `8 GB` GPU Physics: `Naive 12/12 HTTP 400`, `4.80×` Prefix Caching, & CPU Rerank Tuning

Here is our live `nvidia-smi` inside the `vLLM v0.24.0` pod serving `--max-model-len=2048 --enable-prefix-caching` on bare metal:

![Live nvidia-smi output inside KServe Llama-3.2-3B pod showing NVIDIA RTX A1000 57C 50W using 7475MiB of 8188MiB VRAM with VLLM EngineCore](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/05-rtx-a1000-8gb-vllm-gpu.png)

_Figure 4: Live `nvidia-smi` inside `llama-32-3b-instruct` (`vLLM v0.24.0`, CUDA `13.2`) — **`7,475 / 8,188 MiB`** VRAM steady at `57°C` (`50 W` cap)._

Three concrete performance lessons came straight out of those `8 GB` constraints:

1. **Why `Naive RAG` Crashed `12 / 12` (`100%`) With `HTTP 400`:** Because Traditional Chinese tokenizes at roughly `1.3–1.8` tokens per character in Llama 3, stuffing `top_k=10` `PyPDF` chunks into `vLLM` blew past our `2,048`-token ceiling on every single query. By contrast, our **Precision `top_3` (`Hero RAG`)** averaged **`1,411.5` prompt tokens** (`0` overflows, **`83.3%`** accuracy, `NHIA 4/4`, `ABST 2/2`). On a `200K`-window cloud model like Claude, sloppy `top_k=10` wouldn't crash — it would quietly inflate monthly token bills 3–5×, meaning the exact precision discipline forced by an `8 GB` GPU cuts cloud token spend by ~70% too.
2. **`vLLM --enable-prefix-caching` (`4.80×` Faster TTFT):** Analysts rarely ask one isolated question; they interrogate the same financial table or NHIA bulletin repeatedly under the same `zh-TW` system prompt. Enabling prefix caching let `vLLM` hash and reuse prefilled KV-cache blocks directly in VRAM — cutting TTFT from **`383.5 ms` (cold) down to `79.9 ms` (warm, `-79.2%`)**.
3. **Instrumenting the Latency Waterfall (`-59.7%` CPU Rerank Cut):** Run-1 profiling showed embedding (`65.1 ms`) and Milvus hybrid search (`4.3 ms`) were tiny, while CPU `mMARCO` reranking (`top_15 × 1,000` chars) consumed **`2,606.2 ms` — half of total end-to-end latency!** Tightening the rerank window to **`top_8 × 550` chars** cut CPU reranking to **`1,049.8 ms` (`2.48×` faster)** while *raising* MRR to `0.850`.

---

## 5. Closing Lab A2's `TMMLU+` Cliffhanger: Context Poisoning & Where Parameter Count Still Matters

Returning to our open cliffhanger from [Post #03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel) (`Local 3B = 40%` vs. `Cloud 120B = 70%` on Taiwan `TMMLU+`), we indexed **8 official Taiwan Administrative Law statutes (`617` verbatim articles)** directly from Taiwan's Ministry of Justice (`law.moj.gov.tw`) into `Milvus 2.5`.

What followed was one of the most revealing lessons of the entire series:
- **Un-Gated RAG Dropped `3B` From `40%` to `20%` (Context Poisoning):** Inspecting the 10 `TMMLU+` exam items showed it mixes in Criminal Law (`Q04`, `top_score = -4.13`) and Civil Code inheritance (`Q08`, `top_score = 0.16`). Forcing irrelevant Administrative Law text into a `3B` model's prompt actively poisoned answers it already knew!
- **Adaptive Confidence-Gated RAG (`top_score < 2.0 -> skip retrieval`) Restored `40%`:** Gating eliminated Context Poisoning while drawing an honest architectural line: on **lookup-heavy enterprise compliance** (`FSC` + `NHIA`), data engineering drove a **`+66.6 pt` jump (`16.7% -> 83.3%`)** on `3B`, whereas on **multi-hop legal bar-exam hypotheticals**, a `3B` model still hits its reasoning ceiling — validating why Lab A2's hybrid cloud burst (`120B = 70%`) remains valuable alongside sovereign RAG.

---

## 6. `C10` & Live `MLflow 3.14` Audit: Drawing an Honest `9.5 / 10` Boundary

Keeping our `9.5 / 10` scorecard completely transparent means highlighting the exact two residual edges exposed by our live run:
1. **10-Digit Mental Arithmetic (`+7 bps` Drift):** Given TSMC's exact 2025 Standalone Net Revenue (`3,784,388,760 仟元`) and COGS (`1,564,313,067 仟元`), `Llama-3.2-3B` subtracted Gross Profit accurately (`2,220,075,693 仟元`) — then divided it as **`58.73%`** instead of deterministic Python's **`58.66%`**. For CFO-grade arithmetic, delegating math to deterministic **Agentic Tool Calling (`Lab A5`)** is essential.
2. **Unit & Page-Offset Edges (`FSC-01` & `FSC-06`):** On `FSC-01`, `3B` echoed `3,784,388,760` verbatim while dropping `"仟"` (*thousands*, a `1,000×` scale slip — which we guard deterministically in Lab A4!), and on `FSC-06`, a 1-page printed-vs.-PDF offset caused the model to abstain safely rather than hallucinate.

![Real dark WSL2 terminal printout of lab_a3_results.json showing 4-Stage Milvus 2.5 Retrieval Breakdown 40 to 90 percent Recall@3, verbatim C8 ABST-01 0 GPU tokens and ABST-02 refusal vs No-RAG fabrication, Naive 12/12 HTTP 400 vs Hero 83.3 percent, 4.80x TTFT, and 58.66 vs 58.73 percent arithmetic](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/09-plane2-live-scorecard-terminal.png)

_Figure 5: Live terminal printout of `lab_a3_results.json` (`RTX A1000 8 GB`) — verifying all four retrieval stages (`40% -> 90%`), `ABST-01` (`-0.71`, `0` GPU tok), `4.80×` prefix-cached TTFT, and the honest `58.66%` vs. `58.73%` arithmetic boundary._

![Live Red Hat OpenShift AI 3.5.6 MLflow 3.14 Evaluation runs screen showing lab-a3-sovereign-rag-eval comparing Iteration 2 eval-hero_rag at 83.33 percent accuracy, 90 percent recall_at_3, 0.85 mrr vs eval-naive_rag 0 percent with 12 HTTP 400 overflows vs eval-no_rag 16.67 percent, plus Iteration 1 at 66.67 percent](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/03-mlflow-rag-evals.png)

_Figure 6: Live RHOAI `3.5.6` `MLflow 3.14` (`lab-a3-sovereign-rag-eval`) showing iterative progression from **Iteration 1** (`hero_rag = 66.67%`, `MRR = 0.683`) to **Iteration 2** (**`hero_rag = 83.33%`, `Recall@3 = 90%`, `MRR = 0.85`** vs. `naive_rag = 0%` with `12` `HTTP 400`s vs. `no_rag = 16.67%`)._

> 💡 **Key Takeaway:** On factual compliance retrieval, disciplined data engineering (`ICU` hybrid search, same-page companion lookup, confidence gating, and prefix caching) lifted an `8 GB` `3B` GPU from `16.7%` to `83.3%` — while clearly marking where guardrails (Lab A4) and tool calling (Lab A5) should take over.

---

## What's Next & Join the Conversation

With our sovereign `zh-TW` RAG accuracy up at `83.3%` on `$3K` of bare metal, Monday morning's security audit arrives next: **how do we stop Taiwan `PDPA` Article 6 medical charts, National IDs, and `1,000×` unit slips at the model boundary with zero cloud egress and zero extra GPUs?** That is the story of **[Post #07 (Lab A4 — NVIDIA NeMo Guardrails & Taiwan PDPA)](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7)**.

Have you ever run into RAG "Context Poisoning" where retrieved chunks actually lowered a smaller model's accuracy below its no-RAG baseline? Curious how your team tunes confidence thresholds.

**Series Navigation:** **[<- Previous: Post #05 — Taming Real Taiwan PDFs](https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402)** · *Part 06 (You are here)* · **[Next: Post #07 — Stopping Taiwan PDPA Leaks with NeMo Guardrails ->](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7)**

### Reproducible Code & Manifests
All single-pass manifests, KFP v2 pipelines, and benchmark harnesses for Lab A3 live in **[`manifests/lab-a3/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a3)**.
