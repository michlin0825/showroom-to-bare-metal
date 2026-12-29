# Lab A3 — Sovereign Enterprise RAG (zh-TW) on Red Hat OpenShift AI 3.5.6

Modular, declarative, zero-secret manifests, evaluation harnesses, and committed telemetry adapted from Red Hat Summit 2026's **[rhpds/intelligent-apps-python-rag-showroom](https://github.com/rhpds/intelligent-apps-python-rag-showroom)** (`summit-2026` / `lb1758-1.0.3`) and **[rhpds/lb1768-intelligent-apps-rag-automation](https://github.com/rhpds/lb1768-intelligent-apps-rag-automation)**, hardened on **OpenShift 4.20 SNO (ESXi 8 GPU passthrough) + Red Hat OpenShift AI 3.5.6 (`eus-3.5`) + Milvus 2.5.27 + 1× NVIDIA RTX A1000 (8 GB / 50 W)**.

- **Part 04 (Ingestion Control Plane — Purely Infra):** [Sovereign RAG on OpenShift AI 3.5: Six Silent Bugs That Corrupt Your Index](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k) · [Markdown source](../../blog/04-rhoai35-sovereign-zhtw-rag-platform-scars.md)
- **Part 05 (Document Parsing & Temporal Lifecycle — Healthcare NHIA):** [Valid Markdown, Wrong Medicine: Auditing Healthcare PDFs for RAG](https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402) · [Markdown source](../../blog/05-rhoai35-taiwan-pdf-docling-nhia-delta.md)
- **Part 06 (Online Retrieval & 8 GB Serving Physics — FSI Cathay 2882):** [Retrieval Precision Before Parameter Scale on OpenShift AI 3.5](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4) · [Markdown source](../../blog/06-rhoai35-milvus-icu-8gb-gpu-tmmlu-rag.md)

---

## Commercial-Safe, Non-PRC 5-Layer Stack (UBI 9.7 Runtime, Zero AGPL)

| Layer | Active Component | License / Origin |
| :--- | :--- | :--- |
| **Generator LLM** | Llama-3.2-3B-Instruct (Red Hat OCI ModelCar on vLLM v0.24.0) | Meta (US), Meta Llama 3.2 Community License |
| **Multilingual Embedder** | `ibm-granite/granite-embedding-278m-multilingual` (768-dim, AVX2 `float32` at 384 tok) | IBM (US), Apache 2.0 |
| **Cross-Encoder Reranker** | `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` | HuggingFace / UKPLab, Apache 2.0 |
| **Document Parser & OCR** | Docling 2.x TableFormer + Tesseract 5 (`chi_tra+eng`, harvested from CentOS Stream 9 CRB+EPEL into UBI 9.7) | IBM / Red Hat (MIT) + Google (Apache 2.0) |
| **Vector + Lexical Store** | Milvus v2.5.27 standalone (HNSW Cosine + `chinese` / `icu` BM25 + RRF) | LF AI & Data, Apache 2.0 |

*(Zero Fedora 40 EOL, zero AGPL `pymupdf`, zero public MinIO or vLLM Routes — ClusterIP-only — and least-privilege `rag-mlflow-writer` RBAC verified via `oc auth can-i` and Kubernetes `SubjectAccessReview`.)*

---

## Committed Live Telemetry (`lab_a3_results.json`)

