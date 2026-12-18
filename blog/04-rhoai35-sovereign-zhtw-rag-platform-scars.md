---
title: "Building Sovereign zh-TW RAG on OpenShift AI 3.5: AWS Bedrock Reality Check, 5 Bare-Metal Scars, & KFP v2 Burst Sizing"
published: true
description: "Adapting Red Hat Summit 2026 RAG to a 100% Non-PRC zh-TW stack on RHOAI 3.5.6 + Milvus 2.5.27: verified AWS Bedrock vs sovereign reality check, mariadb-dspa latin1 byte trace, AVX2 bfloat16 fix, and 1,800-company FSC burst math."
tags: openshift, ai, rag, kubernetes
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/04-cover.png
---

Even scaling an LLM 40× — from a local 3B model to a 120B frontier cloud model — still left a **30% error rate** on Traditional Chinese Taiwan statutory law (40% vs. 70% on Taiwan's TMMLU+ benchmark). For regulated banks and hospitals, closing that gap with public cloud APIs runs straight into data sovereignty walls, while buying a $300K multi-GPU rack is out of reach for departmental pilots.

In this walkthrough, we built an event-driven, **100% Non-PRC Sovereign RAG** ingestion platform on a single $3K bare-metal **Red Hat OpenShift AI (RHOAI) 3.5.6** node — comparing it honestly against AWS Bedrock, solving five real bare-metal control-plane surprises declaratively, and sizing a **1,800-company Taiwan filing burst**.

*(Part 04 of our ["Showroom to Bare Metal"](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) series and Part 1 of our 3-part Sovereign RAG deep dive — written to stand completely on its own.)*

---

## 1. Real Taiwan Stakes: Why Sovereignty and CapEx Collide

Every spring between **April and June**, Taiwan's Financial Supervisory Commission (**FSC**, 金管會) requires roughly **1,800 listed and OTC companies** to publish audited annual reports (股東會年報). At around 100 pages each, that wave drops **~180,000 dense Traditional Chinese pages** packed with multi-header tables, Republic of China (ROC) calendar years *(ROC year + 1911 = Western year, so 民國114年 = 2025)*, and scanned CPA audit opinions onto financial analysts' desks.

Meanwhile, Taiwan hospitals operate under the **National Health Insurance Administration** (**NHIA**, 健保署). Hospitals dispense high-cost cancer drugs up front — often exceeding NT$100K per patient per month — and claim reimbursement afterward against monthly-amended **Drug Reimbursement Rules (藥品給付規定)**. If an AI assistant misquotes a repealed clause or blends a neighboring drug's duration cap, auditors reject the claim (**NHI Claim Clawbacks**, 健保核刪) and the hospital eats the entire cost. Conversely, citing a repealed restriction forces an eligible cancer patient to pay out of pocket unnecessarily.

That leaves regulated Taiwan teams squeezed between two real walls:
- **The Sovereignty & Supply-Chain Wall:** Unreleased corporate filings and **Taiwan Personal Data Protection Act (PDPA) Article 6** health data (特種個資) cannot simply be shipped to public cloud APIs — and regulated Taiwan procurement also enforces strict **Non-PRC** *(non-People's Republic of China)* **AI supply-chain rules**, excluding weights and tools such as Qwen, DeepSeek, `BAAI/bge`, and PaddleOCR.
- **The GPU Budget Wall:** Departmental pilots and regional clinics rarely hold a half-million-dollar 8× H100 budget. They need an architecture that runs credibly on a **single $3K bare-metal Single-Node OpenShift host (Intel i9-13900HK + 1× 8 GB NVIDIA RTX A1000 GPU)** today while scaling out unchanged on the exact same OpenShift manifests during peak spring bursts.

---

## 2. The Sovereign Ingestion Blueprint (Plane 1)

Conceptually, enterprise RAG separates into two distinct planes: **Plane 1 (Offline Ingestion)** turns messy raw PDFs into clean, versioned searchable chunks whenever a new filing lands, while **Plane 2 (Online Retrieval & Inference)** answers live user questions with strict latency and VRAM budgets.

Here in **Part 1**, we build the complete **Plane 1** platform — adapting Red Hat Summit 2026's English RAG workshop (`rhpds/intelligent-apps-python-rag-showroom` + `lb1768-intelligent-apps-rag-automation`) into a 100% Non-PRC zh-TW stack on bare-metal OpenShift 4.20 + RHOAI 3.5.6. Two core OpenShift AI engines anchor this plane:
- **KFP v2** *(Kubeflow Pipelines / Data Science Pipelines)*: OpenShift AI's Kubernetes-native batch orchestrator that runs multi-step PDF parsing, OCR, and embedding jobs in isolated ephemeral pods.
- **MLflow 3.14**: OpenShift AI's built-in experiment audit ledger, recording repeatable ingestion metrics and retrieval evaluations.

![Plane 1 Event-Driven Sovereign zh-TW Ingestion Architecture on Red Hat OpenShift AI 3.5.6 showing separate Document Landing S3 vs KFP Artifact S3, MinIO webhook, mariadb-dspa latin1, 4-step KFP v2 DAG, and Milvus 2.5.27 UTF-8](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/00a-plane1-ingestion-architecture.png?v=2)

_Figure 1: Plane 1 Sovereign Ingestion Architecture on RHOAI 3.5.6 — separating **Document Landing S3 (`s3://s3-a3-rag-docs`)** from **KFP Artifact S3 (`s3://pipelines`)** and isolating **`mariadb-dspa` (`latin1` metadata)** from **native UTF-8 Milvus 2.5.27**._

Across our 3-part Sovereign RAG arc, **Part 1 (this post)** hardens the platform and burst sizing; **[Part 2 (Post #05)](https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402)** zooms into 293 real untouched Taiwan PDF pages; and **[Part 3 (Post #06)](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4)** proves Plane 2 hybrid retrieval, 8 GB GPU physics, and Taiwan **TMMLU+** *(Taiwan Massive Multitask Language Understanding Plus)* closure.

---

## 3. Cloud-to-Sovereign Reality Check: What AWS Bedrock Absorbs (And What Still Breaks There)

Having spent years architecting cloud workloads on AWS, our honest mid-build reflection was simple: why did half of these database charset, CPU instruction, and context-window hurdles never appear when building RAG on Amazon Bedrock + Claude?

Verified directly against official AWS documentation, the answer splits cleanly into **two halves**: infrastructure friction that hyperscalers absorb behind the scenes, and Taiwan zh-TW document traps that still demand custom data engineering even on AWS.

| Engineering Area | Verified AWS Bedrock / OpenSearch Reality | Sovereign On-Premises RHOAI 3.5.6 Parallel |
| :--- | :--- | :--- |
| **Control Plane & Context Cushion** | Managed UTF-8 control planes, managed GPU embed/rerank, and **200K-token Claude windows** — sloppy `top_k=10` retrieval rarely crashes, instead inflating monthly token bills 3–5×. | On an 8 GB bare-metal GPU (2,048 tokens), we own every DB charset, CPU instruction set (AVX2), and VRAM cap — and the Precision top-3 discipline required here also cuts cloud token bills by ~70%. |
| | | |
| **Complex Tables & Scanned PDFs** | Bedrock KB's **free Default Parser extracts raw text only**. Dense FSC tables or scanned CPA reports require paid **Bedrock Data Automation** or **FM as a Parser** (billed per page or per token across 180,000 burst pages). *(Textract Core does support zh-TW for text, tables, layout, and signatures, while forms/queries/handwriting remain unsupported.)* | In sovereign or air-gapped environments, open-source **Docling TableFormer + Tesseract 5 (`chi_tra+eng`, Apache 2.0)** runs 100% locally inside KFP v2 with zero per-page SaaS fees. |
| | | |
| **Chinese Lexical Search** | Amazon OpenSearch Serverless defaults to Lucene's `standard` analyzer (per-character CJK splits) and **prepackages `analysis-icu` (`icu_analyzer`)** while blocking custom plugins like `IK`/`HanLP`. Leaving defaults untouched degrades zh-TW precision silently. | **Exact architectural twin:** Milvus 2.5 also defaults to `standard` (40% Recall@3 — target chunk in top 3) and jumps to **80% (90% with reranking + sibling-table lookup)** once `analyzer_params={"tokenizer": "icu"}` *(International Components for Unicode)* is enabled. |
| | | |
| **Partial Clause Amendments** | Bedrock KB syncs incrementally **at the file (S3 object) level**. It does not natively drop the legacy right-hand column of a 2-column NHIA amendment table or supersede a single clause (9.67) inside a separate 109-page PDF. | On RHOAI, we handle this deterministically with **`kfp-s3-webhook` + Docling spatial filter (left bounding-box edge `bbox.l < 48%` of page width) + Milvus 2.5 clause-level `status="superseded"`**. |

When regulated workloads move on-premises, enterprises tend to succeed fastest by mirroring the cloud's separation of duties internally: an **AI Platform Engineering team** *(Part 1 — this post)* hardens OpenShift AI, databases, S3, Milvus, vLLM, and Non-PRC base images once, freeing the **AI Application & Domain team** *(Parts 2–3)* to focus entirely on financial tables, medical amendments, and retrieval quality.

---

## 4. Honesty Scorecard & Our 5-Layer Non-PRC Stack

Stepping back across the 10 real Taiwan enterprise RAG hurdles (C1–C10 — spanning multi-header spreads, detached units, 0-byte scans, nested drug rules, CJK search, cross-entity isolation, 2-column amendments, abstention, 8 GB context limits, and 10-digit math, mapped in detail in Part 2), it helps to look honestly at how far open-source tooling has come:

| Era / Stack | Score on 10 Taiwan RAG Hurdles | Honest Engineering Reality |
| :--- | :---: | :--- |
| **2024 Baseline** (PyPDF + all-MiniLM + Dense-Only) | **~1–2 / 10** | Flattens tables, yields 0 bytes on scans, misses CJK codes, serves stale rules, overflows 8 GB context. |
| | | |
| **Late 2025 Point Tools** | **~4–5 / 10** | Required hand-gluing standalone tools, and popular zh-TW stacks leaned on PRC weights (`BAAI/bge`, PaddleOCR, Qwen). |
| | | |
| **Out-of-the-Box RHOAI 3.5 English Showroom** | **~4–5 / 10** | Strong English KFP + Docling foundation, yet trips on zh-TW (`mariadb` `latin1`, Milvus 2.3, all-MiniLM, borderless NHIA tables, CPU `bfloat16`). |
| | | |
| **Our Integrated Sovereign RAG Stack (LIVE)** | **9.5 / 10** | Solves C1–C9 end-to-end on $3K bare metal with 100% Non-PRC, commercial-safe open-source components; the honest 0.5 gap is 10-digit 3B mental arithmetic (e.g., 58.73% estimated vs. 58.66% exact margin -> deterministic Model Context Protocol (MCP) tool calling in [Post #08](https://dev.to/michlin0825/debugging-silent-http-200-failures-in-enterprise-ai-agents-mlflow-314-tracing-langgraph-mcp-4pmp)). |

Because Red Hat's upstream English workshop ships dense-only Milvus v2.3.10, we upgraded to **Milvus v2.5.27** (100m CPU request / 2-vCPU limit, OpenShift non-root `restricted-v2` SCC safe, local LVMS NVMe PVC). That single upgrade unlocked **native BM25 keyword scoring + built-in Unicode ICU CJK tokenization + server-side `RRFRanker`** *(Reciprocal Rank Fusion)* inside one pod.

Every single layer of our stack passed a strict **Non-PRC + commercial-safe** audit:
1. **Generator LLM:** Llama-3.2-3B-Instruct — Meta US weights packaged as a Red Hat OCI ModelCar container image, identical to [Post #03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel) for apples-to-apples proof on our 8 GB GPU.
2. **Multilingual Embedder:** `ibm-granite/granite-embedding-278m-multilingual` (IBM US, Apache 2.0, 768-dim).
3. **Cross-Encoder Reranker:** `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` (HuggingFace/UKPLab, Apache 2.0 — explicitly avoiding non-commercial `CC-BY-NC-4.0` rerankers).
4. **OCR Engine:** Tesseract 5 (`chi_tra` + `eng`, Apache 2.0 — replacing RapidOCR / PaddleOCR).
5. **CJK Lexical Tokenizer:** Milvus 2.5 native Unicode `icu` (`lowercase`, `removepunct`).

---

## 5. Splitting S3 Data Planes (And Replacing a 4-vCPU Kafka Stack With 25m CPU)

A common early pitfall with Kubeflow Pipelines on OpenShift AI is treating MinIO S3 as one shared bucket. If raw incoming PDFs and intermediate pipeline artifacts land in the same bucket, every KFP step output can re-trigger the ingestion webhook in an infinite loop.

In `03-minio-s3-and-buckets.yaml`, our single MinIO endpoint cleanly isolates two data planes:

| MinIO S3 Bucket | Architectural Role | What Lives Inside | Webhook Trigger? |
| :--- | :--- | :--- | :--- |
| **`s3://s3-a3-rag-docs`** | **Document Landing Repository** (Application Plane) | Untouched enterprise PDFs partitioned by domain prefix (`fsc/`, `nhia/`). | **YES** (`s3:ObjectCreated:Put` `*.pdf` -> `kfp-s3-webhook` -> KFP v2) |
| | | | |
| **`s3://pipelines`** | **KFP v2 Artifact Store** (Execution Plane) | Step-to-step intermediate artifacts (`chunks_artifact`, `stats_json`, scalar `metrics`). | **NO** (wired strictly to `dspa.spec.objectStorage.externalStorage`) |

To keep our 8 vCPU node lean, `07-kfp-s3-webhook.yaml` swaps a 4+ vCPU Kafka + Knative stack for a **25m-CPU Python stdlib webhook bridge**. MinIO buffers incoming webhook events in a local disk-backed queue (`QUEUE_LIMIT=1000`), so filing spikes never drop silently. For edge, SMB, and departmental clusters this bridge is ideal; in multi-node production, swapping single-node MinIO for HA Red Hat OpenShift Data Foundation (ODF/Ceph) or enterprise S3 — and promoting to Red Hat Streams for Apache Kafka + KEDA once uploads exceed 100+/sec or need multi-consumer fan-out (RAG + DLP + archival) — requires zero changes to the KFP v2 pipeline itself.

---

## 6. Five Real RHOAI 3.5.6 Bare-Metal Surprises (Solved Declaratively)

Deploying the full event-driven pipeline onto real zh-TW filings surfaced five concrete bare-metal control-plane issues — each fixed cleanly in Git with zero live pod hot-patching.

### 1. The Showstopper: mariadb-dspa latin1 vs. zh-TW KFP v2 (Error 1366)

The moment we uploaded `fsc/tsmc-2330-2025-annual.pdf`, `ds-pipeline-api-server` failed with:

```text
Error 1366 (22007): Incorrect string value: '\xE9\xA0\x98\xE5\x9F\x9F...'
for column `mlpipeline`.`run_details`.`PipelineRuntimeManifest` at row 1
```

Decoding those six hex bytes revealed the exact Traditional Chinese word **領域** (*domain*) sitting inside our `@dsl.component` Python code. Crucially, **`mariadb-dspa` never stores our PDFs, chunks, or vectors** — those live as native UTF-8 in MinIO and Milvus 2.5. MariaDB stores only KFP v2 control-plane metadata, including the component source code embedded in `PipelineRuntimeManifest`, whose default charset in RHOAI's embedded MariaDB is **`latin1` (`ISO-8859-1`)** *(a single-byte Western European charset that rejects 3-byte UTF-8 Chinese characters)*.

Rather than manually running ALTER TABLE on an Operator-managed database pod (which creates undocumented drift), we kept `@dsl.component` string literals in pure 7-bit ASCII Unicode escapes (`\u9818\u57df`) inside `10-compile-kfp-pipeline.py`. Tracing that exact word across all five hops proves every downstream store still holds authentic UTF-8 Chinese:

| Pipeline Hop / Storage Layer | Charset / Format | Exact Value for 領域 | Why It Works |
| :--- | :--- | :--- | :--- |
| **1. `10-compile-kfp-pipeline.py` (Git)** | 7-bit ASCII (12 bytes) | `\u9818\u57df` | Standard Python string-literal Unicode escape. |
| | | | |
| **2. `mariadb-dspa` (`PipelineRuntimeManifest`)** | `latin1` (ASCII `< 0x7F`) | `\\u9818\\u57df` | Every byte stays `< 0x7F` -> HTTP 200 cleanly. |
| | | | |
| **3. KFP Worker Pod (`ephemeral_component.py`)** | Python 3.12 Unicode `str` | 領域 (`U+9818`, `U+57DF`) | Python's parser decodes `\u9818\u57df` back to Chinese at startup. |
| | | | |
| **4. `s3://pipelines` & Milvus 2.5 (`VARCHAR`)** | **Native UTF-8** (6 bytes) | `[領域:FSC \| 對象:2882 \| ...]` | Stored as real UTF-8 Traditional Chinese. |
| | | | |
| **5. Milvus ICU, Granite 278M, Llama-3.2-3B** | **Native UTF-8 zh-TW** | 領域 | Every tokenizer, embedder, and LLM reads native Chinese. |

For production clusters beyond a lab, teams have three clean options: pure-ASCII `\uXXXX` escapes (our portable lab choice, paired with ASCII-slugged S3 object keys), baking UTF-8 helper modules directly into the worker container image so CJK source never touches MariaDB, or configuring Red Hat's officially supported external `utf8mb4` database (`dspa.spec.database.externalDB`) — which is also required if users upload raw non-ASCII filenames (such as `台積電年報.pdf`) as pipeline run parameters.

### 2. IBM Granite 278M CPU bfloat16 Stall + Docling Whitespace Bloat (54.6% Cut)

Our first full 92-page TSMC ingestion stalled past 20 minutes during embedding because two hidden issues compounded. First, Intel's i9-13900HK lacks AVX-512 BF16 instructions, forcing Granite 278M's default `torch.bfloat16` (16-bit Brain Floating Point) weights into slow scalar emulation. Casting weights with `.float()` to native AVX2 `float32` and setting `max_seq_length = 384` — trimming from 512 cuts quadratic CPU attention cost — immediately ran **1.42× faster** (4.35 s -> 3.07 s per 16-chunk batch). Second, Docling pretty-printed roughly 480,000 padding spaces across 97 TSMC Markdown tables (728K chars vs. 243K real text -> 1,412 bloated chunks); a 3-line `compact_md()` normalizer collapsed TSMC from **1,412 down to 641 clean chunks (54.6% less bloat)**.

### 3. Scheduled-Workflow Pod Timezone Crash

Setting `cronScheduleTimezone: Asia/Taipei` in DSPA v1 *(DataSciencePipelinesApplication)* sent `ds-pipeline-scheduledworkflow-dspa` into `CrashLoopBackOff` because RHOAI's minimal Go container omits `/usr/share/zoneinfo` (`tzdata`). Switching to `cronScheduleTimezone: UTC` (`05-dspa-kfp-v2.yaml`) brought the pod to `1/1 Running` in 20 seconds.

### 4. Bare-Metal Internal Image Registry (Removed) + Fedora 40 Worker Build

On `platform: none` SNO *(bare-metal Single-Node OpenShift with no cloud-provider storage)*, ClusterOperator `co/image-registry` reports `Available=True` even while `managementState: Removed`, causing `BuildConfig/rag-worker` to fail with `InvalidOutput`. Provisioning a 20 Gi LVMS PVC (`08a-enable-internal-registry.yaml`) and switching `configs.imageregistry` to `Managed` + `Recreate` *(the rollout strategy required for single-node `ReadWriteOnce` PVCs)* resolved it cleanly. Pinning our worker image (`08-rag-worker-build.yaml`) to **`fedora:40` (Python 3.12)** with CPU-only PyTorch then built Docling 2.x, Tesseract 5, Granite 278M, mMARCO, and pymilvus 2.5 in 13m 37s.

### 5. MLflow 3.14 /mlflow Subpath, Workspace RBAC, & Milvus UTF-8 Byte Width

RHOAI 3.5.6 mounts embedded MLflow under **`/mlflow`** and enforces OpenShift workspace RBAC, which we wired cleanly with an `edit` `RoleBinding` for `ServiceAccount/kfp-s3-webhook`. We also caught a classic zh-TW Milvus detail: **`VARCHAR(64)` measures UTF-8 bytes, not characters** — a 24-character Chinese statute title consumes 72 bytes and throws `MilvusException code=1100`. Sizing CJK `VARCHAR` fields at 3× character count (or using compact ASCII keys like `clause_id = f"{pcode}-{art_no}"`, where `pcode` is Taiwan's Ministry of Justice statute code) avoided every overflow.

---

## 7. Live Multi-Industry Proof & 1,800-Company Filing Burst Math

With all five control-plane hurdles resolved, we dropped **all 293 untouched real pages** into `s3://s3-a3-rag-docs`. Every upload triggered `kfp-s3-webhook` -> KFP v2 -> Milvus 2.5 automatically:

![Live Red Hat OpenShift AI 3.5.6 KFP v2 DAG for TSMC 2025 92-page annual report showing green Complete status and right-hand Scalar Metrics drawer with docling_elapsed_sec 289.81, inserted_chunks 641, and pages 92](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/01-kfp-v2-tsmc-dag-metrics.png)

_Figure 2: Live RHOAI 3.5.6 KFP v2 run `s3-fsc-tsmc-2330-2025-annual-081415` — all 4 stages green `Complete` with **`pages: 92`**, **`docling_elapsed_sec: 289.81` (0.317 p/s)**, and **`inserted_chunks: 641`**._

![Live Red Hat OpenShift AI 3.5.6 Pipelines Runs view showing all multi-industry green Complete runs across NHIA Ch.9, Cathay FHC 2882, TSMC 2330, and Cathay 0-byte scanned CPA OCR](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/02-kfp-v2-runs-multi-industry.png)

_Figure 3: Multi-industry **Pipelines -> Runs** dashboard — `nhia-sec9-1151123` (109p, 179.73 s, 318 chunks), `cathay-2882-2025-annual` (82p, 482.4 s, 379 chunks), `tsmc-2330-2025-annual` (92p, 289.81 s, 641 chunks), and `cathay-2882-cpa-scanned-ocr` (1p 0-byte scan, 10.85 s, 8 chunks), plus 9 pages of Dec 2026 NHIA amendment bulletins (293 pages total)._

Notice an important capacity-planning nuance in Figure 3: Cathay FHC (82 pages, 482.4 s -> 0.170 p/s) took **1.66× longer** than TSMC (92 pages, 289.81 s -> 0.317 p/s). Docling throughput tracks **table and visual density, not raw page count** — Cathay's report packs dense 40-row IFRS-17 *(insurance-contract accounting)* tables and red corporate chop seals (印鑑).

Anchored on our measured TSMC-density baseline of 0.317 p/s on 4 CPU cores, sizing Taiwan's annual **Apr–Jun 1,800-company (~180,000-page)** filing burst becomes pure arithmetic. Planning for Cathay-level IFRS-17 table density (0.170 p/s) roughly doubles wall-clock burst time to ~14.7 hrs at 20 workers:

![Plane 1 Measured Throughput chart showing Taiwan FSC 1,800-company 180,000-page burst sizing across 1 CPU worker 157.5h, 20 ephemeral KFP ParallelFor CPU workers 7.9h, and 4 GPU workers under 2h alongside compact_md -54.6 percent and float32 1.42x tuning wins](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/06-burst-sizing-and-optimization.png?v=2)

_Figure 4: Measured burst sizing (180,000 pages at live TSMC-density 0.317 p/s) — **1 CPU worker (4 vCPU) = 157.5 hrs (6.6 days)**, scaling horizontally to **20 ephemeral KFP v2 `ParallelFor` CPU workers (80 vCPU total burst) = 7.9 hrs (1 business day, scaling back to zero after June)**, or **4 GPU Docling workers = < 2 hrs (est.)**._

> 💡 **Key Takeaway:** Building on OpenShift AI KFP v2 let us prove the entire sovereign ingestion pipeline on a single $3K node today while keeping a clean horizontal `ParallelFor` path for seasonal 180,000-page bursts.

---

## What's Next & Join the Conversation

With our event-driven sovereign ingestion plane hardened and sized, **[Part 2 (Post #05)](https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402)** opens the real Taiwan PDFs (with 250-DPI annotated proof crops) — showing exactly how Docling TableFormer, Tesseract 5 OCR, and our `bbox.l < 48%` spatial column filter tame hostile layouts without pre-slicing a single page.

For teams building non-English RAG on-premises, what has been your trickiest infrastructure hurdle so far — database charsets, OCR throughput, or CJK lexical search? Share your field stories in the comments.

**Series Navigation:** **[<- Previous: Post #03 — EvalHub, Taiwan TMMLU+, & Concurrency SLAs](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel)** · *Part 04 (You are here)* · **[Next: Post #05 — Taming Real Taiwan PDFs ->](https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402)**

### Reproducible Code & Manifests
All declarative manifests, KFP v2 pipelines, and harnesses for this 3-part Sovereign RAG build live in **[`manifests/lab-a3/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a3)**.
