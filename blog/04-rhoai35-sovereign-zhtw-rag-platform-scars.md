---
title: "Sovereign RAG on OpenShift AI 3.5: Six Silent Bugs That Corrupt Your Index"
published: true
description: "Hardening an event-driven RAG ingestion plane on RHOAI 3.5.7: 6 silent data-integrity bugs, live pod-kill PVC MinIO retries, UBI 9.7 Docling, Dual-SA RBAC + NetworkPolicy, Granite 6.63x CPU speedup, and AWS Taipei Bedrock reality check."
tags: openshift, ai, rag, kubernetes
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/04-cover.png?v=9
---

The first upload crashed with a database error — and that was the easy kind of failure. The dangerous ones returned success: scanned pages skipped, a repealed rule brought back to life, a filing dropped behind an HTTP 200, and mid-write crashes that erased active rules.

On our 8 vCPU / 8 GB GPU Red Hat OpenShift AI (RHOAI) 3.5.7 node, we hardened an event-driven ingestion plane onto Red Hat UBI 9.7. The build eliminates public storage and model Routes, isolates the webhook with a NetworkPolicy, adds a durable PVC retry queue, and includes a transparent Dual-ServiceAccount RBAC audit. Our committed adversarial harness (`15-test-ingestion-lifecycle.py`) plus live cluster retries verified **six failures that look like success** alongside **four failures you notice**.

*(Part 04 of our ["Showroom to Bare Metal"](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) series and Part 1 of our 3-part Sovereign RAG deep dive — written to stand completely on its own.)*

---

## 1. Splitting RAG Into Ingestion and Query Planes

Batch document ingestion and live user Q&A have opposite resource profiles. Corporate filing waves drive heavy CPU parsing, OCR, and embedding, while live analysts expect steady latency from the serving GPU. We therefore split the platform into **two decoupled planes bridged by Milvus 2.5**: **Plane 1** runs offline S3-triggered triage, OCR, parsing, and versioned upserts on CPU worker pods (this post and Part 05). Meanwhile, **Plane 2** serves live queries against Milvus 2.5 and vLLM without touching raw PDFs (Part 06).

> **Testbed & Context at a Glance**
>
> - Hardware & Platform: Minisforum MS-01 running Single Node OpenShift (SNO) 4.20 on ESXi 8 with 8 vCPU, 52 GB RAM, and 1× 8 GB NVIDIA RTX A1000 passthrough, running RHOAI 3.5.7 (`eus-3.5`), Kubeflow Pipelines v2 (KFP v2), embedded MLflow 3.14.0, standalone Milvus 2.5.27, ClusterIP-only MinIO S3, and Logical Volume Manager Storage (LVMS). This node sits below Red Hat's 32 vCPU / 128 GiB SNO minimum and serves strictly as an engineering proving ground.
> - Ingestion Payloads: One KFP v2 DAG routes `fsc/` Taiwan financial filings by 4-digit issuer ticker and `nhia/` National Health Insurance Administration (NHIA) notices. This post covers control-plane infrastructure; healthcare parsing lives in Part 05 and financial retrieval in Part 06.

Every failure we hit fell into two buckets: **four failures you notice** (crashing or stalling visibly), and **six failures that look like success** (exiting zero while corrupting the vector index):

| Failure Class | What Broke First | Verified Fix & Measured Result |
| :--- | :--- | :--- |
| **Six failures that look like success** | Skipped scans, wrong tickers, old-rule revival, dropped table headers/clauses, HTTP 200 on missing pipeline, delete-before-insert crash windows | All 6 closed in `07-kfp-s3-webhook.yaml` & `10-compile-kfp-pipeline.py`; verified by committed harness + live pod-kill PVC retry, repeat-delivery, & revival proofs |
| **Four failures you notice** | MariaDB latin1 Error 1366, Granite bfloat16 CPU stall (46.11 s), DSPA `Asia/Taipei` crash, bare-metal registry `InvalidOutput` | 7-bit ASCII escapes, FP32 + 384-tok (6.63× -> 6.96 s), UTC schedule, and LVMS-backed internal registry |
| **Supply chain & isolation** | EOL `fedora:40`, AGPL `pymupdf`, open MinIO/vLLM Routes, ephemeral `/tmp` queue, unguarded webhook, unaudited runner SA | 2-stage CentOS Stream 9 -> UBI 9.7 (`rag-worker:ubi9`); zero AGPL; zero public Routes; 1 Gi PVC queue; webhook NetworkPolicy; Dual-SA RBAC audit |
| **Concurrent burst sizing** | Linear extrapolation from one solo run ignores CPU contention and embedding overhead | 4 filings submitted together (284p, 2 active worker pods, 6.4 cores peak) stretched parse 2.02× (18.2 min full wall clock) |

