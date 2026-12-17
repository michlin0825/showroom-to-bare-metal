---
title: "Building Sovereign zh-TW RAG on OpenShift AI 3.5: AWS Bedrock Reality Check, 5 Bare-Metal Scars, & KFP v2 Burst Sizing"
published: true
description: "Adapting Red Hat Summit 2026 RAG to a 100% Non-PRC zh-TW stack on RHOAI 3.5.6 + Milvus 2.5.27: verified AWS Bedrock vs sovereign reality check, mariadb-dspa latin1 byte trace, AVX2 bfloat16 fix, and 1,800-company FSC burst math."
tags: openshift, ai, rag, kubernetes
series: "Showroom to Bare Metal"
---

_In **[Post #03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel)**, we left an open cliffhanger: an `80%` English baseline on our `$3K` bare-metal `8 GB` GPU hid a `40%` score on Taiwan Traditional Chinese (`zh-TW`) law — and even scaling up 40× to a `120B` US cloud model still left a `30%` local gap. Today begins our 3-part **Sovereign Enterprise RAG (`Lab A3`)** deep dive on **Red Hat OpenShift AI `3.5.6`**. Here in **Part 1**, we build the event-driven `KFP v2` + `Milvus 2.5.27` platform, run a brutally honest **AWS Bedrock vs. Sovereign On-Premises reality check**, unpack **5 real bare-metal scars** (including a byte-for-byte trace of `mariadb-dspa` `latin1` vs. `zh-TW`), and size a real **1,800-company Taiwan FSC filing burst**._

---

## 1. The 5-Second Gameplan & Architecture Proof

**What you build in Part 1:** A complete, event-driven **Sovereign RAG Ingestion Pipeline & Infrastructure Stack** on bare-metal Red Hat OpenShift AI `3.5.6` (`MinIO S3` -> `25m`-CPU Webhook -> **`KFP v2`** *[Kubeflow Pipelines: Kubernetes batch workflow orchestrator for parallel PDF/OCR jobs]* -> `Milvus 2.5.27` + **`MLflow 3.14`** *[our AI flight recorder & experiment audit notebook]*) — hardened for `zh-TW`, audited 100% Non-PRC, and open-sourced in `manifests/lab-a3/` (linked at the end of this post).

**What you walk away with in 10 minutes:**
- **The Cloud-to-Sovereign Reality Map:** Exactly which RAG bugs **AWS Bedrock + Claude** quietly absorb for you — and the **4 Taiwan `zh-TW` traps that still break on AWS anyway**.
- **Complete Sovereign RAG Pipeline Infra (Declarative YAML):** Two cleanly separated S3 buckets (`s3://s3-a3-rag-docs` vs. `s3://pipelines`), a `25m`-CPU S3 webhook, `KFP v2` (`DSPA`), `Milvus 2.5.27` (`ICU` Hybrid), and `MLflow 3.14` running live on **one `$3K` `8 GB` GPU box**.
- **5 Zero-Hack Bare-Metal Fixes:** Including a byte-for-byte trace of RHOAI's `mariadb-dspa` `latin1` crash (`Error 1366`) with a 3-pattern enterprise decision table, plus fixing `IBM Granite 278M`'s `>20 min` CPU `bfloat16` stall (`-54.6%` chunk bloat + `1.42×` AVX2 speedup).
- **Boardroom Filing-Burst Math:** Exact capacity sizing for **1,800 listed firms (`~180,000` pages)** — `1` worker (`6.6 days`) -> **`20` ephemeral OpenShift `KFP v2` workers (`7.9 hrs`, scale-to-zero after June)**.

Here is the complete **Plane 1 Sovereign Ingestion Architecture** running live on our `$3K` bare-metal box:

![Plane 1 Event-Driven Sovereign zh-TW Ingestion Architecture on Red Hat OpenShift AI 3.5.6 showing separate Document Landing S3 vs KFP Artifact S3, MinIO webhook, mariadb-dspa latin1, 4-step KFP v2 DAG, and Milvus 2.5.27 UTF-8](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/00a-plane1-ingestion-architecture.png)

_Figure 1: Plane 1 Sovereign Ingestion Architecture on RHOAI `3.5.6` — explicitly separating **Document Landing S3 (`s3://s3-a3-rag-docs`)** from **KFP Artifact S3 (`s3://pipelines`)** and isolating **`mariadb-dspa` (`latin1` metadata)** from **native UTF-8 `Milvus 2.5.27`**._

### How This 3-Part Series Fits Together
- **Part 1 (This Post):** Platform architecture, AWS Bedrock reality check, 5-layer Non-PRC audit, 5 RHOAI `3.5.6` bare-metal scars, and `1,800`-firm burst sizing.
- **[Part 2 (Post #05)](https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402):** Diligent 1-by-1 document-engineering deep dives (**`C1`–`C4` & `C7`**) with 5 real 250-DPI red-box original PDF crops, `Docling TableFormer`, `Tesseract 5` OCR, and live **`bbox.l < 48%` NHIA clause superseding**.
- **[Part 3 (Post #06)](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4):** Plane 2 retrieval & `8 GB` GPU physics (**`C5`–`C6`, `C8`–`C10`**), `Milvus 2.5 ICU` 4-stage retrieval breakdown (`40% -> 90%` Recall@3), `Naive 12/12 HTTP 400` vs. `Hero 83.3%`, **`4.80×` `vLLM` prefix caching**, closing Lab A2's `TMMLU+` cliffhanger, and **`MLflow 3.14`** proof.

### Why This Problem Exists: Real Taiwan Stakes (FSC & NHIA)

Every spring between **April and June**, Taiwan's Financial Supervisory Commission (**FSC**, `金管會`) mandates that all **~1,800 listed and OTC companies** publish audited annual reports (`股東會年報`, ~100 pages each — **`~180,000` dense Traditional Chinese pages** packed with multi-header financial tables, Republic of China calendar years like `民國114年`, and scanned CPA audit reports).

In parallel, Taiwan hospitals operate under the **National Health Insurance Administration (`NHIA`, 健保署)** — a single-payer system where hospitals dispense high-cost oncology drugs up front (such as Ponatinib `Iclusig` at `NT$1,215–3,280` per tablet, often `NT$100K+` per patient per month) and submit reimbursement claims afterward against monthly-amended **Drug Reimbursement Rules (`藥品給付規定`)**. If an AI assistant serves a stale or misquoted clause — for example, blending a neighboring drug's 5-year cap into a 3-year drug — NHIA auditors deny reimbursement (**NHI Claim Clawbacks, `健保核刪`**), forcing the hospital to eat 100% of the drug cost out of pocket (and under Taiwan's sampling-audit rules, a single error can be multiplied across similar claims). Conversely, serving a repealed restriction forces an eligible cancer patient to pay `NT$100K+/month` out of pocket (`自費`) unnecessarily.

That leaves Taiwan enterprises squeezed between **two very different — yet equally real — constraints**:
- **The Regulatory & Sovereignty Wall (Why Public Cloud APIs Are Off the Table):** Banks reviewing unreleased material filings or credit memos and hospitals handling **PDPA Article 6 special-category health data (`特種個資`)** cannot legally or policy-wise ship raw documents to external public cloud APIs — and regulated Taiwan procurement further enforces **strict Non-PRC AI supply-chain mandates** (ruling out `Qwen`, `DeepSeek`, `BAAI/bge`, and `PaddleOCR`).
- **The CapEx & GPU Budget Wall (Why `$300K+` `8× H100` Racks Aren't an Option for Everyone):** Even when on-premises AI is mandatory, SMBs, regional clinics, and enterprise pilot teams rarely have budget for a half-million-dollar GPU rack just to prove departmental compliance RAG — they need an architecture that runs credibly on a **`$3K` 1-box Single Node OpenShift (`SNO`) node with an `8 GB` GPU**, yet scales out unchanged on the exact same OpenShift manifests during peak filing bursts.

**Why we invested in building and open-sourcing this 3-part reference architecture:** to prove teams don't have to choose between *unregulated public cloud APIs* and *massive GPU CapEx* — disciplined data engineering on **Red Hat OpenShift AI `3.5.6`** delivers auditable, 100% Non-PRC `zh-TW` RAG on `$3K` of bare metal today.

### The Upstream Base Lab & How Lab A3 Extends It
This 3-part lab adapts Red Hat Summit 2026's **[`rhpds/intelligent-apps-python-rag-showroom`](https://github.com/rhpds/intelligent-apps-python-rag-showroom)** (`summit-2026` / `lb1758-1.0.3`) and **[`rhpds/lb1768-intelligent-apps-rag-automation`](https://github.com/rhpds/lb1768-intelligent-apps-rag-automation)** onto our bare-metal **Minisforum MS-01 (`8 vCPU` Free ESXi 8 · `52 GB` RAM · `1× NVIDIA RTX A1000 8 GB / 50W`)** running **OpenShift 4.20 + RHOAI `3.5.6`**.

**What the upstream English cloud workshop covers (3 core pillars):**
- **Automated Document Ingestion:** Dropping English PDFs into **MinIO S3** and parsing them with **Docling** inside **Kubeflow Pipelines (`KFP v2` / `DSPA`)**.
- **Dense Vector Indexing:** Embedding English chunks and storing them in **`Milvus v2.3.10`** (dense-only vector search).
- **RAG Application Serving:** Querying `Milvus` from a Python RAG app backed by a `KServe` / `vLLM` model running on an elastic cloud cluster.

**How Lab A3 pushes four leaps beyond the English cloud workshop:**
1. **100% Non-PRC + Commercial-Safe 5-Layer `zh-TW` Stack** (replacing English `all-MiniLM` and excluding `Qwen`, `DeepSeek`, `BAAI/bge`, `RapidOCR`, and non-commercial rerankers).
2. **`Milvus v2.5.27` Native Unicode `ICU` BM25 + HNSW Hybrid Search & Clause Superseding** (upgrading from `v2.3.10` dense-only Milvus to solve exact Taiwan codes + borderless 2-column NHIA amendments).
3. **Zero Pre-Slicing ("Zero Cheating") + `MLflow 3.14` Audit:** Ingesting **all `293` full untouched pages** of real 2025/2026 Taiwan filings (TSMC `2330`, Cathay FHC `2882`, NHIA Chapter 9 + Dec 2026 amendments) plus **617 official Taiwan Ministry of Justice (`MOJ`) statutory articles**.
4. **Constrained `$3K` Bare-Metal Hardening (`8 vCPU` / `8 GB` VRAM):** Replacing a `4+ vCPU` eventing stack with a **`25m`-CPU MinIO S3 Webhook -> `KFP v2`**, solving `mariadb-dspa` `latin1`, AVX2 `bfloat16`, `2048`-token VRAM overflows, and sizing an `1,800`-company FSC burst.

---

## 2. The Cloud-to-Sovereign Reality Check: Why I Never Hit Half These Bugs on AWS Bedrock (And Which Half Still Break There Anyway)

Having spent years designing cloud architectures as an AWS Solutions Architect, my first honest reaction mid-build was: *"Wait — how come I never hit half of these database, tokenizer, and context-window bugs when building RAG on Amazon Bedrock + Claude?"*

To stay 100% fair and accurate to cloud builders (we verified every AWS behavior below directly against `docs.aws.amazon.com`), the answer splits cleanly into **two halves**: what hyperscalers absorb for you vs. what **still requires real Taiwan `zh-TW` data engineering even on AWS**:

| Engineering Area | Verified 2026 AWS Bedrock / OpenSearch Reality | Sovereign On-Premises RHOAI `3.5.6` Parallel |
| :--- | :--- | :--- |
| **Control Plane & Context Cushion (`C9`, DBs)** | Managed UTF-8 control planes (you never touch an embedded `latin1` MariaDB), managed GPU embed/rerank (`Titan` / `Cohere`), and **`200K`-token Claude windows** — sloppy `top_k=10` retrieval never crashes with `HTTP 400`, it just hides inside a 3–5× monthly API bill. | On an `8 GB` bare-metal GPU (`2048` tokens), **you are the cloud provider**. You inherit every DB charset, CPU instruction set (`AVX2` vs `AVX-512`), and VRAM ceiling — and the `Precision top_3` discipline required to survive on-prem also slashes cloud token bills by ~70%! |
| | | |
| **Complex Tables & Scanned PDFs (`C1`, `C3`)** | Bedrock Knowledge Bases' **free Default Parser extracts raw text only** (drops complex table grids and flat scanned PDFs). Handling dense FSC tables or scanned CPA reports requires opting into paid **Amazon Bedrock Data Automation (BDA)** (per-page billing) or **Foundation Model (FM) as a Parser** (billed per input/output token across every page — expensive across `180,000` burst pages!). Note: **Amazon Textract Core** *does* support Traditional Chinese (`zh-TW`) as Category 3 for `DetectDocumentText`, `Tables`, `Layout`, and `Signatures` (while `Forms`, `Queries`, and `Handwriting` remain unsupported for `zh-TW`). | In sovereign or air-gapped Taiwan environments where PDFs cannot leave the data center, open-source **Docling `TableFormer` + Tesseract 5 (`chi_tra+eng`, Apache 2.0)** runs 100% locally inside `KFP v2` with zero per-page SaaS fees. |
| | | |
| **Chinese Lexical Search (`C5`)** | Amazon OpenSearch Serverless (`AOSS`) defaults to Lucene's `standard` analyzer (splits CJK per-character unigrams), **prepackages the `analysis-icu` (`icu_analyzer`) plugin**, and blocks custom plugins like `IK`/`HanLP`. Leaving AOSS on default settings silently degrades `zh-TW` lexical precision unless you explicitly configure `icu_analyzer`. | **Exact architectural twin:** `Milvus 2.5` also defaults to `standard` (`40%` Recall@3) and jumps to **`80%` (`90%` with rerank + companion)** once you explicitly enable `analyzer_params={"tokenizer": "icu"}`. |
| | | |
| **Partial Clause Amendments (`C7`)** | Bedrock KB `StartIngestionJob` syncs incrementally **at the S3 object (file) level** (and requires `S3 Event -> SQS -> Lambda` to auto-trigger). It does **not** natively drop the legacy right-hand `原給付規定` column of a 2-column NHIA `修訂對照表` or supersede *only* clause `9.67` inside a separate 109-page PDF — you still must build custom transformation logic + `.metadata.json` lifecycle handling. | On RHOAI, we solve the exact same domain problem with **`kfp-s3-webhook` + Docling `bbox.l < 48%` spatial cut + Milvus 2.5 clause-level `status="superseded"`**. |

**The Architect's Takeaway:** When FSC regulations, PDPA Art. 6 health data, or semiconductor trade secrets (`營業秘密`) force a workload onto sovereign OpenShift AI, **you inherit the infrastructure physics that AWS hid — AND you still must solve every Taiwan `zh-TW` document-engineering trap**.

> **Enterprise Operating Model — Structuring Teams for Sovereign On-Premises AI:** In managed public cloud, the cloud provider acts as your platform engineering team behind the scenes, letting application teams focus directly on business logic. When regulated workloads move on-premises, enterprises succeed fastest by **mirroring that same separation of duties internally** across two complementary teams:
> 1. **AI Platform Engineering Team (*Part 1 — This Post*):** Hardens OpenShift AI `3.5.6`, `externalDB` (`utf8mb4`), S3 data planes, `Milvus 2.5`, `vLLM`, `MLflow 3.14`, and Non-PRC base images once — delivering a repeatable, self-service internal AI platform.
> 2. **AI Application & Domain Engineering Team (*Parts 2–3 — Posts #05 & #06*):** Focuses 100% on domain PDF layouts (`FSC`/`NHIA`), clause superseding, retrieval precision, and `MLflow` evaluations — without having to debug GPU drivers, SCCs, or database charsets.

---

## 3. Honesty Scorecard (`2024 -> Dec 2026`) & The 5-Layer Non-PRC Audit

Before claiming victory, let's do an honest reality check on our **10 Taiwan Enterprise RAG Challenges (`C1`–`C10`)** — how far the open ecosystem has actually moved over the last 24 months:

| Era / Stack | Score on 10 Taiwan RAG Bosses | Honest Engineering Reality |
| :--- | :---: | :--- |
| **2024 Baseline** (`PyPDF` + `all-MiniLM` + Dense-Only) | **~1–2 / 10** | Flattens tables, returns `0` bytes on scans, fails CJK exact-code queries, serves stale rules, blows `8 GB` context. |
| | | |
| **Late 2025 Fragmented Point Tools** | **~4–5 / 10** | Solvable only by hand-gluing standalone tools — and most community `zh-TW` stacks depended on PRC weights (`BAAI/bge`, `PaddleOCR`, `Qwen`) that fail Taiwan FSI/healthcare procurement audits. |
| | | |
| **Dec 2026 Out-of-the-Box RHOAI `3.5` Showroom** | **~4–5 / 10** | Great English KFP + Docling foundation, but still fails OOTB on `zh-TW` (`mariadb` `latin1` `1366`, `Milvus v2.3.10`, `all-MiniLM`, borderless NHIA `修訂對照表`, CPU `bfloat16` stall, & `2048` VRAM budget). |
| | | |
| **Our Integrated Lab A3 Sovereign Stack (LIVE)** | **9.5 / 10** | Solves `C1`–`C9` end-to-end on one `$3K` `8 GB` GPU with 100% Non-PRC Apache 2.0 components. The **honest residual `0.5`**: multi-row 10-digit mental arithmetic on a `3B` LLM (`58.73%` vs exact `58.66%` — handed cleanly to Agentic Tool Calling in Lab A5!). |

### Why `Milvus v2.5.27` & 100% Non-PRC Components?
**Goal:** Deliver full Chinese hybrid search and local OCR on one `8 GB` bare-metal node with **zero PRC model weights** and **zero non-commercial licenses**.

RHOAI `3.5.6` does **not** bundle Milvus (`OGX` Playground ships `pgvector`), while Red Hat Summit 2026 (`lb1758-1.0.3`) deploys `Milvus v2.3.10` (dense-only). Upgrading to **`Milvus v2.5.27`** (`04-sr-a3-project-and-milvus25.yaml`, `100m` CPU, `restricted-v2` SCC safe, embedded `etcd` + local LVMS PVC) gives us **native `FunctionType.BM25` + built-in Unicode `ICU` CJK tokenization + server-side `RRFRanker`** in a single pod!

Every single layer of our stack passes a strict **Non-PRC + Commercial-Safe** audit:
1. **Generator LLM:** `Llama-3.2-3B-Instruct` (Meta US / Red Hat OCI ModelCar — identical to Post #03 for unbroken apples-to-apples proof).
2. **Multilingual Embedder:** `ibm-granite/granite-embedding-278m-multilingual` (IBM US, **Apache 2.0**, `768`-dim).
3. **Cross-Encoder Reranker:** `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` (HuggingFace/UKPLab, **Apache 2.0** — explicitly avoiding `jina-reranker-v2`'s non-commercial `CC-BY-NC-4.0` license!).
4. **OCR Engine:** `Tesseract 5` (`chi_tra` + `eng`, **Apache 2.0** — replacing `RapidOCR` / Baidu PP-OCRv4).
5. **CJK Lexical Tokenizer:** `Milvus 2.5` native Unicode **`icu`** (`{"tokenizer": "icu", "filter": ["lowercase", "removepunct"]}`).

---

## 4. Explicit S3 Bucket Separation: Document Repository vs. KFP Artifact Store

**Goal:** Auto-trigger ingestion the instant a new PDF arrives, without letting pipeline temp files create an infinite loop or burning `4+ vCPU` on Kafka.

One architectural detail that constantly trips up first-time OpenShift AI / Kubeflow Pipelines teams is treating "MinIO S3" as one monolithic bucket. In [`03-minio-s3-and-buckets.yaml`](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/manifests/lab-a3/03-minio-s3-and-buckets.yaml), our single MinIO endpoint cleanly separates **two distinct data planes** so you never create an infinite webhook trigger loop:

| MinIO S3 Bucket | Architectural Role | What Lives Inside | Webhook Event Trigger? |
| :--- | :--- | :--- | :--- |
| **`s3://s3-a3-rag-docs`** | **RAG Document Landing Repository** (Application Data Plane) | Raw, untouched enterprise PDFs partitioned by domain prefix (`fsc/`, `nhia/`) — the immutable source of truth for incoming filings & amendments. | **YES** (`s3:ObjectCreated:Put` `*.pdf` -> `kfp-s3-webhook` -> triggers `KFP v2` run) |
| | | | |
| **`s3://pipelines`** | **KFP v2 (`DSPA`) Artifact Store** (Pipeline Execution Plane) | Step-to-step KFP v2 intermediate artifacts (`pdf_artifact`, `triage_json`, `chunks_artifact`, `stats_json`, `upsert_summary`) & scalar `metrics` rendered in the RHOAI Dashboard. | **NO** (wired strictly to `dspa.spec.objectStorage.externalStorage`) |

*(We also pre-provision `s3://milvus` for distributed multi-node Milvus object storage in enterprise production, while our `8 vCPU` SNO standalone Milvus 2.5 writes directly to a local LVMS PVC for zero extra overhead.)*

To keep our `8 vCPU` bare-metal box lean, [`07-kfp-s3-webhook.yaml`](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/manifests/lab-a3/07-kfp-s3-webhook.yaml) replaces a `4+ vCPU` Strimzi Kafka + Knative stack with a **`25m`-CPU Python stdlib webhook bridge** that verifies OpenShift's `service-ca.crt` TLS cert, maps the S3 prefix (`fsc/` vs `nhia/`) into the `domain_profile` KFP parameter, sorts pipeline versions by `created_at desc`, and launches `sovereign-zhtw-rag-ingest` on `ds-pipeline-dspa:8443` within 2 seconds of any S3 PDF upload.

> **Burst Durability & When to Promote to Kafka:** A `25m`-CPU webhook doesn't silently drop files during filing bursts because MinIO buffers webhook events in a local disk-backed queue (`MINIO_NOTIFY_WEBHOOK_QUEUE_DIR_RAG=/tmp/webhooks`, `QUEUE_LIMIT=1000`). Use this lean bridge for edge, SMB, and departmental deployments; promote to **Kafka / Red Hat Streams for Apache Kafka + KEDA** once you exceed `~100+` uploads/sec or need multi-consumer fan-out (RAG + DLP audit + archival) — with zero changes to the KFP v2 pipeline itself.

---

## 5. Five Real RHOAI `3.5.6` Bare-Metal Scars (And Zero-Hack Fixes)

**Goal:** Fix every real bare-metal OpenShift AI `3.5.6` control-plane failure declaratively in Git — zero live pod hot-patches and zero manual database charset hacks.

### Scar #1 (The Showstopper): `mariadb-dspa` `latin1` vs. `zh-TW` KFP v2 (`Error 1366`)
The moment we uploaded `fsc/tsmc-2330-2025-annual.pdf`, `kfp-s3-webhook` returned `HTTP 500`, and `ds-pipeline-api-server` logged:

```text
Failed to create a run: InternalServerError: Failed to store run
s3-fsc-tsmc-2330-2025-annual-072802 to table:
Error 1366 (22007): Incorrect string value: '\xE9\xA0\x98\xE5\x9F\x9F...'
for column `mlpipeline`.`run_details`.`PipelineRuntimeManifest` at row 1
```

Decode those 6 hex bytes: `\xE9\xA0\x98` = **`領`** (`U+9818`) and `\xE5\x9F\x9F` = **`域`** (`U+57DF`) — the literal Chinese word **`領域`** inside our `@dsl.component` Python code!

**Why did this happen — and why didn't we manually alter MariaDB's charset?**
1. **`mariadb-dspa` NEVER stores your PDFs, extracted chunks, or vectors** (those stay native UTF-8 in MinIO S3 and Milvus 2.5). It **only** stores KFP v2 control-plane metadata — including your `@dsl.component` Python source code embedded verbatim inside `PipelineRuntimeManifest`, whose default column charset in RHOAI's embedded MariaDB is **`latin1` (`ISO-8859-1`)**!
2. **Never hand-patch (`ALTER TABLE`) an Operator-managed database pod** (`spec.database.mariaDB.deploy: true`) — it creates undocumented drift and breaks GitOps reproducibility.

Instead, we traced our exact word **`領域`** across all 5 hops using **pure-ASCII Python Unicode escapes (`\u9818\u57df`)** in [`10-compile-kfp-pipeline.py`](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/manifests/lab-a3/10-compile-kfp-pipeline.py):

| Pipeline Hop / Storage Layer | Charset / Format | Exact Value for `領域` | Why It Works |
| :--- | :--- | :--- | :--- |
| **1. `10-compile-kfp-pipeline.py` (Git)** | 7-bit ASCII (`12` bytes) | `\u9818\u57df` | Standard Python string-literal Unicode escape. |
| | | | |
| **2. `mariadb-dspa` (`PipelineRuntimeManifest`)** | `latin1` (stores ASCII `< 0x7F`) | `\\u9818\\u57df` | Every byte is `< 0x7F` -> **`HTTP 200`** with zero DB hacks! |
| | | | |
| **3. KFP Worker Pod (`ephemeral_component.py`)** | Python 3.12 Unicode `str` in RAM | `領域` (`U+9818`, `U+57DF`) | **Python's own parser** decodes `\u9818\u57df` back into real Chinese the instant the component starts! |
| | | | |
| **4. `s3://pipelines` & `Milvus 2.5` (`VARCHAR`)** | **Native UTF-8** (`6` bytes) | `[領域:FSC \| 對象:2882 \| ...]` | Stored as authentic UTF-8 Traditional Chinese — **never** `\u9818\u57df`. |
| | | | |
| **5. `Milvus ICU`, `Granite 278M`, `Llama-3.2-3B`** | **Native UTF-8 `zh-TW`** | `領域` | Every search tokenizer, embedder, and LLM operates on real Traditional Chinese. |

> **3-Pattern Enterprise Decision Matrix for `Error 1366`:**
> 1. **Pure-ASCII `\uXXXX` Escapes *(Used in Lab A3)*:** 100% portable on default embedded `latin1` RHOAI labs (also keep KFP `display_name` and S3 keys plain ASCII like `tsmc-2330-2025-annual.pdf` since the Dashboard renders run names literally).
> 2. **Thin KFP Wrapper + Baked Container Module / `ConfigMap`:** Keep raw UTF-8 `zh-TW` regexes inside `rag-worker:latest` (e.g., `import tw_profiles; tw_profiles.parse(...)`) so CJK source text never enters MariaDB at all.
> 3. **External `utf8mb4` Database (`dspa.spec.database.externalDB`):** Red Hat's officially supported **production HA** configuration (mutually exclusive with `mariaDB.deploy: true`), pointing to an enterprise MariaDB (`>= 10.5`) or MySQL (`8.x` with `mysql_native_password`) provisioned upfront with `utf8mb4`.

### Scar #2: `IBM Granite 278M` CPU `bfloat16` Stall + `Docling` Whitespace Bloat (`-54.6%`)
Our first full 92-page TSMC ingestion stalled for **>20 minutes** in `embed_milvus_delta_upsert`. Two silent culprits compounded together:
- **Intel `i9-13900HK` lacks AVX-512 BF16:** `ibm-granite/granite-embedding-278m-multilingual` defaults to `torch.bfloat16`, forcing PyTorch on CPU into slow scalar emulation. Adding **`.float()`** (native AVX2 `float32`) + `max_seq_length = 384` immediately benchmarked **`1.42×` faster** (`4.35s -> 3.07s` per 16-chunk batch).
- **Docling Markdown Table Space Bloat:** Docling pretty-printed ~480,000 alignment spaces inside 97 TSMC tables (`728K` Markdown chars vs. `243K` real text -> `1,412` bloated chunks!). Adding a 3-line `compact_md()` whitespace normalizer collapsed TSMC from **`1,412` -> `641` clean chunks (`-54.6%` bloat)**!

### Scar #3: `ds-pipeline-scheduledworkflow-dspa` `unknown time zone Asia/Taipei`
Setting `cronScheduleTimezone: Asia/Taipei` in `DSPA v1` put `scheduledworkflow` into `CrashLoopBackOff` because RHOAI's minimal UBI Go container omits `/usr/share/zoneinfo` (`tzdata`). **Fix:** Set `cronScheduleTimezone: UTC` in [`05-dspa-kfp-v2.yaml`](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/manifests/lab-a3/05-dspa-kfp-v2.yaml) -> `1/1 Running` in 20 seconds.

### Scar #4: Bare-Metal `platform: none` Image Registry (`Removed`) + Fedora 40 Python 3.12
On `platform: none` SNO, `co/image-registry` reports `Available=True` even while `managementState: Removed` — causing `BuildConfig/rag-worker` to reject builds with `InvalidOutput`. **Fix:** Provision a `20Gi` LVMS PVC (`08a-enable-internal-registry.yaml`) and patch `configs.imageregistry` to `Managed` + `Recreate`. We also pinned `08-rag-worker-build.yaml` to **`fedora:40` (Python 3.12)** + CPU-only PyTorch so `Docling 2.x`, `Tesseract 5 (chi_tra/eng)`, `Granite 278M`, `mMARCO`, and `pymilvus 2.5` built cleanly on the first pass (`13m37s`).

### Scar #5: `MLflow 3.14` `/mlflow` Subpath, Workspace RBAC, & `Milvus` UTF-8 Byte Width
- RHOAI `3.5.6` mounts embedded MLflow under **`/mlflow`** (`https://mlflow.redhat-ods-applications.svc.cluster.local:8443/mlflow`) and enforces OpenShift workspace RBAC — solved declaratively by adding an `edit` `RoleBinding` for `ServiceAccount/kfp-s3-webhook` in `07-kfp-s3-webhook.yaml`.
- **`Milvus 2.5` `VARCHAR(64)` measures UTF-8 BYTES, not characters!** A 24-character Traditional Chinese statute title = `74` UTF-8 bytes (`> 64`), throwing `MilvusException code=1100`. Always size CJK `VARCHAR` columns at **3× character count** or use compact ASCII keys (`clause_id = f"{pcode}-{art_no}"`, `< 20` bytes).

---

## 6. Live KFP v2 Proof & Real `1,800`-Company FSC Filing Burst Sizing

With all 5 scars resolved, we dropped **all `293` untouched real pages** into `s3://s3-a3-rag-docs` (`fsc/` and `nhia/`). Every single file auto-triggered `kfp-s3-webhook` -> `KFP v2` -> `Milvus 2.5`:

![Live Red Hat OpenShift AI 3.5.6 KFP v2 DAG for TSMC 2025 92-page annual report showing green Complete status and right-hand Scalar Metrics drawer with docling_elapsed_sec 289.81, inserted_chunks 641, and pages 92](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/01-kfp-v2-tsmc-dag-metrics.png)

_Figure 2: Live RHOAI `3.5.6` `KFP v2` run `s3-fsc-tsmc-2330-2025-annual-081415` — all 4 stages green `Complete` with right-hand Scalar Metrics showing **`pages: 92`**, **`docling_elapsed_sec: 289.81` (`0.317 p/s`)**, and **`inserted_chunks: 641`**._

![Live Red Hat OpenShift AI 3.5.6 Pipelines Runs view showing all multi-industry green Complete runs across NHIA Ch.9, Cathay FHC 2882, TSMC 2330, and Cathay 0-byte scanned CPA OCR](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/02-kfp-v2-runs-multi-industry.png)

_Figure 3: Live multi-industry `Pipelines -> Runs` dashboard — `nhia-sec9-1151123` (`109p`, `179.73s`, `318` chunks), `cathay-2882-2025-annual` (`82p`, `482.4s`, `379` chunks), `tsmc-2330-2025-annual` (`92p`, `289.81s`, `641` chunks), and `cathay-2882-cpa-scanned-ocr` (`1p` 0-byte scan, `10.85s`, `8` chunks)._

> **Capacity-Planning Lesson — Why `82` Pages Took `1.66×` Longer Than `92` Pages:** Notice Cathay FHC (`82p`, `482.4s`) took significantly longer than TSMC (`92p`, `289.81s`). **Docling throughput scales with visual/table density, not raw page count:** Cathay's financial-holding report packs dense 40-row IFRS-17 insurance statements, embedded raster graphics, and red corporate chop seals (`印鑑`) that trigger heavier `TableFormer` and OCR passes. Always size ingestion clusters from your *densest* real filings (`0.296 p/s` blended across our corpus), never clean text-only PDFs.

### Grounded Apr–Jun `1,800`-Company Burst Sizing Math
**Goal:** Prove how a `$3K` single-node pipeline scales horizontally to ingest all `~180,000` annual Taiwan FSC filing pages inside one business day — then scales back to zero.

Anchored directly on our live measured **TSMC `92p` Docling throughput (`0.317 pages/sec` on 4 CPU cores)** — and `0.296 p/s` blended across all `293` dense FSC + NHIA pages — here is the exact OpenShift capacity math for Taiwan's annual **Apr–Jun `1,800`-company (`~180,000`-page)** filing burst:

![Plane 1 Measured Throughput chart showing Taiwan FSC 1,800-company 180,000-page burst sizing across 1 CPU worker 157.5h, 20 ephemeral KFP ParallelFor CPU workers 7.9h, and 4 GPU workers under 2h alongside compact_md -54.6 percent and float32 1.42x tuning wins](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/06-burst-sizing-and-optimization.png?v=2)

_Figure 4: Measured burst sizing (`180,000` pages at live `0.317 p/s`) — **1 CPU worker = `157.5 hrs` (`6.6 days`)** -> **`20` ephemeral OpenShift `KFP v2` `ParallelFor` CPU workers = `7.9 hrs` (`1` business day, scales to `0` after June!)** -> **`4×` GPU Docling pods = `< 2 hrs`**._

---

## Up Next: Part 2 — Taming Real Taiwan PDFs (`C1`–`C4` & `C7`)

Now that our sovereign event-driven platform is hardened and sized, **[Part 2 (Post #05)](https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402)** zooms directly into the real 250-DPI Taiwan PDF pages — with **red ground-truth boxes**, under-the-hood `Docling TableFormer` / spatial `bbox.l < 48%` mechanics, and live `Milvus 2.5` `[SUPERSEDED]` vs. `[ACTIVE]` proofs for our 5 hardest document-engineering bosses!

All declarative manifests and harnesses for this 3-part lab live in **[`manifests/lab-a3/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a3)**.
