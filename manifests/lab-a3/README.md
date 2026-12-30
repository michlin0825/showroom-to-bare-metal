# Lab A3 — Sovereign Enterprise RAG (zh-TW) on Red Hat OpenShift AI 3.5.7

Modular, declarative, zero-secret manifests, evaluation harnesses, and committed telemetry adapted from Red Hat Summit 2026's **[rhpds/intelligent-apps-python-rag-showroom](https://github.com/rhpds/intelligent-apps-python-rag-showroom)** (`summit-2026` / `lb1758-1.0.3`) and **[rhpds/lb1768-intelligent-apps-rag-automation](https://github.com/rhpds/lb1768-intelligent-apps-rag-automation)**, hardened on **OpenShift 4.20.43 SNO (ESXi 8 GPU passthrough) + Red Hat OpenShift AI 3.5.7 (`eus-3.5`) + Milvus 2.5.27 + 1× NVIDIA RTX A1000 (8 GB / 50 W)**.

- **Part 04 (Ingestion Control Plane — Purely Infra):** [Sovereign RAG on OpenShift AI 3.5: Six Silent Bugs That Corrupt Your Index](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k) · [Markdown source](../../blog/04-rhoai35-sovereign-zhtw-rag-platform-scars.md)
- **Part 05 (Document Parsing & Temporal Lifecycle — Healthcare NHIA):** [Valid Markdown, Wrong Medicine: Auditing Healthcare PDFs for RAG](https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402) · [Markdown source](../../blog/05-rhoai35-taiwan-pdf-docling-nhia-delta.md)
- **Part 06 (Query & Serving Pipeline — FSI Cathay 2882):** [When Search Misses, Small Models Invent: 3B vs. 120B RAG on OpenShift AI](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4) · [Markdown source](../../blog/06-rhoai35-milvus-icu-8gb-gpu-tmmlu-rag.md)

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

### Component Swap Trade-Offs (Referenced by Post #06)

| Pipeline Hop | Active Component (RHOAI 3.5 Tier) | Alternatives & Trade-Offs |
| :--- | :--- | :--- |
| **Keyword Search** | Milvus 2.5 `chinese` BM25 (Community / Self-Managed) | Avoids dual-DB sync drift vs. Elasticsearch on 52 GB SNO; dictionary segmentation fixes default 0% Chinese recall (SLA teams pair Zilliz or OpenSearch/pgvector) |
| **Semantic Embedder** | `granite-embedding-278m-multilingual` (Apache 2.0, US) | Fits non-PRC open-weight policies (over `BAAI/bge-m3`) while keeping embeddings offline on CPU with zero GPU VRAM tax |
| **Reranker** | `mmarco-mMiniLMv2-L12-H384-v1` (Apache 2.0, EU) | Same non-PRC offline posture (over `bge-reranker-v2-m3` or Cohere API); skipped on CPU after proving +1.17 s cost for +1/48 net hit |
| **Serving & Ledger** | KServe + vLLM (GA) · MLflow 3.14 (Managed since 3.4) | OCI-packaged Llama-3.2-3B ModelCar fits 8 GB VRAM; on enterprise L40S/H100 clusters, the same RHOAI ServingRuntime scales to 70B–120B on-premises |

*(Full CLI scorecard snapshot archived in `../../assets/a3/09-plane2-live-scorecard-terminal.png`.)*

---

## Committed Live Telemetry (`lab_a3_results.json`)

- **Plane 1A Ingestion Control Plane (`#04`):**
  - **Granite 278M CPU 3-Arm Micro-Bench (8 vCPU):** `bfloat16/512` = 46.11 s -> `float32/512` = 9.76 s (**4.73×**) -> `float32/384` = 6.96 s (**1.40×** / **6.63× combined**).
  - **Live 4-Filing Concurrent Burst (284 pages total):** `cathay-2882` (82p, 15.4 min / 608.8 s Docling), `tsmc-2330` (92p, 18.2 min / 646.3 s Docling), `nhia-sec9` (109p, 9.3 min / 273.9 s Docling — 2.02× slower than 135.7 s solo), `cathay-cpa` (1p scan, 3.9 min / 88.1 s Docling); peak 6.41 cores across two concurrent `rag-worker` pods.
  - **6 Silent Data-Integrity Bugs Fixed (`37/37` in `15-test-ingestion-lifecycle.py` + live MinIO pod-restart PVC retry & repeat-amendment `SUCCEEDED`):** Per-page 0-byte OCR fallback, dynamic S3-path issuer/year extraction, effective-date & upload-order revival guard (`v1 -> v2 -> v1` blocked), insert-before-delete on both same-`doc_hash` and soft-superseding windows, idempotent repeat amendment delivery, same-date corrected notices, restated FSC annual reports, reading-order multi-page table binding (`PictureItem` excluded), prose-only table preservation, full-chapter/price-list retirement, and webhook HTTP 500 backed by a `1 Gi` `minio-queue` PVC (`/var/lib/minio-queue`, `NetworkPolicy` isolated).