Figure 1 maps the event-driven ingestion plane across both phases.

![Plane 1 Event-Driven Sovereign Ingestion Architecture on OpenShift AI 3.5.7 showing MinIO S3 split with PVC retry queue, 25m Python webhook with NetworkPolicy, KFP v2 DSPA with MariaDB latin1 ASCII escapes, and 4-step UBI 9.7 worker DAG with insert-before-delete persistence to Milvus 2.5 and MLflow 3.14](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/00a-plane1-ingestion-architecture.png?v=11)

_Figure 1: Event-driven ingestion architecture on RHOAI 3.5.7 — splitting landing and artifact S3 buckets, isolating `mariadb-dspa` (latin1) from native UTF-8 Milvus 2.5, and keeping ingestion on CPU._

---

## 2. Six Silent Bugs That Corrupt Your Index

Happy-path uploads on clean PDFs hide the most dangerous RAG bugs because every Kubernetes pod still exits zero. Auditing `07-kfp-s3-webhook.yaml` and `10-compile-kfp-pipeline.py` under adversarial inputs exposed six silent data-integrity defects:

| Silent Bug | How It Corrupted the Index Quietly | Hardened Fix & Verification |
| :--- | :--- | :--- |
| **1. Mixed-PDF OCR skip** | Whole-document `scan_ratio >= 0.5` skipped OCR when 45 of 92 pages were scans and tagged them as prose | True per-page OCR via `pypdf` inspection; tags `ocr_text` accurately and raises `RuntimeError` if any scanned page yields 0 chars |
| **2. Hardcoded issuer map** | Hardcoded `"2330"` / `"2882"` branches mislabeled other filings such as `fsc/2317_114_annual.pdf` (Foxconn, ROC 114 = 2025) as Cathay 2882 | Dynamic 4-digit ticker and Republic of China (ROC) year parser from S3 path — tested on 2317, 2454, and 2882; rejects missing tickers |
| **3. Repealed-rule revival** | Re-uploading an older 115/11/23 baseline while 116/01/01 was active blindly stamped it active again | Compares `effective_date_int` INT64 in Milvus; older 115/11/23 re-uploads land directly as superseded on-cluster |
| **4. Multi-clause & table splits** | Single-match regex dropped secondary clauses like 9.67; split tables dropped headers; an old length cutoff dropped short KPI rows | Splits per clause such as 9.1.1 and 9.67, repeats Markdown table headers on every chunk, and preserves short KPI rows down to 8 chars |
| **5. Webhook drops behind HTTP 200** | Exceptions or missing KFP pipelines returned `recorded_no_pipeline` with HTTP 200, so MinIO never retried | Missing pipeline, 0 versions, DSPA errors, and bad JSON all return HTTP 500; MinIO persists events on a 1 Gi PVC queue and auto-redelivers on recovery |
| **6. Delete-before-insert crash windows** | Re-ingest deleted old `doc_hash` before inserting; retire deleted active rows before archiving, risking silent rule or history loss on mid-write kills | Insert-before-delete in both windows, plus idempotent repeat-amendment handling, same-date corrections, and restated annual report retirement |

### Updating Milvus Without Deleting Live Rules First

Moving embedding ahead of deletion was only half the fix. Adversarial crash injection and retry drills uncovered three write-path traps inside `embed_milvus_delta_upsert`:

1. **Same-hash re-ingest window:** Deleting prior chunks for `doc_hash` before inserting the fresh batch leaves zero active rows if the pod is killed mid-write. In `10-compile-kfp-pipeline.py`, we capture `old_same_ids`, insert and flush the new rows first (Milvus auto-ID assigns disjoint primary keys), and only *then* delete `old_same_ids`.
2. **Soft-supersede archive window:** Deleting active older chunks before inserting their superseded copies permanently loses audit history if killed between calls. We check for already-archived copies to prevent duplicate history on retry, insert and flush the superseded rows first, and only *then* delete the old active IDs. Previously, a strict `<` check missed same-day errata and left both versions active; matching `<= effective_date_int` with a new `doc_hash` retires the morning notice, and the same insert-before-delete path retires restated FSC annual reports sharing a `source_file`.
3. **Repeat amendment delivery:** MinIO retries can deliver the same amendment twice. Previously, the second run saw zero remaining active rows and raised `"retired 0 prior active rows"`. Checking whether prior archived rows already exist lets repeat deliveries succeed idempotently while still failing closed on a nonexistent clause such as 9.999.

```python
# Excerpt from manifests/lab-a3/10-compile-kfp-pipeline.py (insert-before-delete + idempotent retry)
if not to_retire:
    if stats.get("is_amendment") and not older_sup:
        raise RuntimeError(f"Amendment targeted clause '{cid}' and found 0 prior active or superseded rows.")
    continue
if updated:
    client.insert(collection_name=collection_name, data=updated)
    client.flush(collection_name=collection_name)
client.delete(collection_name=collection_name, ids=retire_ids)
client.flush(collection_name=collection_name)
```

Two honest boundaries remain. Standalone Milvus 2.5 lacks multi-statement ACID transactions, so a kill between insert and delete can briefly show duplicates until retry cleans them up, and **clauses completely omitted from a newer full chapter** need a deletion flag or tombstone notice. Because Milvus 2.5 schemas are immutable, existing collections must also be recreated to add `ingested_at_ts`, which stores S3 `LastModified` upload time so an earlier-uploaded v1 redelivered after v2 is blocked.

Our committed test harness (`manifests/lab-a3/15-test-ingestion-lifecycle.py`) verifies these paths against the literal webhook and pipeline code — covering missing-pipeline HTTP 500, crash injection, repeat delivery, upload-order guards, and Part 05's PDF table-binding checks. On our OpenShift node, we also proved durable MinIO retries across an actual pod kill using a dedicated `1 Gi` LVMS PVC (`minio-queue` at `/var/lib/minio-queue`, outside `/data`). While the webhook pointed at an unimported pipeline and returned HTTP 500, the queued `.event` file persisted on the PVC across live deletion and replacement of the `minio` pod. Restoring the pipeline drained the queue to zero within 5 seconds and auto-triggered a live KFP run — pod names, event UUID, and run ID live in `lab_a3_results.json`.

> **Key Takeaway:** Green KFP runs only prove pods exited zero. Testing missing pipelines, durable retry queues, and mid-write kills catches the silent integrity bugs that corrupt vector indexes in production.

---

## 3. Four Failures You Notice Immediately

Unlike those six silent bugs, four platform failures either crashed on first contact or stalled visibly with clear warnings — making them fast to spot and deterministic to fix.

### Noticeable Failure #1: MariaDB latin1 Rejects Chinese Pipeline Code (Error 1366)

- Symptom: The first upload failed inside `ds-pipeline-api-server`:

```text
Error 1366 (22007): Incorrect string value: '\xE9\xA0\x98\xE5\x9F\x9F...'
for column `mlpipeline`.`run_details`.`PipelineRuntimeManifest` at row 1
```

- Cause: Those six hex bytes decode to **領域** (*domain*) embedded inside our `@dsl.component` Python body. `mariadb-dspa` never stores PDFs or vectors — only KFP v2 control-plane metadata, whose default charset in RHOAI's embedded MariaDB is latin1 (ISO-8859-1). Because `s3_key` also passes into KFP run parameters, **this lab build expects ASCII S3 filenames** unless backed by an external utf8mb4 database.
- Fix: Rather than running manual `ALTER TABLE` statements against an Operator-managed DB, every string literal inside `@dsl.component` in `10-compile-kfp-pipeline.py` uses pure 7-bit ASCII escapes (`\u9818\u57df`), verified by test `ASCII-01`. Python decodes them to native UTF-8 at runtime so Milvus 2.5 indexes authentic Chinese cleanly (Figure 2). Production clusters accepting non-ASCII filenames configure an external utf8mb4 database via `dspa.spec.database.externalDB`.