- **Plane 1A Ingestion Control Plane (`#04`):**
  - **Granite 278M CPU 3-Arm Micro-Bench (8 vCPU):** `bfloat16/512` = 46.11 s -> `float32/512` = 9.76 s (**4.73×**) -> `float32/384` = 6.96 s (**1.40×** / **6.63× combined**).
  - **Live 4-Filing Concurrent Burst (284 pages total):** `cathay-2882` (82p, 15.4 min / 608.8 s Docling), `tsmc-2330` (92p, 18.2 min / 646.3 s Docling), `nhia-sec9` (109p, 9.3 min / 273.9 s Docling — 2.02× slower than 135.7 s solo), `cathay-cpa` (1p scan, 3.9 min / 88.1 s Docling); peak 6.41 cores across two concurrent `rag-worker` pods.
  - **6 Silent Data-Integrity Bugs Fixed (`27/27` in `15-test-ingestion-lifecycle.py` + live repeat-amendment `SUCCEEDED`):** Per-page 0-byte OCR fallback, dynamic S3-path issuer/year extraction, effective-date revival guard, insert-before-delete on both same-`doc_hash` and soft-superseding windows, idempotent repeat amendment delivery, multi-clause notice splitting, full-chapter/price-list/clause-table retirement, and webhook HTTP 500 on missing pipeline/versions or DSPA errors (`NetworkPolicy` isolated).
- **Plane 1B Healthcare Parsing & Temporal Lifecycle (`#05` — NHIA Ch. 9):**
  - **100-Cell Live Milvus NHIA PD-L1 TableFormer Audit:** **87 / 100 clean cells** across 10 rows (13 corrupted cells across P013 [2], P044 [1 merged contradiction], P051 [2], P072 [8]; zero trailing truncation).
  - **Controlled 2×2 OCR Physics (NHIA Ch. 9 p.1, 989 chars / 118 digits mostly dates):** `Direct 200 DPI` 13.75% full / 9.32% digit (`5->5/6`), `Docling 200 DPI` 24.47% / 8.47% (`0->5/6`), `Direct 300 DPI` 16.28% / 12.71% (`4->4/6`), `Docling 300 DPI` 18.81% / 13.56% (`0->4/6`); Docling internally resamples at 216 DPI (`scale = 3.0`).
  - **Temporal Lifecycle Proof (Clause 9.67 Ponatinib):** Staged `116/01/01` bulletin (`header_bbox` route) & price rows as `scheduled` on `as_of=1151229`, simulated cutover on `as_of=1160101` (Asia/Taipei UTC+8 default clock), blocked old `115/11/23` re-upload via live Revival Guard, and verified full-chapter/price-list/clause-table retirement (`27/27`).
- **Plane 2 Financial Retrieval & 8 GB Serving Physics (`#06` — Cathay Financial `2882`):**
  - **Symmetric 6-Stage Milvus 2.5 Comparison (N = 18 answerable):** `std_bm25` 0.0% (3.1 ms) -> `dense_only` 50.0% (1.7 ms) -> `icu_hybrid` 61.1% (2.8 ms) -> `icu_bm25` 83.3% (2.6 ms) -> `hero_rerank` 83.3% (0.741 MRR, 1,211.9 ms) -> **`chinese_bm25` 94.4% (17/18, 0.787 MRR, 2.2 ms — 551× faster)**.
  - **Hand-Audited 2×2 Matrix (N = 20: 10 Dev + 10 Held-Out):** `3B Naive top-10` 0/20 (20/20 HTTP 400), `3B No-RAG` 2/20 (10.0%), `120B No-RAG` 4/20 (20.0%), `3B Fair Naive top-3` 4/20 (20.0%), **`3B Tuned RAG` 10/20 (50.0%, p = 0.0078 vs 3B No-RAG; p = 0.0313 vs Naive top-3)**, **`120B Tuned RAG` 13/20 (65.0%, p = 0.0039 vs 120B No-RAG)**.
  - **8 GB RTX A1000 Physics (`--max-model-len=2048`, 7,475 / 8,188 MiB):** Controlled 5-pass prefix-caching A/B cut warm TTFT **4.79×** (`--no-enable-prefix-caching` 273.6 ms -> `--enable-prefix-caching` **57.1 ms**); isolated CPU rerank cut **2.47×** (2,821.7 ms -> 1,141.6 ms on N = 9 Dev at 88.9% R@3); Llama-3 zh-TW tokenization measured **0.802–0.933 tok/char**.

---