- **Plane 1B Healthcare Parsing & Temporal Lifecycle (`#05` — NHIA Ch. 9):**
  - **100-Cell Live Milvus NHIA PD-L1 TableFormer Audit:** **87 / 100 clean cells** across 10 rows (13 corrupted cells across P013 [2], P044 [1 merged contradiction], P051 [2 dropped cells], P072 [8]; zero trailing truncation).
  - **Controlled 2×2 OCR Limits (NHIA Ch. 9 p.1, 989 chars / 118 digits mostly dates):** `Direct 200 DPI` 13.75% full / 9.32% digit (`5->5/6`), `Docling 200 DPI` 24.47% / 8.47% (`0->5/6`), `Direct 300 DPI` 16.28% / 12.71% (`4->4/6`), `Docling 300 DPI` 18.81% / 13.56% (`0->4/6`); CJK space stripping lifted Docling from 0/6 to 5/6 phrases, while higher DPI did not improve single-page digits in either tool.
  - **Temporal Lifecycle Proof (Clause 9.67 Ponatinib & Live Ch. 9 `p.51–54`):** Staged `116/01/01` bulletin (`header_bbox` route) & price rows as `scheduled` on `as_of=1151229`, simulated cutover on `as_of=1160101` (Asia/Taipei UTC+8 default clock), blocked old `115/11/23` re-upload via live Revival Guard, re-ingested live Chapter 9 confirming `p.51–54` PD-L1 tables carry `clause_id = 9.69` (`0` picture-as-table chunks), and verified prose-only table preservation + full-chapter/price-list/same-date-order retirement in the stand-in harness (`37/37`).
- **Query & Serving Pipeline (`#06` — Cathay Financial `2882`, Stratified `N = 60`, Exact-Number Graded):**
  - **Symmetric 7-Stage Milvus 2.5 Comparison (N = 48 Real, Exact-Number Sent-Text Recall@3):** `std_bm25` 0.0% (2.5 ms) -> `dense_only` 35.4% (6.3 ms) -> `icu_hybrid` 45.8% (3.9 ms) -> `icu_bm25` 54.2% (2.1 ms) -> `icu_hybrid_rerank` 58.3% (1,156.5 ms) -> **`chinese_bm25` 58.3% (28/48; Full 62.5%, 3.5 ms — 330× faster, p = 1.0)** -> `chinese_hybrid_rerank` 60.4% (Full 64.6%, 1,173.8 ms, +1 hit p = 1.0). `mMARCO < 2.5` gate audit (N = 60): blocked 9/12 traps, falsely blocked 7/48 (14.6%) real queries.
  - **Stratified `N = 60` Matrix (`cathay_2882_eval_60.json`: 20 carried over + 40 brand-new unseen; 48 Real + 12 Traps, Unified `chinese_bm25` Row-Aware):** `3B Naive top-10` 0/60 (60/60 HTTP 400), `3B No-RAG` 12/60 (0/48 real, 12/12 traps), `120B No-RAG` 14/60 (2/48 real, 12/12 traps), `3B Fair Naive top-3` 20/60 (13/48 real, 7/12 traps), **`3B Chinese BM25 RAG` 31/60 (51.7%: 23/48 real, 8/12 traps, 15 wrong figures / 20 wrong facts; p = 0.0433 vs Naive top-3, p = 0.00151 vs 120B No-RAG)**, **`120B Chinese BM25 RAG` 38/60 (63.3%: 26/48 real, 12/12 traps, 1 wrong figure / 2 wrong facts; wrong-figure gap p = 0.00012, wrong-facts p = 0.000008; 11 vs 0 wrong figures p = 0.0010 & 15 vs 0 wrong facts p = 0.00006 on 40 unseen Qs)**. Answer IN sent text (28 Qs): 3B 21/28 (2 wrong figs) vs 120B 24/28 (1 wrong fig, 3 cautious refusals `HO-02/HO-05/HO-07`); Answer MISSING/TRAP (32 Qs): 3B invented 13 wrong figs (18 wrong facts) vs 120B 0 wrong figs (1 wrong fact).
  - **8 GB RTX A1000 Physics (`--max-model-len=2048`, 7,475 / 8,188 MiB):** Row-aware `chinese_bm25` top-3 averaged 1,003 prompt tokens (max 1,428, 0/60 overflows, cured FSI-08 `NT$3` cut); controlled 5-pass prefix-caching A/B on shared filing context cut warm TTFT **4.79×** (273.6 ms -> **57.1 ms**); isolated CPU rerank cut **2.47×** (2,821.7 ms -> 1,141.6 ms); Llama-3 zh-TW tokenization measured **0.802–0.933 tok/char**.