![Live SQL and Python verification showing mariadb-dspa PipelineRuntimeManifest columns using latin1 alongside Milvus 2.5.27 ICU tokenizer storing native UTF-8 Traditional Chinese chunks](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/11-mariadb-latin1-vs-milvus-utf8-cli.png?v=3)

_Figure 2: Direct schema check — `mariadb-dspa` enforces latin1 on `PipelineRuntimeManifest`, while Milvus 2.5.27 runs its native `icu` tokenizer over UTF-8 Traditional Chinese chunks._

### Noticeable Failure #2: Why Granite 278M Ran 6.6× Slower on CPU (bfloat16)

- Symptom: Early 92-page embedding jobs stalled past 20 minutes on CPU while `sentence-transformers` warned that the model loaded in bfloat16.
- Cause: Hugging Face's `ibm-granite/granite-embedding-278m-multilingual` defaults to bfloat16. Because our MS-01's Intel i9-13900HK lacks AVX-512 BF16 instructions, PyTorch most likely fell back to scalar bfloat16 emulation — we measured wall-clock time rather than hardware performance counters. Docling also pads Markdown tables with wide alignment spaces; our 4-line `compact_md()` helper collapses `"|  val      |"` to `"| val |"` so padding never wastes the 384-token window.
- Isolated Proof: A 3-arm CPU micro-benchmark on 16 real zh-TW chunks at batch size 16 (`lab_a3_results.json`, Figure 3) separated precision from sequence length:
  - HF default (bfloat16, 512 tokens): 46.11 s
  - Cast `.float()` (float32, 512 tokens): **9.76 s** (4.73× faster on native AVX2 float32)
  - FP32 + 384-token cap: **6.96 s** (1.40× further gain, **6.63× combined**) while keeping 100% of the 8 GB GPU free for serving.

![Isolated 3-arm CPU micro-benchmark for IBM Granite 278M on Intel i9-13900HK showing bfloat16 at 512 tokens taking 46.11 s, float32 at 512 tokens dropping to 9.76 s (4.73x faster), and float32 at 384 tokens reaching 6.96 s (6.63x total)](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/06b-granite-cpu-tuning-chart.png?v=5)

_Figure 3: Isolated 16-chunk CPU micro-benchmark on Intel i9-13900HK — casting bfloat16 to float32 delivers 4.73× speedup, and capping `max_seq_length` at 384 adds 1.40× (6.63× total)._

### Noticeable Failure #3: DSPA Scheduled Workflow Crashes on Non-UTC Timezone

Setting `cronScheduleTimezone: Asia/Taipei` put `ds-pipeline-scheduledworkflow-dspa` into `CrashLoopBackOff` immediately because the minimal Go image omits `/usr/share/zoneinfo` (`tzdata`). Pinning `cronScheduleTimezone: UTC` in `05-dspa-kfp-v2.yaml` fixed startup cleanly.

### Noticeable Failure #4: Bare-Metal Internal Registry Defaults to Removed

`BuildConfig/rag-worker` failed with `InvalidOutput` even though `co/image-registry` reported Available, because `platform: none` bare-metal installs default the registry to `managementState: Removed`. Creating a 20 Gi LVMS PVC (`08a-enable-internal-registry.yaml`) and running a one-time imperative `oc patch` (managed via GitOps in prod) enabled `Managed` mode with `Recreate` rollout:

```bash
oc apply -f 08a-enable-internal-registry.yaml
oc patch configs.imageregistry.operator.openshift.io/cluster --type=merge \
  -p '{"spec":{"managementState":"Managed","rolloutStrategy":"Recreate","storage":{"pvc":{"claim":"image-registry-storage"}}}}'
```

---

## 4. Hardening the Worker Image, Permissions, and Webhook

