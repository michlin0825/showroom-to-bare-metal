# Lab A3 — Sovereign Enterprise RAG (zh-TW) on Red Hat OpenShift AI 3.5.6

Modular, declarative, zero-secret manifests and Python ingestion/evaluation pipelines adapted from Red Hat Summit 2026's **[rhpds/intelligent-apps-python-rag-showroom](https://github.com/rhpds/intelligent-apps-python-rag-showroom)** (`summit-2026` / `lb1758-1.0.3`) and **[rhpds/lb1768-intelligent-apps-rag-automation](https://github.com/rhpds/lb1768-intelligent-apps-rag-automation)**, hardened on bare-metal **OpenShift 4.20 SNO + Red Hat OpenShift AI 3.5.6 (`eus-3.5`) + Milvus 2.5.27 + 1× NVIDIA RTX A1000 (8 GB / 50 W)**.

- **Part 1 Deep Dive (Live on Dev.to — Platform, AWS Reality Check, Scars, & Burst):** [Building Sovereign zh-TW RAG on OpenShift AI 3.5: AWS Bedrock Reality Check, 5 Bare-Metal Scars, & KFP v2 Burst Sizing](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k) · [Markdown source](../../blog/04-rhoai35-sovereign-zhtw-rag-platform-scars.md)
- **Part 2 Deep Dive (Live on Dev.to — Plane 1 Taiwan PDF Crops):** [Taming Real Taiwan PDFs for Sovereign RAG: Docling TableFormer, 0-Byte CPA OCR, & NHIA Clause Superseding](https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402) · [Markdown source](../../blog/05-rhoai35-taiwan-pdf-docling-nhia-delta.md)
- **Part 3 Deep Dive (Live on Dev.to — Plane 2 Milvus ICU, 8 GB VRAM, TMMLU+, & MLflow 3.14):** [Retrieval Precision Before Parameter Scale: Milvus 2.5 ICU Hybrid RAG, 8 GB VRAM Prefix Caching, & Closing Taiwan TMMLU+](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4) · [Markdown source](../../blog/06-rhoai35-milvus-icu-8gb-gpu-tmmlu-rag.md)

---

## Non-PRC Model Weights & OCR + Commercial-Safe 5-Layer Stack

| Layer | Active Component | License / Origin |
| :--- | :--- | :--- |
| **Generator LLM** | Llama-3.2-3B-Instruct (Red Hat OCI ModelCar on vLLM v0.24.0) | Meta (US), Meta Llama 3.2 Community License — identical to Lab A2 |
| **Multilingual Embedder** | `ibm-granite/granite-embedding-278m-multilingual` (768-dim, AVX2 `float32` cast) | IBM (US), Apache 2.0 |
| **Cross-Encoder Reranker** | `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` | HuggingFace / UKPLab, Apache 2.0 |
| **Document Parser & OCR** | Docling 2.x TableFormer + Tesseract 5 (`chi_tra+eng`) | IBM / Red Hat (MIT) + Google (Apache 2.0) |
| **Vector + Lexical Store** | Milvus v2.5.27 standalone (HNSW Cosine + native Unicode ICU BM25 + RRF) | LF AI & Data, Apache 2.0 |