---

## Manifest & Harness Inventory

| File | Purpose |
| :--- | :--- |
| `00-rhoai-operator.yaml` | Installs `rhods-operator` (`eus-3.5`, 3.5.7) tuned to 25m CPU for 8 vCPU SNO |
| `01-rhoai-dsc.yaml` | Lean 4-component `DataScienceCluster` v2 (`dashboard`, `kserve`, `aipipelines`, `mlflowoperator` = `Managed`) |
| `02-mlflow-and-gpu-profile.yaml` | Embedded MLflow 3.14.0 (25m CPU, LVMS PVC) + `HardwareProfile/nvidia-rtx-a1000-8gb` |
| `03-minio-s3-and-buckets.yaml` | ClusterIP-only MinIO S3 (`quay.io/rhpds/minio`, zero public Route), bucket split (`s3://s3-a3-rag-docs` vs. `s3://pipelines`), and dedicated `1 Gi` `minio-queue` PVC (`/var/lib/minio-queue`) |
| `04-sr-a3-project-and-milvus25.yaml` | Project `sr-a3-rag-zhtw` + standalone Milvus v2.5.27 (`restricted-v2` SCC safe, embedded etcd, LVMS PVC) |
| `05-dspa-kfp-v2.yaml` | `DataSciencePipelinesApplication` v1 (`cronScheduleTimezone: UTC`, 25m CPU × 7 components, `mlflow.integrationMode: AUTODETECT`) |
| `06-llama32-vllm-prefix-cache.yaml` | ClusterIP-only Llama-3.2-3B-Instruct OCI ModelCar on vLLM v0.24.0 (`--max-model-len=2048 --enable-prefix-caching`) |
| `07-kfp-s3-webhook.yaml` | 25m-CPU Python 3.12 UBI 9.7 webhook -> DSPA `:8443` (HTTP 500 on failure, least-privilege `rag-mlflow-writer` RBAC) |
| `08a-enable-internal-registry.yaml` | 20 Gi LVMS PVC (`image-registry-storage`) required before enabling internal registry on `platform: none` SNO |
| `08-rag-worker-build.yaml` | Multi-stage OpenShift `BuildConfig`: CentOS Stream 9 CRB+EPEL Tesseract harvester -> UBI 9.7 Python 3.12 + Docling 2.x + Granite 278M + mMARCO (zero AGPL) |
| `09-rag-runner.yaml` | 25m-CPU in-cluster evaluation/upload runner pod wired to `VLLM_URL` and `MLFLOW_TRACKING_URI` |
| `10-compile-kfp-pipeline.py` | Pure-ASCII `\uXXXX` KFP v2 DAG `sovereign-zhtw-rag-ingest` (per-page OCR, dynamic `原給付規定` cut, line-anchored regex, `as_of_roc_int` staging, insert-before-retire, Revival Guard) |
| `11-s3-upload-and-check.py` | S3 corpus upload, KFP v2 run status, and Milvus active/scheduled/superseded inspection CLI |
| `13-run-plane1-and-plane2-proofs.py` | Stratified N = 60 Cathay 2882 benchmark harness (7-stage Sent-Text Recall@3, mMARCO 2.5 gate audit, unified Path 1 `chinese_bm25` row-aware 2×2 matrix, wrong-figure classification, MLflow 3.14 logging) |
| `cathay_2882_eval_60.json` | Pre-committed 60-question stratified Cathay 2882 suite (48 real across 5 difficulty categories + 12 realistic traps across wrong-year, missing-detail, and wrong-company) |
| `14-demo-c7-delta-and-c1-diff.py` | Live NHIA Clause 9.67 temporal delta + OCR/parser diff verifier |
| `15-test-ingestion-lifecycle.py` | Standalone 37-case adversarial test harness covering all 6 silent data-integrity bugs, missing-pipeline HTTP 500, repeat amendment delivery, mid-write crash injection, trailing-dot clause regex, table-route leak check, same-date & restated upload-order guards (`v1 -> v2 -> v1`), `PictureItem` exclusion, end-to-end amendment table replacement + keep-table replay, and reading-order multi-page table binding |
| `lab_a3_results.json` | Committed raw metrics, 37/37 test receipt, live Dual-SA RBAC/NetPol/MinIO-pod-restart/Ch.9-reading-order/repeat-delivery receipts, 2×2 OCR & 100-cell NHIA audit, 7-stage N = 48 retrieval, and all 360 verbatim N = 60 Cathay 2882 answers |