Our early prototype cut corners that fail enterprise security reviews: EOL `fedora:40` (End-of-Life May 2025), AGPL-3.0 `pymupdf`, public MinIO/vLLM Routes, `ClusterRole/edit`, and an unguarded webhook.

### Building a Clean Red Hat UBI 9.7 Worker Without AGPL

Unsubscribed UBI 9 (`ubi9/python-312:9.7`) omits EPEL 9 packages like `tesseract-langpack-chi_tra`. Rather than staying on Fedora, `08-rag-worker-build.yaml` runs a **two-stage OpenShift BuildConfig**. Stage 1 (`quay.io/centos/centos:stream9`) enables CRB and EPEL 9 to install RHEL-9-ABI Tesseract 5, then copies only non-core shared libraries reported by `ldd` so UBI 9's patched glibc stays untouched. Stage 2 copies `/usr/bin/tesseract`, tessdata, and `/opt/tess/lib64` into UBI 9.7, asserts `chi_tra` at build time, installs MIT / BSD / Apache 2.0 PDF packages (Docling 2.x, pypdf, pypdfium2 — zero PyMuPDF), and pre-caches weights for offline runs (`HF_HUB_OFFLINE=1`):

```dockerfile
FROM quay.io/centos/centos:stream9 AS tess
RUN dnf install -y epel-release 'dnf-command(config-manager)' \
    && dnf config-manager --set-enabled crb \
    && dnf install -y --setopt=install_weak_deps=False \
         tesseract tesseract-langpack-chi_tra tesseract-langpack-eng python3

FROM registry.access.redhat.com/ubi9/python-312:9.7
# ... COPY /usr/bin/tesseract, /usr/share/tesseract, /opt/tess/lib64 from tess
RUN tesseract --list-langs | grep -q chi_tra && tesseract --list-langs | grep -q eng
```

Two supply-chain disclosures belong right beside that build:
- Transitive OCR dependency: `docling>=2.20.0` pulls `rapidocr` — a PaddleOCR-derived ONNX wrapper — inside the image, while our code locks `TesseractCliOcrOptions(lang=["chi_tra", "eng"])` so RapidOCR never executes at runtime.
- Layout detector lineage: Per arXiv:2509.11720, IBM Research trained `docling-layout-heron`'s final MIT checkpoint on DocLayNet, while its RT-DETRv2 architecture and ImageNet vision-backbone initialization trace to Baidu/PekingU. Strict procurement teams banning inherited vision-backbone initialization should log an air-gapped Model-BOM waiver or swap to `pdfplumber`/`pypdfium2` + Tesseract.

### Isolating S3 Buckets, Webhook Traffic, and Pipeline Permissions

In `03-minio-s3-and-buckets.yaml`, we split landing (`s3-a3-rag-docs`, `.pdf` webhook enabled) from pipeline artifacts (`pipelines`, no webhook) to prevent trigger loops, and deleted all three public Routes (`minio-console`, `minio-api`, `llama-32-3b-vllm`). We also mounted a dedicated `1 Gi` LVMS PVC (`minio-queue` at `/var/lib/minio-queue`, outside `/data`) so queued retry events survive MinIO pod restarts (verified live above by deleting the `minio` pod mid-outage) without appearing as an S3 bucket. Upstream MinIO Community Edition is archived; we use it strictly as an internal lab store, while production runs Red Hat OpenShift Data Foundation (ODF / Ceph RGW) or enterprise S3.

In `07-kfp-s3-webhook.yaml`, a 25m-CPU UBI 9.7 Python `ThreadingHTTPServer` verifies DSPA TLS via `service-ca.crt` and enforces ingress isolation through `NetworkPolicy/kfp-s3-webhook-allow-minio`, allowing TCP 8080 strictly from namespace `minio` and our in-cluster benchmark pod `app: rag-runner`. On-cluster testing from `mariadb-dspa` confirmed unauthorized pods are BLOCKED. Because the webhook accepts unauthenticated HTTP inside that network boundary in this lab, production should add an HMAC signature or shared-secret header alongside the NetworkPolicy.