*(Strictly excludes PRC-published LLMs, embedders, rerankers, OCR engines, and non-commercial licenses: zero Qwen, zero DeepSeek, zero BAAI BGE, zero RapidOCR / PaddleOCR, and zero CC-BY-NC rerankers. Model-BOM lineage note per `arXiv:2509.11720`: IBM Research trained `docling-layout-heron`'s detection heads and final MIT layout checkpoint on 150K IBM/DocLayNet documents, while its `RT-DETRv2` architecture and pre-trained ResNet-vd SSLD ImageNet vision-backbone initialization trace to Baidu/PekingU — strict procurement policies banning even inherited ImageNet backbone initialization require either an offline Model-BOM waiver or swapping to a pure non-RT-DETR parser such as `PyMuPDF`/`pdfplumber` + Tesseract 5.)*

---

## Live Verified Highlights (292 Untouched Real Taiwan PDF Pages + 1 Synthetic 0-Byte CPA Scan + 617 Official MOJ Statutes)

- **Plane 1 Event-Driven Ingestion (`s3://s3-a3-rag-docs` -> `kfp-s3-webhook` -> KFP v2 -> Milvus 2.5):**
  - `tsmc-2330-2025-annual.pdf` (92 pages): **289.81 s (0.317 p/s)** · **641 active chunks** (`compact_md()` cut 1,412 -> 641, **54.6% fewer chunks**; `.float()` AVX2 sped CPU embedding **1.42×**).
  - `cathay-2882-2025-annual.pdf` (82 pages): **482.4 s (0.170 p/s)** · **379 active chunks**.
  - `cathay-2882-cpa-scanned-ocr.pdf` (1-page synthetic 200-DPI 0-byte scan rasterized from p. 48): PyPDF = 0 chars -> **Tesseract 5 `chi_tra+eng` = 3,379 chars (8 chunks in 10.85 s; 3.55% whitespace-normalized CER / 4.76% raw CER vs. digital p. 48)**.
  - `nhia-sec9-1151123.pdf` (109 pages): **179.73 s** · **316 active + 2 superseded chunks** after the Dec 9.67 Ponatinib amendment `bbox.l < 48%` spatial cut dropped legacy `原給付規定` and flipped prior 9.67 chunks to `superseded` *(immediate soft-supersede mechanic verified; production adds `effective_date <= query_date` staging so Dec notices do not retire active rules ahead of Jan 1, 2027)*.
  - Official Taiwan MOJ Statutes (`law.moj.gov.tw`, 8 statutes): **617 articles** indexed in 134.7 s.
- **Plane 2 Retrieval Breakdown, Showdown, & 8 GB VRAM Physics (MLflow 3.14 Tracked):**
  - **4-Stage Milvus 2.5 Retrieval Breakdown:** `std_bm25` **40.0% (0.400 MRR)** -> `dense_only` **70.0% (0.567)** -> `icu_hybrid` **80.0% (0.750)** -> **`hero_rerank` (Scalar Filter + mMARCO + Same-Page Companion) = 90.0% Recall@3 | 0.850 MRR (2.25× Recall@3)**.
  - **12-Q Multi-Industry Compliance Showdown (In-Sample Dev Bank):** **No-RAG 16.7% (2/12)** vs. **Naive RAG 0.0% (12/12 HTTP 400 context-window crashes, not equal-budget quality)** vs. **Hero Sovereign RAG 83.3% (10/12, +66.6 pts)** — NHIA 4/4 (100%), ABST 2/2 (100%, 0 GPU tokens on ABST-01), FSC 4/6.
  - **vLLM `--enable-prefix-caching` TTFT:** 383.5 ms Cold -> **79.9 ms Warm (4.80× faster, 79.2% lower TTFT)** on 7,475 / 8,188 MiB VRAM (RTX A1000 8 GB / 50 W).
  - **CPU Reranker Waterfall Tuning:** 2,606.2 ms (top-15 × 1,000 chars) -> **1,049.8 ms (top-8 × 550 chars, 59.7% cut, 2.48× faster)**; Milvus ICU = **4.3 ms**.
  - **Zero-Evasion 3B Arithmetic Boundary:** Exact Python = 2,220,075,693 (58.66%) vs. Raw 3B = 2,220,075,693 (58.73%, +7 bps -> Lab A5 Agentic Tool Calling).

---

## Manifest & Harness Inventory (Apply in Numeric Order)

| File | Purpose |
| :--- | :--- |
| `00-rhoai-operator.yaml` | Installs `rhods-operator` (`eus-3.5`, 3.5.6) tuned to 25m CPU for 8 vCPU SNO |
| `01-rhoai-dsc.yaml` | Lean 4-component `DataScienceCluster` v2 (`dashboard`, `kserve`, `aipipelines`, `mlflowoperator` = `Managed`; 13 others `Removed`) |
| `02-mlflow-and-gpu-profile.yaml` | Embedded MLflow 3.14.0 (25m CPU, LVMS PVC) + `HardwareProfile/nvidia-rtx-a1000-8gb` |
| `03-minio-s3-and-buckets.yaml` | MinIO S3 (`quay.io/rhpds/minio`) + explicit bucket split (`s3://s3-a3-rag-docs` Document Repo with `*.pdf` webhook vs. `s3://pipelines` KFP Artifact Store) |
| `04-sr-a3-project-and-milvus25.yaml` | Project `sr-a3-rag-zhtw` + standalone Milvus v2.5.27 (`restricted-v2` SCC safe, embedded etcd, local LVMS PVC) |
| `05-dspa-kfp-v2.yaml` | `DataSciencePipelinesApplication` v1 (`cronScheduleTimezone: UTC`, 25m CPU × 7 components, `mlflow.integrationMode: AUTODETECT`) |
| `06-llama32-vllm-prefix-cache.yaml` | Llama-3.2-3B-Instruct OCI ModelCar on vLLM v0.24.0 (`--max-model-len=2048 --gpu-memory-utilization=0.88 --enforce-eager --enable-prefix-caching`) |
| `07-kfp-s3-webhook.yaml` | 25m-CPU Python stdlib MinIO webhook -> DSPA `:8443` (`service-ca.crt` TLS, newest-version sort, declarative MLflow `edit` `RoleBinding`) |
| `08a-enable-internal-registry.yaml` | Creates the 20 Gi LVMS PVC (`image-registry-storage`) required before enabling the internal registry on `platform: none` SNO |
| `08-rag-worker-build.yaml` | OpenShift `BuildConfig` (`fedora:40` Python 3.12 + Tesseract 5 `chi_tra+eng` + CPU PyTorch + pre-cached Docling 2.x, Granite 278M, mMARCO, `pymilvus` 2.5, `mlflow`) |
| `09-rag-runner.yaml` | 25m-CPU in-cluster evaluation/upload runner pod wired to `VLLM_URL` (port 80) and `MLFLOW_TRACKING_URI` (`/mlflow`) |
| `10-compile-kfp-pipeline.py` | 4-step pure-ASCII `\uXXXX` KFP v2 pipeline `sovereign-zhtw-rag-ingest` (`compact_md`, `float32` cast, `bbox.l < 48%` NHIA column cut, Milvus soft-supersede) |
| `11-s3-upload-and-check.py` | Helper CLI for S3 corpus upload (triggers webhook), KFP v2 run status, and Milvus active/superseded inspection |
| `12-ingest-tw-admin-law.py` | Official Taiwan MOJ (`law.moj.gov.tw`) statute fetcher indexing 8 Taiwan administrative law statutes (617 articles, ASCII `clause_id` < 20 bytes) |
| `13-run-plane1-and-plane2-proofs.py` | Complete Plane 2 benchmark harness (Adaptive TMMLU+, 4-stage Milvus ICU retrieval breakdown, Same-Page Companion Expansion, 12-Q 3-way showdown, Prefix-Cache TTFT, zero-evasion arithmetic, and MLflow 3.14 logging) |
| `14-demo-c7-delta-and-c1-diff.py` | Live Clause 9.67 delta test (Ponatinib) + PyPDF vs. Docling/Tesseract diff demo |

---

## Cluster Prerequisite: Enabling the Internal Image Registry on Bare-Metal SNO

On bare-metal `platform: none` OpenShift clusters, `configs.imageregistry.operator.openshift.io/cluster` defaults to `managementState: Removed`, causing `08-rag-worker-build.yaml` to fail with `InvalidOutput`. After applying `08a-enable-internal-registry.yaml`, patch the cluster registry operator to `Managed` with a `Recreate` rollout strategy before starting the `rag-worker` build:

```bash
oc apply -f 08a-enable-internal-registry.yaml
oc patch configs.imageregistry.operator.openshift.io/cluster --type=merge \
  -p '{"spec":{"managementState":"Managed","rolloutStrategy":"Recreate","storage":{"pvc":{"claim":"image-registry-storage"}}}}'
oc rollout status deploy/image-registry -n openshift-image-registry
```

---

## Reproducing the Public Taiwan Corpus (Do NOT Commit Raw PDFs to Git)

All source documents are official public Taiwan filings — download them locally into `corpus-full/` (matching the S3 prefix layout `fsc/` and `nhia/`) before running `11-s3-upload-and-check.py`:

1. **TSMC (2330) 2025 Annual Report (zh-TW, 92 pages):** Taiwan MOPS (`mops.twse.com.tw`) or TSMC Investor Relations -> save as `fsc/tsmc-2330-2025-annual.pdf`.
2. **Cathay FHC (2882) 2025 Annual Report (zh-TW, 82 pages):** Taiwan MOPS (`mops.twse.com.tw`) or Cathay FHC IR -> save as `fsc/cathay-2882-2025-annual.pdf` (rasterize p. 48 at 200 DPI to generate the 0-byte scan test `fsc/cathay-2882-cpa-scanned-ocr.pdf`).
3. **Taiwan NHIA Chapter 9 (第9節 抗癌瘤藥物, 109 pages, eff. 115/11/23) + Dec 2026 Amendments (9.67 Ponatinib 健保審字第1150058724號, Iclusig price table, 9.69 健保審字第1150673256號):** Official Taiwan NHIA Portal (`nhi.gov.tw` -> 藥品給付規定 & 最新消息/公告) -> save under `nhia/`.
4. **Taiwan Administrative Law Statutes (8 statutes, 617 articles):** Fetched live at runtime from Taiwan Ministry of Justice (`https://law.moj.gov.tw`) by `12-ingest-tw-admin-law.py`.
