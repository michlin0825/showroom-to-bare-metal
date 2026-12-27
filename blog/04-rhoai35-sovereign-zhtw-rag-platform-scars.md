---
title: "Building Sovereign zh-TW RAG on OpenShift AI 3.5: AWS Bedrock Reality Check, 5 Bare-Metal Scars, & KFP v2 Burst Sizing"
published: true
description: "Adapting Red Hat Summit 2026 RAG to a Non-PRC-weight zh-TW stack on RHOAI 3.5.6 + Milvus 2.5.27: verified AWS Bedrock vs sovereign reality check, mariadb-dspa latin1 byte trace, AVX2 bfloat16 fix, and 1,800-company FSC burst math (parse vs. full DAG)."
tags: openshift, ai, rag, kubernetes
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/04-cover.png?v=2
---

Even scaling an LLM 40× from a local 3B model to a 120B cloud model still missed **3 of 10** Taiwan statutory law cases on our N = 10 smoke probe (40% vs. 70%). Closing that accuracy gap with public cloud APIs runs straight into data sovereignty rules for regulated banks and hospitals.

In this walkthrough, we validated an event-driven Sovereign RAG ingestion platform using **Non-PRC** *(non-People's Republic of China)* model weights and OCR engines on an on-premises `platform: none` **Red Hat OpenShift AI (RHOAI) 3.5.6** testbed. Along the way, we resolved five control-plane surprises declaratively, cut table chunk bloat by **54.6%**, accelerated CPU embedding **1.42×**, and sized a **1,800-company Taiwan filing burst** at **7.9–14.7 hours** for Docling parsing (**17.6–21.9 hours** full end-to-end KFP v2 DAG including CPU embedding) on 20 ephemeral workers.

*(Part 04 of our ["Showroom to Bare Metal"](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) series and Part 1 of our 3-part Sovereign RAG deep dive — written to stand completely on its own.)*

---

## 1. Real Taiwan Stakes: Why Sovereignty and CapEx Collide

Every spring between **April and June**, Taiwan's Financial Supervisory Commission (**FSC**, 金管會) requires roughly **1,800 listed and over-the-counter (OTC) companies** to publish audited annual reports (股東會年報). At around 100 pages each, that seasonal wave drops **~180,000 dense Traditional Chinese pages** packed with multi-header tables, Republic of China (ROC) calendar years *(ROC year + 1911 = Western year, so 民國114年 = 2025)*, and scanned CPA audit opinions onto financial analysts' desks.

Meanwhile, Taiwan hospitals operate under the **National Health Insurance Administration** (**NHIA**, 健保署). Hospitals dispense high-cost cancer drugs up front — often exceeding NT$100K per patient per month — and claim reimbursement afterward against monthly-amended **Drug Reimbursement Rules (藥品給付規定)**.

If an AI assistant misquotes a repealed clause or blends a neighboring drug's duration cap, auditors reject the claim (**NHI Claim Clawbacks**, 健保核刪) and the hospital absorbs the full cost. Conversely, citing a repealed restriction forces an eligible cancer patient to pay out of pocket unnecessarily.

That leaves regulated Taiwan teams squeezed between two real walls:

- **The Sovereignty & Supply-Chain Wall:** Unreleased corporate filings and **Taiwan Personal Data Protection Act (PDPA) Article 6** health data (特種個資) cannot simply be sent to public cloud APIs. Regulated Taiwan procurement also enforces strict **Non-PRC** AI supply-chain policies, excluding weights and tools such as Qwen, DeepSeek, BAAI BGE, and PaddleOCR.
- **The Sizing & Validation Wall:** Production sovereign RAG belongs on enterprise multi-GPU clusters (L40S, H100, H200, or B200) with high-availability storage. Before committing full rack budgets, architecture teams benefit from proving the exact OpenShift manifests, Non-PRC ingestion stack, and finite-VRAM sizing discipline on a constrained testbed that scales out unchanged onto enterprise clusters.

> **Testbed & Context at a Glance**
> - **Hardware & OS:** One ~$3K Minisforum MS-01 running Single Node OpenShift (SNO) 4.20 inside Free ESXi 8 (8 vCPU cap, 52 GB RAM, 1× 8 GB / 50 W NVIDIA RTX A1000 via PCIe passthrough) — a budget-constrained proving ground for disciplined GPU and capacity planning, not an enterprise production cluster.
> - **Platform Stack:** RHOAI 3.5.6 (`eus-3.5`) with Kubeflow Pipelines v2 (KFP v2), embedded MLflow 3.14.0, standalone Milvus v2.5.27, MinIO S3, and local OpenShift Logical Volume Manager Storage (LVMS).
> - **Public Taiwan Corpus:** 292 untouched real PDF pages (TSMC 2330, Cathay Financial Holding Co. 2882, NHIA Chapter 9, and Dec 2026 amendment bulletins) plus 1 synthetic 200-DPI 0-byte scanned CPA audit page (293 pages total) and 617 official Taiwan Ministry of Justice (MOJ) administrative law articles.

---

## 2. The Two-Plane Sovereign RAG Architecture

Enterprise RAG breaks down when document processing and live Q&A share one monolithic runtime. When that 180,000-page spring filing wave lands in object storage while clinicians and analysts still expect sub-second answers, batch OCR and parsing can easily starve live inference GPUs. To isolate bursty batch compute from predictable real-time SLAs, we split the platform into **two decoupled planes bridged by Milvus 2.5**:

| Architectural Plane | Workload Profile | Primary Bottleneck | Core OpenShift AI Stack |
| :--- | :--- | :--- | :--- |
| **Plane 1: Offline Ingestion** *(Parts 1 & 2)* | Event-driven and bursty — triggers asynchronously on S3 PDF uploads to parse, OCR, chunk, and embed | Throughput & data hygiene (CPU/OCR speed, table bloat, CJK encoding) | MinIO S3 Webhook -> KFP v2 -> Docling + Tesseract 5 -> Granite 278M -> Milvus 2.5 |
| **Plane 2: Online Retrieval & Inference** *(Part 3)* | Synchronous and real-time — serves live user queries against versioned chunks without touching raw PDFs | Latency & VRAM budget (Time-to-First-Token [TTFT], KV-cache ceiling, retrieval precision) | Milvus 2.5 (ICU Hybrid) -> mMARCO Reranker -> vLLM (Llama-3.2-3B) |

**Why we build Plane 1 first:** Even a 120B cloud model hallucinates if ingestion feeds it mangled tables or repealed clauses. Here in **Part 1**, we harden the Plane 1 control plane — adapting Red Hat Summit 2026's English RAG workshops (`rhpds/intelligent-apps-python-rag-showroom` and `rhpds/lb1768-intelligent-apps-rag-automation`) into a Non-PRC-weight zh-TW stack on bare-metal OpenShift 4.20 (`platform: none`) and RHOAI 3.5.6 — anchored by two core engines:

- **KFP v2** *(Kubeflow Pipelines / Data Science Pipelines)*: OpenShift AI's Kubernetes-native batch orchestrator that runs multi-step PDF parsing, OCR, and embedding jobs in isolated ephemeral pods.
- **MLflow 3.14**: OpenShift AI's built-in experiment audit ledger, recording repeatable ingestion metrics and retrieval evaluations per OpenShift project.

![Plane 1 Event-Driven Sovereign zh-TW Ingestion Architecture on Red Hat OpenShift AI 3.5.6 showing separate Document Landing S3 vs KFP Artifact S3, MinIO webhook, mariadb-dspa latin1, 4-step KFP v2 DAG, and Milvus 2.5.27 UTF-8](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/00a-plane1-ingestion-architecture.png?v=5)

_Figure 1: Plane 1 Sovereign Ingestion Architecture on RHOAI 3.5.6 — separating **Document Landing S3** (`s3://s3-a3-rag-docs`) from **KFP Artifact S3** (`s3://pipelines`) and isolating `mariadb-dspa` (`latin1` metadata) from native UTF-8 Milvus 2.5.27, which sits at the right edge as the decoupled handoff boundary into Plane 2 (Post #06)._

Across our 3-part Sovereign RAG arc, **Part 1 (this post)** hardens the platform and burst sizing; **[Part 2 (Post #05)](https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402)** zooms into 292 real untouched Taiwan PDF pages plus our 1 synthetic 0-byte CPA scan; and **[Part 3 (Post #06)](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4)** proves Plane 2 hybrid retrieval, 8 GB VRAM physics, and Taiwan **TMMLU+** *(Taiwan Massive Multitask Language Understanding Plus)* closure.

---

## 3. Cloud-to-Sovereign Reality Check: What AWS Bedrock Absorbs (And What Still Breaks There)

Having spent years architecting cloud workloads on AWS, our honest mid-build reflection was simple: why did half of these database charset, CPU instruction, and context-window hurdles never appear when building RAG on Amazon Bedrock with Claude?

Verified directly against official AWS documentation, the answer splits cleanly into **two halves**: infrastructure friction that hyperscalers absorb behind the scenes, and Taiwan zh-TW document traps that still require custom data engineering even on AWS.

| Engineering Area | Verified AWS Bedrock / OpenSearch Reality | Sovereign On-Premises RHOAI 3.5.6 Parallel |
| :--- | :--- | :--- |
| **Control Plane & Context Cushion** | Managed UTF-8 control planes, managed GPU embed/rerank, and **200K-token Claude windows** mean sloppy `top_k=10` retrieval rarely crashes, instead inflating monthly token bills 3–5×. | Self-managed on-premises RHOAI means owning every DB charset, CPU vector instruction set (AVX2), and VRAM budget directly. Exercising this on our constrained 8 GB testbed (2,048 tokens) forced Precision top-3 discipline that cuts KV-cache waste on enterprise L40S/H100 clusters and trims cloud token bills by ~70%. |
| **Complex Tables & Scanned PDFs** | Bedrock KB's **free Default Parser extracts raw text only**. Dense FSC tables or scanned CPA reports require paid **Bedrock Data Automation** or **FM as a Parser** (billed per page or per token across 180,000 burst pages). *(Textract Core supports zh-TW for text, tables, layout, and signatures, while forms, queries, and handwriting remain unsupported.)* | In sovereign or air-gapped environments, open-source **Docling TableFormer (MIT) + Tesseract 5 (`chi_tra+eng`, Apache 2.0)** runs 100% locally inside KFP v2 with zero per-page SaaS fees. |
| **Chinese Lexical Search** | Amazon OpenSearch Serverless defaults to Lucene's `standard` analyzer (per-character CJK splits) and **prepackages `analysis-icu` (`icu_analyzer`)** while blocking custom plugins like IK or HanLP. Leaving defaults untouched degrades zh-TW precision silently. | **Exact architectural twin:** Milvus 2.5 also defaults to `standard` (40% Recall@3 — target chunk in top 3) and jumps to **80% (90% with reranking + sibling-table lookup)** once `analyzer_params={"tokenizer": "icu"}` *(International Components for Unicode)* is enabled. |
| **Partial Clause Amendments** | Bedrock KB syncs incrementally **at the file (S3 object) level**. It does not natively drop the legacy right-hand column of a 2-column NHIA amendment table or supersede a single clause (such as Clause 9.67 for the leukemia drug Ponatinib) inside a separate 109-page PDF. | On RHOAI, we handle this deterministically with `kfp-s3-webhook`, a Docling spatial filter (left bounding-box edge `bbox.l < 48%` of page width), and Milvus 2.5 clause-level `status="superseded"`. |

When regulated workloads move on-premises, enterprises tend to succeed fastest by mirroring the cloud's separation of duties internally. An **AI Platform Engineering team** *(Part 1 — this post)* hardens OpenShift AI, databases, S3, Milvus, vLLM, and Non-PRC base images once, freeing the **AI Application & Domain team** *(Parts 2–3)* to focus entirely on financial tables, medical amendments, and retrieval quality.

---

## 4. 10-Hurdle Status Ledger & Our 5-Layer Non-PRC-Weight Stack

Rather than assigning subjective rubric grades, we tracked **ten concrete Taiwan enterprise RAG hurdles (C1–C10)** directly against measured Plane 1 and Plane 2 outcomes (detailed individually in Parts 2–3):

| End-to-End Hurdle Ledger (Planes 1 & 2) | Count | Exact Hurdles & Measured Outcome |
| :--- | :-: | :--- |
| **Fully Closed in Plane 1–2 RAG** | **7 / 10** | **C1** double-page spreads (54.6% chunk cut), **C3** 0-byte CPA OCR (3.55% Character Error Rate [CER]), **C4** nested NHIA drug isolation, **C5** Milvus ICU hybrid (40% -> 90% Recall@3), **C6** entity pre-filtering, **C8** zero-GPU abstention (2/2), and **C9** 8 GB prefix caching (4.80× TTFT). |
| **Partially Closed in RAG -> Production Guardrails** | **2 / 10** | **C2** detached units & multi-page tables: unit headers + same-page lookup fixed FSC-05, while two residual edges surfaced in [Post #06](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4) — 3B dropped 仟 on FSC-01 (closed deterministically in [Post #07](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7)) and missed the p.58 -> p.59 offset on FSC-06 (closed via bounded 2-hop lookup in [Post #08](https://dev.to/michlin0825/debugging-silent-http-200-failures-in-enterprise-ai-agents-mlflow-314-tracing-langgraph-mcp-4pmp)). **C7** two-column clause delta: spatial `bbox.l < 48%` cut and immediate soft-supersede worked on Ponatinib 9.67, while production requires `effective_date <= query_date` staging per [Post #05](https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402) §6 so future-dated notices do not retire active rules early. |
| **Outside Single-Pass 3B RAG -> Delegated to MCP** | **1 / 10** | **C10** 10-digit financial arithmetic: 3B calculated 58.73% vs. exact 58.66% (+7 bps drift), requiring deterministic **Model Context Protocol (MCP)** tool calling in [Post #08](https://dev.to/michlin0825/debugging-silent-http-200-failures-in-enterprise-ai-agents-mlflow-314-tracing-langgraph-mcp-4pmp). |

Because Red Hat's upstream English workshop ships dense-only Milvus v2.3.10, we upgraded to **Milvus v2.5.27** — running at `100m` CPU request with a 2-vCPU limit on a local LVMS NVMe PVC under OpenShift's non-root `restricted-v2` Security Context Constraint (SCC). That single upgrade unlocked **native BM25 keyword scoring, built-in Unicode ICU tokenization, and server-side `RRFRanker`** *(Reciprocal Rank Fusion)* inside one pod.

Every model weight and OCR engine in our stack passed a **Non-PRC weights + commercial-safe license** audit:

1. **Generator LLM:** Llama-3.2-3B-Instruct — Meta US open weights (Meta Llama 3.2 Community License) packaged as a Red Hat OCI ModelCar container image, identical to [Post #03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel) for apples-to-apples proof on our 8 GB testbed.
2. **Multilingual Embedder:** `ibm-granite/granite-embedding-278m-multilingual` (IBM US, Apache 2.0, 768-dim).
3. **Cross-Encoder Reranker:** `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` (HuggingFace / UKPLab, Apache 2.0 — explicitly avoiding non-commercial CC-BY-NC-4.0 rerankers).
4. **Document Parser & OCR Engine:** Docling 2.x (TableFormer + `docling-layout-heron`, IBM Research trained final layout checkpoint, MIT) paired with Tesseract 5 (`chi_tra` + `eng`, Apache 2.0 — replacing RapidOCR and PaddleOCR). *(Model-BOM lineage note per `arXiv:2509.11720`: IBM Research trained `docling-layout-heron`'s detection heads and final layout weights on 150K IBM/DocLayNet documents, while its `RT-DETRv2` architecture and pre-trained ResNet-vd SSLD ImageNet vision-backbone initialization trace to Baidu/PekingU. We therefore avoid claiming zero PRC-origin architectures or vision backbones — strict procurement policies banning even inherited ImageNet backbone initialization require either an offline Model-BOM waiver for this air-gapped MIT detector or substituting a pure non-RT-DETR parser such as `PyMuPDF`/`pdfplumber` + Tesseract 5.)*
5. **CJK Lexical Tokenizer:** Milvus 2.5 native Unicode `icu` (`lowercase`, `removepunct`).

---

## 5. Splitting S3 Data Planes (And Replacing a 4-vCPU Kafka Stack With 25m CPU)

A common early pitfall with Kubeflow Pipelines on OpenShift AI is treating MinIO S3 as one shared bucket. If raw incoming PDFs and intermediate pipeline artifacts land in the same bucket, every KFP step output can re-trigger the ingestion webhook in an infinite loop.

In `03-minio-s3-and-buckets.yaml`, our single MinIO endpoint cleanly isolates the document landing plane from the pipeline execution plane — wired into our **DataSciencePipelinesApplication (DSPA)** object-storage configuration:

| MinIO S3 Bucket | Architectural Role | What Lives Inside | Webhook Trigger? |
| :--- | :--- | :--- | :--- |
| `s3://s3-a3-rag-docs` | **Document Landing Repository** (Application Plane) | Untouched enterprise PDFs partitioned by domain prefix (`fsc/`, `nhia/`, `law/`). | **YES** (`mc event add --event put --suffix .pdf` -> `s3:ObjectCreated:*` -> `kfp-s3-webhook` -> KFP v2) |
| `s3://pipelines` | **KFP v2 Artifact Store** (Execution Plane) | Step-to-step intermediate artifacts (`chunks_artifact`, `stats_json`, scalar `metrics`). | **NO** (wired strictly to `dspa.spec.objectStorage.externalStorage`) |

You will also notice a third empty `milvus/` bucket (0 B) in Figure 2 below. `03-minio-s3-and-buckets.yaml` pre-provisions it for multi-node distributed Milvus scale-out, while our standalone pod uses local LVMS NVMe storage (`common.storageType: local` in `04-sr-a3-project-and-milvus25.yaml`).

To keep our 8 vCPU node lean, `07-kfp-s3-webhook.yaml` swaps a 4+ vCPU Kafka + Knative stack for a **25m-CPU Python stdlib webhook bridge**. MinIO buffers incoming webhook events via `MINIO_NOTIFY_WEBHOOK_QUEUE_LIMIT_RAG=1000` (pointing `MINIO_NOTIFY_WEBHOOK_QUEUE_DIR_RAG` at `/tmp/webhooks` on an ephemeral `emptyDir` in our lab; production backs that path with a PVC) so filing spikes never drop silently.

For edge, SMB, and departmental clusters, this bridge is lean and easy to audit. In multi-node production, swapping single-node MinIO for HA Red Hat OpenShift Data Foundation (ODF / Ceph) or enterprise S3 — and promoting to Red Hat Streams for Apache Kafka + **Kubernetes Event-Driven Autoscaling (KEDA)** once uploads exceed 100+/sec or need multi-consumer fan-out across RAG, Data Loss Prevention (DLP), and archival — requires zero changes to the KFP v2 pipeline itself.

![Live terminal proof showing kfp-s3-webhook running at 1m CPU and 30Mi RAM with a 25m CPU request, separated MinIO buckets milvus, pipelines, and s3-a3-rag-docs, and the PDF-only webhook event rule](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/10-webhook-25m-and-s3-split-cli.png?v=2)

_Figure 2: Live bare-metal footprint and S3 split proof — `kfp-s3-webhook` idling at **1m CPU / 30 MiB RAM** (25m CPU request), cleanly separated MinIO buckets (`milvus/`, `pipelines/`, `s3-a3-rag-docs/`), and the `s3:ObjectCreated:*` webhook trigger scoped strictly to `suffix=".pdf"`._

---

## 6. Five Real RHOAI 3.5.6 Bare-Metal Surprises (Solved Declaratively)

Deploying the full event-driven pipeline onto real zh-TW filings surfaced five concrete bare-metal control-plane issues. Each was fixed declaratively in Git with zero live pod hot-patching.

### 1. The Showstopper: mariadb-dspa latin1 vs. zh-TW KFP v2 (Error 1366)

The moment we uploaded `fsc/tsmc-2330-2025-annual.pdf`, `ds-pipeline-api-server` failed with:

```text
Error 1366 (22007): Incorrect string value: '\xE9\xA0\x98\xE5\x9F\x9F...'
for column `mlpipeline`.`run_details`.`PipelineRuntimeManifest` at row 1
```

Decoding those six hex bytes revealed the exact Traditional Chinese word **領域** (*domain*) sitting inside our `@dsl.component` Python code. Crucially, `mariadb-dspa` **never stores our PDFs, chunks, or vectors** — those live as native UTF-8 in MinIO and Milvus 2.5. MariaDB stores only KFP v2 control-plane metadata, including the component source code embedded in `PipelineRuntimeManifest`, whose default charset in RHOAI's embedded MariaDB is `latin1` (ISO-8859-1) — rejecting 3-byte UTF-8 Chinese characters on insert.

Rather than running manual `ALTER TABLE` statements on an Operator-managed database pod (which creates undocumented drift), we kept `@dsl.component` string literals in pure 7-bit ASCII Unicode escapes (`\u9818\u57df`) inside `10-compile-kfp-pipeline.py`. Tracing that exact word across all five hops proves every downstream store still holds authentic UTF-8 Chinese:

| Pipeline Hop / Storage Layer | Charset / Format | Exact Value for 領域 | Why It Works |
| :--- | :--- | :--- | :--- |
| **1. `10-compile-kfp-pipeline.py` (Git)** | 7-bit ASCII (12 bytes) | `\u9818\u57df` | Standard Python string-literal Unicode escape. |
| **2. `mariadb-dspa` (`PipelineRuntimeManifest`)** | `latin1` (ASCII below 0x7F) | `\\u9818\\u57df` | Every byte stays below 0x7F -> HTTP 200 cleanly. |
| **3. KFP Worker Pod (`ephemeral_component.py`)** | Python 3.12 Unicode `str` | 領域 (U+9818, U+57DF) | Python's parser decodes `\u9818\u57df` back to Chinese at startup. |
| **4. `s3://pipelines` & Milvus 2.5 (`VARCHAR`)** | **Native UTF-8** (6 bytes) | `[領域:FSC \| 對象:2882 \| ...]` | Stored as real UTF-8 Traditional Chinese. |
| **5. Milvus ICU, Granite 278M, Llama-3.2-3B** | **Native UTF-8 zh-TW** | 領域 | Every tokenizer, embedder, and LLM reads native Chinese. |

For production clusters beyond a lab, teams have three clean options: pure-ASCII `\uXXXX` escapes (our portable lab choice, paired with ASCII-slugged S3 object keys), baking UTF-8 helper modules directly into the worker container image so CJK source never touches MariaDB, or configuring Red Hat's officially supported external `utf8mb4` database (`dspa.spec.database.externalDB`) — which is also required if users upload raw non-ASCII filenames (such as `台積電年報.pdf`) as pipeline run parameters.

![Live SQL and Python verification showing mariadb-dspa PipelineRuntimeManifest columns using latin1 alongside Milvus 2.5.27 ICU tokenizer storing native UTF-8 Traditional Chinese chunks](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/11-mariadb-latin1-vs-milvus-utf8-cli.png)

_Figure 3: Direct schema and storage proof — `mariadb-dspa` enforces `latin1` on KFP v2's `run_details.PipelineRuntimeManifest` metadata column, while Milvus 2.5.27 runs its native `icu` tokenizer and stores authentic UTF-8 Traditional Chinese (`[領域:FSC | 對象:2882 | ...]`) end-to-end._

### 2. IBM Granite 278M CPU bfloat16 Stall + Docling Whitespace Bloat (54.6% Cut)

Our first full 92-page TSMC ingestion stalled past 20 minutes during embedding because two hidden issues compounded. First, Intel's i9-13900HK lacks AVX-512 BF16 instructions, forcing Granite 278M's default `torch.bfloat16` weights into slow scalar emulation. Casting weights with `.float()` to native AVX2 `float32` and setting `max_seq_length = 384` (trimming from 512 cuts quadratic CPU attention cost) ran **1.42× faster** in our controlled 16-chunk CPU micro-benchmark (4.35 s -> 3.07 s per 16-chunk batch, before running `batch_size=32` in the live pipeline).

Second, Docling pretty-printed roughly 480,000 alignment spaces across 97 TSMC Markdown tables (728K raw characters vs. 243K real text — ~66% raw padding bloat that expanded into 1,412 noisy chunks). A 4-line `compact_md()` normalizer in `10-compile-kfp-pipeline.py` collapsed TSMC from **1,412 down to 641 clean chunks (54.6% fewer chunks)** with zero data loss:

```python
def compact_md(s: str) -> str:
    s = re.sub(r"[ \t]{2,}", " ", s)
    s = re.sub(r"-{4,}", "---", s)
    return s.strip()

model = SentenceTransformer("ibm-granite/granite-embedding-278m-multilingual", device="cpu").float()
model.max_seq_length = 384
```

### 3. Scheduled-Workflow Pod Timezone Crash

Setting `cronScheduleTimezone: Asia/Taipei` in DSPA v1 sent `ds-pipeline-scheduledworkflow-dspa` into `CrashLoopBackOff` because RHOAI's minimal Go container omits `/usr/share/zoneinfo` (`tzdata`). Pinning `cronScheduleTimezone: UTC` in `05-dspa-kfp-v2.yaml` brought the pod to 1/1 Running in 20 seconds:

```yaml
  scheduledWorkflow:
    deploy: true
    cronScheduleTimezone: UTC
```

### 4. Bare-Metal Internal Image Registry (Removed) + Fedora 40 Worker Build

On `platform: none` SNO *(bare-metal Single Node OpenShift with no cloud-provider storage)*, ClusterOperator `co/image-registry` reports `Available=True` even while `managementState: Removed`, causing `BuildConfig/rag-worker` to fail with `InvalidOutput`.

Resolving this took two declarative steps: creating a 20 Gi LVMS PVC (`08a-enable-internal-registry.yaml`) and patching `configs.imageregistry.operator.openshift.io/cluster` to `Managed` with a `Recreate` rollout strategy:

```bash
oc apply -f 08a-enable-internal-registry.yaml
oc patch configs.imageregistry.operator.openshift.io/cluster --type=merge \
  -p '{"spec":{"managementState":"Managed","rolloutStrategy":"Recreate","storage":{"pvc":{"claim":"image-registry-storage"}}}}'
```

Pinning our worker image (`08-rag-worker-build.yaml`) to `fedora:40` (Python 3.12) with CPU-only PyTorch then built Docling 2.x, Tesseract 5, Granite 278M, mMARCO, and `pymilvus` 2.5 in 13m 37s.

### 5. MLflow 3.14 Workspace RBAC & Milvus UTF-8 Byte Width

**MLflow `/mlflow` subpath & workspace RBAC:** RHOAI 3.5.6 mounts embedded MLflow under `/mlflow` (`MLFLOW_TRACKING_URI`) and enforces OpenShift workspace isolation via `MLFLOW_WORKSPACE=sr-a3-rag-zhtw`. In `07-kfp-s3-webhook.yaml`, we bound `ClusterRole/edit` inside `sr-a3-rag-zhtw` to `ServiceAccount/kfp-s3-webhook` — the same ServiceAccount shared by our webhook bridge and `rag-runner` (`09-rag-runner.yaml`).

**Milvus `VARCHAR` byte width:** We also caught a classic zh-TW schema detail: Milvus `VARCHAR(64)` measures **UTF-8 bytes, not characters**. A 24-character Chinese statute title consumes 72 bytes and throws `MilvusException code=1100`. Sizing CJK `VARCHAR` fields at 3× character count — and using compact ASCII keys (`clause_id = f"{pcode}-{art_no}"`, where `pcode` is Taiwan's MOJ statute code) in `12-ingest-tw-admin-law.py` — eliminated every overflow.

---

## 7. Live Multi-Industry Proof & 1,800-Company Filing Burst Math

With all five control-plane hurdles resolved, we dropped **all 293 pages** (292 untouched public pages plus 1 synthetic 200-DPI 0-byte CPA scan) into `s3://s3-a3-rag-docs`. Every upload triggered `kfp-s3-webhook` -> KFP v2 -> Milvus 2.5 automatically:

![Live Red Hat OpenShift AI 3.5.6 KFP v2 DAG for TSMC 2025 92-page annual report showing green Complete status and right-hand Scalar Metrics drawer with docling_elapsed_sec 289.81, inserted_chunks 641, and pages 92](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/01-kfp-v2-tsmc-dag-metrics.png)

_Figure 4: Live RHOAI 3.5.6 KFP v2 run `s3-fsc-tsmc-2330-2025-annual-081415` (zoomed onto the final two stages: `embed_milvus_delta_upsert` -> `verify_milvus_log_mlflow`) — all 4 stages green Complete with **`pages: 92`**, **`docling_elapsed_sec: 289.81` (0.317 p/s)**, **`inserted_chunks: 641`**, and **`milvus_total_active: 649`** (641 TSMC chunks + 8 chunks from our earlier Cathay scanned-CPA canary)._

Zooming out from that single TSMC run to the full **Pipelines -> Runs** ledger in Figure 5 confirms that the exact same event-driven pipeline completes cleanly across financial reports, scanned CPA audits, and oncology amendment bulletins side-by-side:

![Live Red Hat OpenShift AI 3.5.6 Pipelines Runs view showing all multi-industry green Complete runs across NHIA Ch.9, Cathay FHC 2882, TSMC 2330, and Cathay 0-byte scanned CPA OCR](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/02-kfp-v2-runs-multi-industry.png)

_Figure 5: Multi-industry **Pipelines -> Runs** dashboard showing all five corpus runs green Complete — `s3-nhia-nhia-amend-96...` (Dec amendment, 10.36 s Docling / 2m 26s total DAG, 4 chunks), `s3-nhia-nhia-sec9-115112...` (109p, 179.73 s / 7m 26s DAG, 318 chunks), `s3-fsc-cathay-2882-202...` (82p, 482.4 s / 11m 57s DAG, 379 chunks), `s3-fsc-tsmc-2330-2025...` (92p, 289.81 s / 10m 48s DAG, 641 chunks), and `s3-fsc-cathay-2882-cpa...` (1p 0-byte scan, 10.85 s / 2m 12s DAG, 8 chunks) — plus the remaining Dec 2026 NHIA bulletins (293 pages total). End-to-end DAG duration includes CPU Granite embedding and ephemeral pod scheduling alongside Docling parsing._

Notice an important capacity-planning nuance in **Figure 5**: Cathay FHC (82 pages, 482.4 s, 0.170 p/s) took **1.66× longer** in total Docling parse time than TSMC (92 pages, 289.81 s, 0.317 p/s) despite having 10 fewer pages — **1.87× slower per page**. Docling throughput tracks **table and visual density, not raw page count**: Cathay's report packs dense 40-row **IFRS-17** *(insurance-contract accounting)* tables and red corporate chop seals (印鑑).

Anchored on our measured TSMC-density parse rate of 92 pages in 289.81 s (~0.317 p/s on 4 CPU cores), sizing Taiwan's annual **Apr–Jun 1,800-company (~180,000-page)** filing burst requires tracking **both** Docling parsing and full end-to-end DAG wall time (which adds CPU Granite embedding and ephemeral pod scheduling from Figure 5: 648 s for TSMC 92p and 717 s for Cathay 82p):

- **Docling Parsing Only (20 ephemeral 4-vCPU workers):** **7.9 hrs** at TSMC density (0.317 p/s) to **14.7 hrs** at Cathay IFRS-17 density (0.170 p/s).
- **Full End-to-End KFP v2 DAG (Parse + CPU Granite Embed + Pod Scheduling, 20 workers):** **17.6 hrs** at TSMC density (92p / 648 s) to **21.9 hrs** at Cathay density (82p / 717 s) — still finishing within one 24-hour window on 20 ephemeral CPU workers, or dropping sharply once Granite embedding moves onto GPU nodes.

![Plane 1 Measured Throughput chart showing Taiwan FSC 1,800-company 180,000-page burst sizing across 1 CPU worker 157.5h, 20 ephemeral KFP ParallelFor CPU workers 7.9h, and 4 GPU workers 3.3 to 4.9h alongside compact_md 54.6 percent chunk bloat cut and float32 1.42x tuning wins](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/06-burst-sizing-and-optimization.png?v=4)

_Figure 6: Measured **Docling parse-only** burst sizing (180,000 pages at live TSMC-density 92p / 289.81 s = ~0.317 p/s) — **1 CPU worker (4 vCPU) = 157.5 hrs (6.6 days)**, scaling horizontally to **20 ephemeral KFP v2 `ParallelFor` CPU workers (80 vCPU total burst) = 7.9 hrs parse-only** (**14.7 hrs** at Cathay density; **17.6–21.9 hrs full end-to-end DAG** including CPU embedding and pod scheduling), or **4 GPU Docling workers = 3.3–4.9 hrs parse-only (est. at 8–12× per GPU)**._

> **Key Takeaway:** Building on OpenShift AI KFP v2 let us validate the entire sovereign ingestion pipeline on a budget-constrained single-node testbed while keeping the exact same `ParallelFor` manifests ready to scale across enterprise CPU and GPU pools for seasonal 180,000-page bursts.

---

## What's Next & Join the Conversation

With our event-driven sovereign ingestion plane hardened and sized, **[Part 2 (Post #05)](https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402)** opens the real Taiwan PDFs (with 250-DPI annotated proof crops) — showing exactly how Docling TableFormer, Tesseract 5 OCR, and our `bbox.l < 48%` spatial column filter tame hostile layouts without pre-slicing a single page.

For teams building non-English RAG on-premises, what has been your trickiest infrastructure hurdle so far — database charsets, OCR throughput, or CJK lexical search? Share your field stories in the comments.

**Series Navigation:** **[<- Previous: Post #03 — EvalHub, Taiwan TMMLU+, & Concurrency SLAs](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel)** · *Part 04 (You are here)* · **[Next: Post #05 — Taming Real Taiwan PDFs ->](https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402)**

### Full Retina Edition & Declarative Manifests
- **Full Retina Edition (GitHub Pages):** [Building Sovereign zh-TW RAG on OpenShift AI 3.5: Control Plane, S3 Webhooks, & Burst Sizing](https://michlin0825.github.io/showroom-to-bare-metal/track-a/04-sovereign-zhtw-rag-platform/)
- **Reproducible Code & Manifests:** All declarative manifests, KFP v2 pipelines, and harnesses for this 3-part Sovereign RAG build live in **[`manifests/lab-a3/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a3)**.