Auditing **both** ServiceAccounts on the cluster exposed an important OpenShift AI RBAC nuance:
- `kfp-s3-webhook` (custom SA used by the webhook and `rag-runner`): Bound only to `ds-pipeline-user-access-dspa` to submit KFP runs and `rag-mlflow-writer` for MLflow experiments/datasets/models. Direct checks confirmed `get secrets = no`, `list secrets = no`, and `delete pods = no`.
- `pipeline-runner-dspa` (DSPA Operator-managed SA that executes KFP ingestion pods): Direct inspection of RHOAI's default `Role/pipeline-runner-dspa` confirmed it natively grants `secrets get/list`, pod/deployment/PVC/InferenceService deletion, and MLflow access in the project namespace. Tightening only the webhook SA does not restrict the pods parsing untrusted PDFs — production clusters must run ingestion in a dedicated namespace containing no unrelated application Secrets (or bind custom minimal step ServiceAccounts).

Figure 4 shows the on-cluster footprint, Dual-SA RBAC truth, NetworkPolicy enforcement, and S3 bucket split.

![Live terminal proof showing kfp-s3-webhook at 1m CPU, Dual-SA RBAC audit contrasting kfp-s3-webhook secrets=no against pipeline-runner-dspa secrets=yes, NetworkPolicy blocking unauthorized pods, zero public routes, and separated MinIO buckets](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/10-webhook-25m-and-s3-split-cli.png?v=6)

_Figure 4: ClusterIP audit — 25m webhook footprint, honest Dual-SA RBAC (`kfp-s3-webhook` vs. `pipeline-runner-dspa`), enforced NetworkPolicy, zero public Routes, and separated MinIO buckets._

---

## 5. Burst Sizing: Why Single-Document Benchmarks Mislead

Naive capacity plans multiply one solo filing's Docling speed linearly across 20 workers. That ignores CPU contention when heavy parser pods share cores and ignores full-DAG overhead (Granite CPU embedding, ephemeral pod startup, and Milvus flushing).

We submitted four real filings concurrently — 284 total pages across TSMC 92p, Cathay 82p, Cathay CPA OCR 1p, and NHIA Ch. 9 109p — through `kfp-s3-webhook` on our 8 vCPU node and compared them against one solo NHIA Ch. 9 baseline. Direct `oc adm top pods` sampling showed **up to two heavy `rag-worker` pods parsing or embedding simultaneously**. Natural DAG phase staggering under 50m CPU requests and 4-core / 6 GiB limits kept peak use at 6.4 cores — roughly 3.2 cores and 2.3 GiB RAM per active worker — without OOM (Figure 5).

![Live Red Hat OpenShift AI 3.5.7 Pipelines Runs view filtered to the four concurrent v3-hardened UBI 9 runs showing nhia-sec9 at 9m 15s, tsmc-2330 at 18m 12s, cathay-cpa-ocr at 3m 54s, and cathay-2882 at 15m 21s all Complete](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/02-kfp-v2-runs-multi-industry.png?v=3)

_Figure 5: RHOAI 3.5.7 Pipelines dashboard showing all four concurrent hardened UBI 9 runs completing with zero OOM._

Comparing that single solo run against our single 4-filing burst (`lab_a3_results.json`) illustrates both sizing traps clearly:

| Run Mode & Filing | Pages | Docling Parse | Full 4-Step DAG |
| :--- | ---: | ---: | ---: |
| NHIA Ch. 9 — solo baseline | 109 | 2.3 min (135.7 s) | 6.2 min (373 s) |
| NHIA Ch. 9 — 4 submitted together | 109 | 4.6 min (273.9 s, **2.02×**) | 9.3 min (557 s) |
| Cathay CPA OCR — 4 submitted together | 1 | 1.5 min (88.1 s) | 3.9 min (235 s) |
| Cathay FHC — 4 submitted together | 82 | 10.1 min (608.8 s) | 15.4 min (922 s) |
| **TSMC Annual — 4 submitted together** | **92** | **10.8 min (646.3 s)** | **18.2 min (1,093 s wall)** |