## Manifest & Harness Inventory

| File | Purpose |
| :--- | :--- |
| `00-rhoai-operator.yaml` | Installs `rhods-operator` (`eus-3.5`, 3.5.6) tuned to 25m CPU for 8 vCPU SNO |
| `01-rhoai-dsc.yaml` | Lean 4-component `DataScienceCluster` v2 (`dashboard`, `kserve`, `aipipelines`, `mlflowoperator` = `Managed`) |
| `02-mlflow-and-gpu-profile.yaml` | Embedded MLflow 3.14.0 (25m CPU, LVMS PVC) + `HardwareProfile/nvidia-rtx-a1000-8gb` |
| `03-minio-s3-and-buckets.yaml` | ClusterIP-only MinIO S3 (`quay.io/rhpds/minio`, zero public Route) + bucket split (`s3://s3-a3-rag-docs` vs. `s3://pipelines`) |
| `04-sr-a3-project-and-milvus25.yaml` | Project `sr-a3-rag-zhtw` + standalone Milvus v2.5.27 (`restricted-v2` SCC safe, embedded etcd, LVMS PVC) |
| `05-dspa-kfp-v2.yaml` | `DataSciencePipelinesApplication` v1 (`cronScheduleTimezone: UTC`, 25m CPU × 7 components, `mlflow.integrationMode: AUTODETECT`) |
| `06-llama32-vllm-prefix-cache.yaml` | ClusterIP-only Llama-3.2-3B-Instruct OCI ModelCar on vLLM v0.24.0 (`--max-model-len=2048 --enable-prefix-caching`) |
| `07-kfp-s3-webhook.yaml` | 25m-CPU Python 3.12 UBI 9.7 webhook -> DSPA `:8443` (HTTP 500 on failure, least-privilege `rag-mlflow-writer` RBAC) |
| `08a-enable-internal-registry.yaml` | 20 Gi LVMS PVC (`image-registry-storage`) required before enabling internal registry on `platform: none` SNO |
| `08-rag-worker-build.yaml` | Multi-stage OpenShift `BuildConfig`: CentOS Stream 9 CRB+EPEL Tesseract harvester -> UBI 9.7 Python 3.12 + Docling 2.x + Granite 278M + mMARCO (zero AGPL) |
| `09-rag-runner.yaml` | 25m-CPU in-cluster evaluation/upload runner pod wired to `VLLM_URL` and `MLFLOW_TRACKING_URI` |
| `10-compile-kfp-pipeline.py` | Pure-ASCII `\uXXXX` KFP v2 DAG `sovereign-zhtw-rag-ingest` (per-page OCR, dynamic `原給付規定` cut, line-anchored regex, `as_of_roc_int` staging, insert-before-retire, Revival Guard) |
| `11-s3-upload-and-check.py` | S3 corpus upload, KFP v2 run status, and Milvus active/scheduled/superseded inspection CLI |
| `13-run-plane1-and-plane2-proofs.py` | Complete Plane 2 Cathay 2882 benchmark harness (6-stage Milvus comparison, 2×2 3B/120B matrix, Naive top-3/top-10, 3-arm Granite & rerank micro-benches, MLflow 3.14 logging) |
| `14-demo-c7-delta-and-c1-diff.py` | Live NHIA Clause 9.67 temporal delta + OCR/parser diff verifier |
| `15-test-ingestion-lifecycle.py` | Standalone 27-case adversarial test harness covering all 6 silent data-integrity bugs, missing-pipeline HTTP 500, repeat amendment delivery, mid-write crash injection, trailing-dot clause regex, table-route leak check, and full-chapter/price/clause-table retirement |
| `lab_a3_results.json` | Committed raw metrics, 27/27 test receipt, live Dual-SA RBAC/NetPol/repeat-delivery receipt, 2×2 OCR & 100-cell NHIA audit, 6-stage retrieval table, and all 20 verbatim Cathay 2882 answers |