Even with only two heavy parser pods active at peak on 8 vCPUs, the identical 109-page PDF stretched from 2.3 to 4.6 minutes of parse time (**2.02× slower**), and full-DAG execution added 2.4 to 7.4 minutes per filing on top of Docling. Even 1-page Cathay CPA took 3.9 min because per-step pod startup, model loads, and full-page CJK OCR all ran under CPU contention. Dense table layouts like Cathay 82p at 10.1 min also cost more than twice as much per page as clean text like NHIA 109p at 4.6 min. Figure 6 visualizes both gaps.

![Concurrent ingestion chart comparing NHIA Ch. 9 solo (2.3m parse / 6.2m full DAG) vs 4 filings submitted together (4.6m parse / 9.3m full DAG), Cathay 82p (10.1m / 15.4m), and TSMC 92p (10.8m / 18.2m wall clock) with 2 active worker pods peaking at 6.4 cores](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/06a-burst-sizing-chart.png?v=6)

_Figure 6: Single solo vs. 4 filings submitted together on 8 vCPUs (2 active worker pods, 6.4 cores peak) — CPU contention doubled parse time, and full DAG steps added 3–7 minutes per filing._

> **Key Takeaway:** Concurrent full-DAG duration on dense table layouts sets the real sizing floor, not solo parser speed. Even two overlapping CPU parser pods doubled parse wall time on 8 cores.

---

## 6. AWS Taipei (ap-east-2) Bedrock vs. Self-Hosted OpenShift AI

Teams coming from AWS often ask why database charsets or UBI OCR builds never surface on Amazon Bedrock. While `bedrock-runtime.ap-east-2.amazonaws.com` runs in Taipei ([AWS Bedrock Endpoints](https://docs.aws.amazon.com/general/latest/gr/bedrock.html)), many flagship models use Global or Cross-Region profiles that can route outside Taiwan ([Inference Profiles](https://docs.aws.amazon.com/bedrock/latest/userguide/cross-region-inference-support.html)), and [Bedrock Knowledge Bases](https://docs.aws.amazon.com/bedrock/latest/userguide/knowledge-base-supported.html) parity lags older Regions. Taiwan's Financial Supervisory Commission (FSC) governs cloud outsourcing under Articles 18–19 — last amended April 13, 2026 via 金管銀外字第11502708171號 — requiring prior approval mainly for material overseas consumer financial systems alongside local backup, KMS control, and exit plans. When strict in-country residency, non-PRC model policies, or fixed-capacity TCO push teams on-premises, the trade-off looks like this:

| Engineering Layer | AWS Bedrock & OpenSearch Serverless | Self-Hosted RHOAI 3.5.7 Equivalent |
| :--- | :--- | :--- |
| Control plane & residency | Managed UTF-8 metadata; verify in-Region vs. Global routing per model in ap-east-2 | Platform team owns DB charsets, UBI 9 builds, and sizing; 100% of bytes stay on-premises |
| Tables & scanned PDFs | [Bedrock Knowledge Bases](https://docs.aws.amazon.com/bedrock/latest/userguide/knowledge-base-build.html) extracts plain text by default; dense tables or scans need FM Parser or Data Automation | Local Docling 2.x (MIT) + Tesseract 5 (Apache 2.0) in KFP v2 pods with zero per-page SaaS fees |
| Chinese search & deltas | [OpenSearch Serverless](https://docs.aws.amazon.com/opensearch-service/latest/developerguide/serverless.html) defaults to Lucene standard — splitting CJK char-by-char instead of words — and ships `icu_analyzer` / `smartcn` | Milvus 2.5's default standard has the opposite problem — keeping a whole space-free Chinese phrase as one token — and enables native ICU / Chinese BM25 plus clause-level staging |

In short, regional cloud endpoints simplify operations, while self-hosted OpenShift AI trades higher platform ownership for guaranteed in-country residency and zero per-page parsing fees.

---

## 7. Five Pre-Promotion Checks & Production Posture

Before promoting any self-hosted RAG ingestion plane past PoC, run five break-tests — **four pass in this single-namespace lab** via our committed harness and results ledger, while **the fifth exposes the RBAC boundary we change for production**:

1. **Upload a PDF where only 10% of pages are scanned images:** Verify per-page OCR triggers cleanly and fails closed on zero-char output.
2. **POST malformed JSON, stop DSPA, or point at an unimported pipeline:** Verify HTTP 500 — confirmed live on malformed POSTs — so object storage retries instead of dropping filings.
3. **Deliver the same amendment twice and inject mid-write kills:** Verify active rules and audit history survive all four kill points — during embed, post-insert, post-archive, and mid-multi-clause — and live repeat deliveries converge without duplicates.
4. **Re-upload last month's baseline PDF after a newer amendment is active:** Verify `effective_date_int` keeps the older rule superseded.
5. **Audit *both* the webhook SA and KFP runner SA, plus NetworkPolicy and `oc get routes`:** Verify unauthorized pods are blocked, zero public Routes exist, and KFP runner pods run in a Secret-isolated namespace (`lab_a3_results.json`).

Every cluster component maps cleanly to Red Hat's RHOAI 3.5 support posture:

| OpenShift AI / Cluster Component | RHOAI 3.5 Support Tier | Role in This Build |
| :--- | :--- | :--- |
| **AI Pipelines (KFP v2 / DSPA)** | GA | Orchestrates 4-step DAGs; lab runs below Red Hat's SNO hardware minimum |
| **MLflow 3.14** | Managed component (since 3.4) | Tracks ingestion metrics; SQLite PVC here, external PostgreSQL + S3 in prod |
| **Internal Registry & LVMS** | GA (OpenShift 4.20) | Hosts `rag-worker:ubi9` and local NVMe PVCs on bare-metal SNO |
| **Milvus 2.5.27 (Standalone)** | Community / Self-Managed | Native UTF-8 ICU/Chinese BM25 + HNSW vectors; distributed Milvus + ODF in prod |
| **MinIO Community Edition** | Archived Upstream (Lab-Only) | ClusterIP-only S3 eventing here; replace with Red Hat ODF or enterprise S3 in prod |

> **Production Guardrails Beyond This Benchmark**
>
> - **Isolated Namespace & Webhook Auth:** Run untrusted PDF parsing in a dedicated namespace holding no unrelated Secrets, and add HMAC or shared-secret auth to the webhook alongside `NetworkPolicy`.
> - **External utf8mb4 DSPA Database:** Move pipeline metadata to managed utf8mb4 MariaDB or MySQL via `dspa.spec.database.externalDB` when accepting non-ASCII S3 filenames.
> - **Production Storage & Eventing:** Replace archived MinIO CE with Red Hat ODF or enterprise S3; promote the 25m webhook to Kafka + KEDA above 100 uploads/sec.
> - **Entitled UBI 9 Builds & Dedicated Pools:** Mirror EPEL/RHEL packages through Satellite and Quay with Clair scans, and autoscale dedicated ingestion nodes away from live vLLM GPUs.

With all six silent data-integrity bugs closed and our ingestion control plane audited, [Part 05](https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402) shifts purely to Healthcare (NHIA) data engineering — tackling 100-cell TableFormer audits, reading-order table binding, single/multi-clause/full-chapter retirement, and a 2×2 CJK OCR matrix comparing 200 vs. 300 DPI across Direct Tesseract and Docling.

When hardening RAG ingestion on Kubernetes, which silent failure bit your team first — dropped webhook events, write-order corruption during retries, or broad pipeline-runner RBAC? Share your experience in the comments.

**Series Navigation:** **[<- Previous: Post #03 — Where AI Readiness Gates Fail on OpenShift AI 3.5](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel)** · *Part 04 (You are here)* · **[Next: Post #05 — Valid Markdown, Wrong Medicine: Auditing Healthcare PDFs for RAG ->](https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402)**

### Full Retina Edition & Declarative Manifests
- **Full Retina Edition (GitHub Pages):** [Sovereign RAG on OpenShift AI 3.5: Six Silent Bugs That Corrupt Your Index](https://michlin0825.github.io/showroom-to-bare-metal/track-a/04-sovereign-zhtw-rag-platform/)
- **Reproducible Code & Manifests:** All declarative manifests, multi-stage UBI 9 builds, KFP v2 pipelines, and our automated lifecycle harness live in **[`manifests/lab-a3/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a3)**.
