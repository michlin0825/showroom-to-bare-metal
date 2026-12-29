---
title: "Sovereign RAG Pipelines on OpenShift AI 3.5: Control-Plane Scars"
published: true
description: "Hardening an event-driven RAG ingestion control plane on RHOAI 3.5.6: multi-stage UBI 9.7 Docling worker, AWS Taipei Bedrock comparison, mariadb-dspa latin1 trace, 6.63x Granite CPU speedup, and live 4-filing concurrent burst measurements."
tags: openshift, ai, rag, kubernetes
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/04-cover.png?v=4
---

Moving enterprise RAG from managed cloud APIs onto self-hosted OpenShift exposes control-plane failures long before a user asks the first question. Database charsets, CPU instruction sets, container base images, and concurrent pod contention all fail quietly until tested under real documents.

On our 8 vCPU / 8 GB GPU Red Hat OpenShift AI (RHOAI) 3.5.6 node, we hardened an event-driven ingestion platform onto Red Hat UBI 9.7 with zero public storage or model Routes and least-privilege RBAC. Casting IBM Granite 278M embeddings to FP32 with a 384-token limit cut CPU time **6.63×** (46.11 s to 6.96 s). Twenty pre-deploy adversarial tests verified six fixed data-loss bugs, and four concurrent filings (284 pages) finished in **18.2 minutes** at 6.4 cores peak.

*(Part 04 of our ["Showroom to Bare Metal"](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) series and Part 1 of our 3-part Sovereign RAG deep dive — written to stand completely on its own.)*

---

## 1. Why Sovereign RAG Splits Into Two Planes

Batch document ingestion and live user Q&A have opposite resource profiles. Seasonal corporate filing waves and monthly regulatory bulletins drop hundreds of dense PDFs into object storage at once, triggering heavy CPU parsing, OCR, and vector embedding. Meanwhile, live analysts and clinicians still expect predictable, low-latency replies from the serving GPU.

Putting both workloads in one runtime lets ingestion bursts starve inference. To keep batch spikes away from serving SLAs, we split the platform into **two decoupled planes bridged by Milvus 2.5**:

- **Plane 1 (Offline Ingestion — this post & Part 05):** Triggers asynchronously on S3 PDF uploads to run triage, OCR, parsing, embedding, and versioned vector upserts strictly on CPU worker pods.
- **Plane 2 (Online Retrieval & Serving — Part 06):** Serves live queries against Milvus 2.5 and vLLM without touching raw PDFs or competing with batch parsing.

> **Testbed & Context at a Glance**
>
> - Hardware & Platform: One Minisforum MS-01 running Single Node OpenShift (SNO) 4.20 on ESXi 8 (8 vCPU, 52 GB RAM, 1× 8 GB NVIDIA RTX A1000 passthrough) with RHOAI 3.5.6 (`eus-3.5`), Kubeflow Pipelines v2 (KFP v2), embedded MLflow 3.14.0, standalone Milvus 2.5.27, ClusterIP-only MinIO S3, and Logical Volume Manager Storage (LVMS). This node sits below Red Hat's supported SNO minimum (32 vCPU / 128 GiB RAM) and serves strictly as an engineering proving ground.
> - Ingestion Payloads: One parameterized KFP v2 DAG routes two S3 prefixes — `fsc/` for Taiwan financial filings keyed by 4-digit issuer tickers and `nhia/` for National Health Insurance Administration (NHIA) regulatory notices. This post focuses purely on control-plane infrastructure (document parsing lives in Part 05; retrieval benchmarks live in Part 06).

Before walking through each fix, here is the live scorecard of what held and what broke when we pushed real Traditional Chinese (zh-TW) PDFs through the control plane:

| Control-Plane Area | What Broke First | Verified Fix & Measured Result |
| :--- | :--- | :--- |
| **Worker supply chain** | Initial build used EOL `fedora:40`, AGPL `pymupdf`, `ClusterRole/edit`, and public Routes | Rebuilt 2-stage CentOS Stream 9 -> UBI 9.7 (`rag-worker:ubi9`); zero AGPL; zero public Routes; Secrets denied |
| **KFP v2 control DB** | Embedded `mariadb-dspa` (latin1) rejected 3-byte UTF-8 Chinese (Error 1366) | Pure 7-bit ASCII `\uXXXX` escapes in pipeline code; Milvus 2.5 stores native UTF-8 zh-TW |
| **CPU embedding speed** | Hugging Face default bfloat16 stalled scalar CPU math (46.11 s / 16 chunks) | Cast to float32 (4.73× -> 9.76 s) + 384-token limit (6.63× total -> 6.96 s) |
| **Pipeline lifecycle** | 6 silent data-loss bugs (mixed OCR skip, hardcoded tickers, old-rule revival, HTTP 200 on error) | All 6 closed & verified by 16/16 unit tests + 4/4 webhook HTTP 500 tests |
| **Concurrent bursts** | Linear extrapolation hides CPU contention and embedding overhead | 4 concurrent filings (284p) ran 2.02× slower per parse (18.2 min wall clock, 6.4 cores, zero OOM) |

What stands out is that none of these five failures involved the LLM itself. Every one surfaced in Kubernetes storage, database charsets, container packaging, or CPU scheduling — the exact plumbing that Figure 1 isolates cleanly across two phases.

![Plane 1 Event-Driven Sovereign Ingestion Architecture on OpenShift AI 3.5.6 showing MinIO S3 split, 25m Python webhook, KFP v2 DSPA with MariaDB latin1 ASCII escapes, and 4-step UBI 9.7 worker DAG writing native UTF-8 to Milvus 2.5 and MLflow 3.14](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/00a-plane1-ingestion-architecture.png?v=7)

_Figure 1: Event-driven ingestion architecture on RHOAI 3.5.6 — splitting landing and artifact S3 buckets, isolating `mariadb-dspa` (latin1) from native UTF-8 Milvus 2.5, and keeping 100% of ingestion on CPU._

---

## 2. Cloud Reality Check: AWS Taipei (ap-east-2) Bedrock vs. Self-Hosted OpenShift AI

Teams coming from AWS often ask why database charsets, CPU instruction sets, or container OCR packages never surface when building RAG with Amazon Bedrock. Giving managed cloud full credit first clarifies what actually shifts onto platform teams when workloads move on-premises.

In late 2026, **Amazon Bedrock runtime is live locally in AWS Asia Pacific (Taipei, ap-east-2)** via `bedrock.ap-east-2.amazonaws.com` (see [AWS Regions and Endpoints for Bedrock](https://docs.aws.amazon.com/general/latest/gr/bedrock.html)), supporting regional model invocation, application inference profiles, and guardrails. Exact third-party model availability still varies by region. Taiwan's Financial Supervisory Commission (FSC) also adopted a risk-based model under its August 2023 Cloud Outsourcing Amendment (Articles 18–19). Prior FSC approval applies primarily to material consumer financial systems processed overseas, while cloud deployments still require local Taiwan backup, encryption and KMS control, audit access, and concentration-risk exit plans.

Separately from government regulations, many regulated enterprises also enforce internal supply-chain procurement policies — such as preferring non-PRC model weights and excluding copyleft AGPL libraries from commercial stacks. When those internal policies, air-gapped networks, or fixed-capacity TCO push teams toward self-hosted OpenShift AI, the engineering split looks like this:

| Engineering Layer | AWS Bedrock & OpenSearch Serverless | Self-Hosted RHOAI 3.5.6 Equivalent |
| :--- | :--- | :--- |
| **Control plane & runtime** | Managed UTF-8 metadata, managed embedding endpoints, and large context windows absorb infra friction automatically | Platform team owns DB charsets, UBI 9 worker builds, AVX2 CPU math, and Milvus memory/storage sizing directly |
| **Tables & scanned PDFs** | [Bedrock Knowledge Bases](https://docs.aws.amazon.com/bedrock/latest/userguide/knowledge-base-build.html) default parser extracts raw text only; dense tables or scans require paid FM Parser or Bedrock Data Automation | Local Docling 2.x (MIT) + Tesseract 5 (chi_tra + eng, Apache 2.0) runs inside KFP v2 pods with zero per-page SaaS fees |
| **Chinese search & deltas** | [OpenSearch Serverless](https://docs.aws.amazon.com/opensearch-service/latest/developerguide/serverless.html) defaults to Lucene `standard` (prepackaging `icu_analyzer` & `smartcn`); Bedrock KB syncs at the S3 file level | Milvus 2.5 also defaults to `standard` and unlocks native `icu` / `chinese` BM25 analyzers plus clause-level effective-date staging |

The practical lesson is organizational, not ideological. Cloud teams buy a pre-hardened platform plane, so self-hosted enterprises move fastest by mirroring that exact split internally. A dedicated Platform Engineering team hardens OpenShift AI, UBI images, S3 eventing, and RBAC once, freeing application squads to focus purely on parsing and retrieval.

> **Key Takeaway:** Managed cloud absorbs database charsets, image builds, and worker scaling behind one API. Self-hosted OpenShift AI works best when a platform team standardizes those same seams once for every application squad.

---

## 3. Supply-Chain Hardening: UBI 9.7 Worker, Least-Privilege RBAC, & Zero Public Routes

Our initial lab prototype cut four corners that would fail any enterprise security review. It built the RAG worker on EOL `fedora:40` (End-of-Life May 2025) because Fedora bundled `tesseract-langpack-chi_tra` in its default repo, and it pulled in AGPL-3.0 `pymupdf`. It also granted `ClusterRole/edit` to the webhook ServiceAccount and left public OpenShift Routes open on MinIO and vLLM.

Before running a single benchmark on our hardened build, we closed every one of those gaps declaratively.

### Multi-Stage CentOS Stream 9 -> Red Hat UBI 9.7 Image (Zero AGPL)

Unsubscribed Red Hat Universal Base Image 9 (`ubi9/python-312:9.7`) carries Red Hat's BaseOS and AppStream repos, which omit EPEL 9 packages like `tesseract-langpack-chi_tra`. Rather than dropping down to a 13-month Fedora base, `08-rag-worker-build.yaml` uses a **two-stage OpenShift `BuildConfig`**:

1. **Stage 1 (`quay.io/centos/centos:stream9`):** Enables CRB and EPEL 9 to install RHEL-9-ABI Tesseract 5 with Traditional Chinese and English language packs. It then collects only the non-core shared libraries reported by `ldd /usr/bin/tesseract`, skipping `libc` and `libstdc++` so UBI 9's patched glibc stays untouched.
2. **Stage 2 (`registry.access.redhat.com/ubi9/python-312:9.7`):** Copies `/usr/bin/tesseract`, `tessdata`, and `/opt/tess/lib64`, then asserts `tesseract --list-langs | grep -q chi_tra` at build time. It installs Apache 2.0 / MIT PDF packages (`docling>=2.20.0`, `pypdf`, and `pypdfium2` transitively — zero `pymupdf`) and pre-caches Granite 278M, mMARCO, and Docling TableFormer weights for offline execution (`HF_HUB_OFFLINE=1`).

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

Two transparent supply-chain disclosures belong right beside that Dockerfile:
- Transitive OCR package: Installing `docling>=2.20.0` pulls `rapidocr` transitively inside the container image, while our pipeline explicitly locks `TesseractCliOcrOptions(lang=["chi_tra", "eng"])` so RapidOCR never executes at runtime.
- Layout detector lineage: Per arXiv:2509.11720, IBM Research trained `docling-layout-heron`'s final layout checkpoint (MIT) on DocLayNet, while its RT-DETRv2 architecture and ImageNet vision-backbone initialization trace to Baidu/PekingU. Strict procurement teams banning even inherited vision-backbone initialization should record an air-gapped Model-BOM waiver or swap to pure `pdfplumber`/`pypdfium2` + Tesseract.

### Splitting S3 Buckets, Locking Routes, & Least-Privilege RBAC

Sharing one MinIO bucket for both raw PDFs and KFP intermediate artifacts creates an infinite webhook loop whenever a DAG step writes output. In `03-minio-s3-and-buckets.yaml`, we split landing (`s3-a3-rag-docs`, `.pdf` webhook enabled) from pipeline artifacts (`pipelines`, zero webhook), and deleted all three public Routes (`minio-console`, `minio-api`, and `llama-32-3b-vllm`) so storage and serving stay **ClusterIP-only**. Upstream MinIO Community Edition is now archived; we keep it strictly as a throwaway, internal-only lab store here, while production runs Red Hat OpenShift Data Foundation (ODF / Ceph RGW) or enterprise S3.

To stay lean on 8 vCPUs, `07-kfp-s3-webhook.yaml` replaces a 4+ vCPU Kafka + Knative stack with a 25m-CPU `ThreadingHTTPServer` Python bridge on `ubi9/python-312:9.7`. It verifies DataSciencePipelinesApplication (DSPA) TLS with OpenShift's `service-ca.crt` and returns **HTTP 500** on DSPA or JSON errors (fixing an earlier bug that swallowed exceptions and returned HTTP 200). We also replaced `ClusterRole/edit` with a least-privilege namespace Role (`rag-mlflow-writer`) scoped exclusively to `mlflow.kubeflow.org`:

```text
$ oc auth can-i get secrets --as=system:serviceaccount:sr-a3-rag-zhtw:kfp-s3-webhook -n sr-a3-rag-zhtw
no
$ oc create -f - -o jsonpath='{.status.allowed}' # SubjectAccessReview: mlflow.kubeflow.org/experiments create
true
$ curl -s -o /dev/null -w "GET=%{http_code}\n" http://kfp-s3-webhook.sr-a3-rag-zhtw.svc.cluster.local:8080
GET=200
$ curl -s -o /dev/null -w "BAD_POST=%{http_code}\n" -d x http://kfp-s3-webhook.sr-a3-rag-zhtw.svc.cluster.local:8080
BAD_POST=500
```

Figure 2 shows the live footprint of that bridge alongside the isolated MinIO buckets and `.pdf`-only notification rule.

![Live terminal proof showing kfp-s3-webhook running at 1m CPU and 17Mi RAM with a 25m CPU request, least-privilege RBAC, zero public routes, separated MinIO buckets, and the PDF-only webhook event rule](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/10-webhook-25m-and-s3-split-cli.png?v=4)

_Figure 2: Live ClusterIP footprint — `kfp-s3-webhook` idling at 1m CPU / 17 MiB RAM, Secrets denied with MLflow write allowed, separated MinIO buckets, and the `.pdf`-only webhook rule._

---

## 4. Control-Plane Scars & Six Lifecycle Bugs Fixed

Pushing real filings through the hardened platform surfaced four infrastructure battle scars plus six subtle pipeline lifecycle defects that passed happy-path tests but failed under adversarial testing.

### Live Battle Scar #1: MariaDB latin1 Rejects zh-TW Pipeline Code (Error 1366)

- Symptom: The first upload triggered a `ds-pipeline-api-server` database error:

```text
Error 1366 (22007): Incorrect string value: '\xE9\xA0\x98\xE5\x9F\x9F...'
for column `mlpipeline`.`run_details`.`PipelineRuntimeManifest` at row 1
```

- Cause: Those six hex bytes decode to **領域** (*domain*) inside our `@dsl.component` Python body. `mariadb-dspa` never stores PDFs or vectors — only KFP v2 control-plane metadata, including embedded Python source inside `PipelineRuntimeManifest`, whose default charset in RHOAI's embedded MariaDB is latin1 (ISO-8859-1).
- Fix / Production Alternative: We avoided running manual `ALTER TABLE` commands against an Operator-managed database. In `10-compile-kfp-pipeline.py`, every string literal inside `@dsl.component` uses pure 7-bit ASCII Unicode escapes (`\u9818\u57df`). Python decodes those escapes back to native UTF-8 at container startup, so Milvus 2.5 stores authentic Chinese cleanly. Production clusters accepting raw non-ASCII filenames as pipeline parameters should configure an external utf8mb4 database via `dspa.spec.database.externalDB` or bake UTF-8 helper modules directly into `rag-worker:ubi9`.

Figure 3 confirms latin1 on MariaDB's manifest columns right beside native UTF-8 Traditional Chinese landing in Milvus 2.5.

![Live SQL and Python verification showing mariadb-dspa PipelineRuntimeManifest columns using latin1 alongside Milvus 2.5.27 ICU tokenizer storing native UTF-8 Traditional Chinese chunks](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/11-mariadb-latin1-vs-milvus-utf8-cli.png?v=3)

_Figure 3: Direct schema verification — `mariadb-dspa` enforces latin1 on `PipelineRuntimeManifest`, while Milvus 2.5.27 runs its native `icu` tokenizer over UTF-8 Traditional Chinese chunks._

### Live Battle Scar #2: Granite 278M CPU bfloat16 Stall (6.63x Isolated Speedup)

- Symptom: Early 92-page embedding jobs stalled past 20 minutes on CPU while `sentence-transformers` logged a quiet warning that the model loaded in bfloat16.
- Cause: Hugging Face's `ibm-granite/granite-embedding-278m-multilingual` config defaults to bfloat16. Our MS-01's Intel i9-13900HK lacks AVX-512 BF16 instructions, forcing PyTorch into slow scalar emulation. Docling also pretty-prints wide alignment padding spaces across Markdown tables, which our 4-line `compact_md()` helper collapses before chunking so whitespace never inflates embedding batches.
- Fix / Isolated Proof: To separate precision from sequence length cleanly, we ran a 3-arm isolated CPU micro-benchmark on 16 real zh-TW chunks at batch size 16 (`lab_a3_results.json`):
  - HF default (bfloat16, 512 tokens): 46.11 s
  - Cast `.float()` (float32, 512 tokens): **9.76 s** — 4.73× faster from native AVX2 float32 alone.
  - FP32 + sequence trim (float32, 384 tokens): **6.96 s** — 1.40× additional speedup (**6.63× combined**) while leaving 100% of the 8 GB GPU free for serving.

Figure 4 isolates those two CPU levers side by side.

![Isolated 3-arm CPU micro-benchmark for IBM Granite 278M on Intel i9-13900HK showing bfloat16 at 512 tokens taking 46.11 s, float32 at 512 tokens dropping to 9.76 s (4.73x faster), and float32 at 384 tokens reaching 6.96 s (6.63x total)](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/06b-granite-cpu-tuning-chart.png?v=2)

_Figure 4: Isolated 16-chunk CPU micro-benchmark on Intel i9-13900HK — casting bfloat16 to float32 drives 4.73× of the speedup, and capping `max_seq_length` at 384 adds 1.40× (6.63× total)._

### Live Battle Scar #3: DSPA Scheduled Workflow Crashes on Non-UTC Timezone

- Symptom: Setting `cronScheduleTimezone: Asia/Taipei` crashed `ds-pipeline-scheduledworkflow-dspa` into `CrashLoopBackOff` immediately after DSPA rollout.
- Cause: RHOAI's minimal Go scheduled-workflow image omits `/usr/share/zoneinfo` (`tzdata`), so any IANA timezone outside UTC fails to load at startup.
- Fix: We pinned `cronScheduleTimezone: UTC` in `05-dspa-kfp-v2.yaml` and converted local filing cutoff schedules to UTC offsets at deployment time.

### Live Battle Scar #4: Bare-Metal Internal Registry Defaults to Removed

- Symptom: `BuildConfig/rag-worker` failed with `InvalidOutput` even though `co/image-registry` reported Available.
- Cause: Bare-metal `platform: none` OpenShift installs leave the internal image registry in `managementState: Removed` until backed by persistent storage.
- Fix: We created a 20 Gi LVMS PVC (`08a-enable-internal-registry.yaml`) and ran a one-time imperative `oc patch` (replaced by a GitOps `Config` CR in production) to enable `Managed` mode with `Recreate` rollout:

```bash
oc apply -f 08a-enable-internal-registry.yaml
oc patch configs.imageregistry.operator.openshift.io/cluster --type=merge \
  -p '{"spec":{"managementState":"Managed","rolloutStrategy":"Recreate","storage":{"pvc":{"claim":"image-registry-storage"}}}}'
```

### Six Silent Data-Loss & Lifecycle Bugs Caught Under Adversarial Testing

A happy-path upload of clean filings hid six serious pipeline flaws that surfaced only when we ran pre-deploy adversarial edge cases against `10-compile-kfp-pipeline.py` and `07-kfp-s3-webhook.yaml`:

| Defect Found | Silent Failure Mode | Hardened Control Implemented & Verified |
| :--- | :--- | :--- |
| **Mixed-PDF OCR skip** | Whole-document `scan_ratio >= 0.5` skipped OCR when 45 of 92 pages were scans and mislabeled scanned chunks as prose | True per-page OCR via `pypdf` extraction; tags `ocr_text` accurately and raises `RuntimeError` on any blank OCR page |
| **Hardcoded issuer map** | `if "2330"` / `elif "2882"` silently mislabeled any other company ticker | Dynamic 4-digit issuer ticker + Republic of China (ROC) calendar year parser from S3 path (verified on 2317, 2454, 2882; raises `ValueError` if absent) |
| **Repealed-rule revival** | Re-uploading an older baseline PDF reactivated already-superseded clauses | Added `effective_date_int` (INT64) in Milvus; re-uploading older 115/11/23 (2026-11-23) rules forces them directly to superseded (verified live) |
| **Crash window on retire** | Retiring old rows before embedding new rows left 0 active rows if embedding crashed | Crash-safe order: embed and insert new chunks first, then soft-supersede prior versions |
| **Multi-clause & table splits** | Multi-clause notices lost secondary clauses; split tables dropped headers; short KPI rows vanished | Splits per clause (9.1.1 + 9.67), repeats Markdown table headers on every split chunk, and keeps short KPI rows (>= 8 chars) |
| **Webhook HTTP 200 on error** | Exceptions inside `do_POST` returned HTTP 200, telling MinIO to drop the event | `ThreadingHTTPServer` returns HTTP 500 so MinIO retries cleanly; Milvus deduplicates retries by `doc_hash` |

Every one of those six fixes passed **16/16 pre-deploy unit tests** plus **4/4 webhook tests** before rollout. The revival guard also passed live on the cluster when re-uploading an older 109-page 115/11/23 (2026-11-23) baseline kept the newer 116/01/01 (2027-01-01) clause active (recorded in `lab_a3_results.json`).

> **Key Takeaway:** Happy-path ingestion runs only prove the container starts. Adversarial tests for mixed scans, mid-embed crashes, old-file re-uploads, and broken webhooks expose the data-loss bugs that silently corrupt production vector indexes.

---

## 5. Live Concurrent 4-Filing Burst Proof (Why Linear Sizing Fails)

Naive capacity plans estimate seasonal 1,800-company bursts by multiplying one solo filing's Docling speed linearly across 20 workers. That math hides two real physical penalties on Kubernetes: CPU contention when multiple parser pods share cores, and full-DAG overhead (Granite CPU embedding, ephemeral pod startup, and Milvus flushing).

Instead of extrapolating linearly, we fired **four real filings simultaneously** (284 total pages: TSMC 92p, Cathay 82p, Cathay CPA OCR 1p, and NHIA Ch. 9 109p) through `kfp-s3-webhook` on our 8 vCPU SNO node and compared them against a solo NHIA Ch. 9 run. Figure 5 shows all four concurrent `v3-hardened` UBI 9 runs completing cleanly in the OpenShift AI Pipelines dashboard.

![Live Red Hat OpenShift AI 3.5.6 Pipelines Runs view filtered to the four concurrent v3-hardened UBI 9 runs showing nhia-sec9 at 9m 15s, tsmc-2330 at 18m 12s, cathay-cpa-ocr at 3m 54s, and cathay-2882 at 15m 21s all Complete](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/02-kfp-v2-runs-multi-industry.png?v=3)

_Figure 5: Live RHOAI 3.5.6 Pipelines dashboard showing all four concurrent `v3-hardened` UBI 9 runs completing with zero OOM (peaking at 6.4 vCPUs and ~2.3 GiB RAM per worker)._

Comparing solo versus 4-way concurrent wall times (committed in `lab_a3_results.json`) exposes both sizing traps immediately:

| Run Mode & Filing | Pages | Docling Parse | Full 4-Step DAG |
| :--- | ---: | ---: | ---: |
| NHIA Ch. 9 — solo baseline | 109 | 2.3 min (135.7 s) | 6.2 min (373 s) |
| NHIA Ch. 9 — 4-way concurrent | 109 | 4.6 min (273.9 s, **2.02×**) | 9.3 min (557 s) |
| Cathay CPA OCR — 4-way concurrent | 1 | 1.5 min (88.1 s) | 3.9 min (235 s) |
| Cathay FHC — 4-way concurrent | 82 | 10.1 min (608.8 s) | 15.4 min (922 s) |
| **TSMC Annual — 4-way concurrent** | **92** | **10.8 min (646.3 s)** | **18.2 min (1,093 s wall)** |

Two capacity rules stand out immediately. First, running four filings together (109 + 1 + 82 + 92 = 284 pages) stretched the identical 109-page PDF from 2.3 to 4.6 minutes of parse time (**2.02× contention** on 8 vCPUs), proving that solo throughput overstates concurrent burst capacity by roughly half. Second, full-DAG wall time added 2.4 to 7.4 minutes on top of Docling for Granite CPU embedding and KFP pod startup. Dense table and image pages (Cathay 82p at 10.1 min) also cost more than twice as much per page as clean text (NHIA 109p at 4.6 min). Figure 6 visualizes both gaps side by side.

![Concurrent ingestion physics chart comparing NHIA Ch. 9 solo (2.3m parse / 6.2m full DAG) vs 4-way concurrent (4.6m parse / 9.3m full DAG), Cathay 82p (10.1m / 15.4m), and TSMC 92p (10.8m / 18.2m wall clock) on 8 vCPU](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a3/06a-burst-sizing-chart.png?v=1)

_Figure 6: Measured solo vs. 4-way concurrent wall time on 8 vCPUs — CPU contention doubled parse time (2.02×), and full 4-step DAG execution added 3–7 minutes per filing._

For enterprise seasonal waves (such as Taiwan's ~1,800-company spring filing window), reliable worker sizing starts from **measured concurrent full-DAG duration at the densest table profile**, not single-file Docling speed. Dedicated batch GPU pools or horizontally scaled CPU worker pools absorb those bursts cleanly without starving live inference nodes.

> **Key Takeaway:** Concurrent full-DAG duration at the densest document layout is the only reliable sizing floor for ingestion clusters. CPU contention and embedding overhead easily double naive solo-parser estimates.

---

## 6. Five Tests Before Promoting a RAG Ingestion Plane

Before promoting any self-hosted RAG ingestion pipeline past PoC, five break-tests separate a demo from a production control plane:

1. **Upload a PDF where only 10% of pages are scanned images.** Does per-page OCR trigger cleanly and fail closed if a scanned page returns zero text, or do those pages vanish silently?
2. **Send malformed JSON or stop DSPA while uploading a PDF.** Does the webhook return HTTP 5xx so object-store queuing retries, or HTTP 200 while dropping the filing?
3. **Kill the embedding step halfway through a regulatory update.** Does the previous active rule survive untouched in Milvus, or did the pipeline retire old chunks before inserting new ones?
4. **Re-upload last month's baseline PDF after a newer amendment is live.** Does the `effective_date_int` guard block the older version from reactivating?
5. **Run `oc auth can-i get secrets` as the ingestion ServiceAccount and check `oc get routes`.** Are Secrets denied and all storage and model endpoints strictly ClusterIP-only?

Until all five checks pass live, an ingestion plane's real failure mode stays untested.

---

## 7. From One Node to Production: Support Tiers & Guardrails

Those five tests passed on one node. Production adds high availability, durable object storage, entitled RHEL builds, and horizontal worker scaling. Every OpenShift AI component used in this build maps cleanly to Red Hat's RHOAI 3.5 support posture:

| OpenShift AI / Cluster Component | RHOAI 3.5 Support Tier | Role in This Build |
| :--- | :--- | :--- |
| **AI Pipelines (KFP v2 / DSPA)** | GA | Orchestrates 4-step DAGs; lab runs below Red Hat's supported SNO hardware minimum |
| **MLflow 3.14** | Managed component (since 3.4) | Tracks ingestion metrics per workspace; SQLite PVC here (external PostgreSQL + S3 for prod) |
| **OpenShift Internal Registry & LVMS** | GA (OpenShift 4.20) | Hosts `rag-worker:ubi9` and local NVMe PVCs on bare-metal SNO |
| **Milvus 2.5.27 (Standalone)** | Community / Self-Managed | Native UTF-8 `icu`/`chinese` BM25 + HNSW vector index (distributed Milvus + ODF for prod) |
| **MinIO Community Edition** | Archived Upstream (Lab-Only) | ClusterIP-only S3 eventing here; replaced by Red Hat ODF (Ceph RGW) or enterprise S3 in prod |

Moving from a single-node engineering proving ground to a regulated production cluster requires four specific control-plane upgrades beyond this lab build:

> **Production Guardrails Beyond This Benchmark**
>
> - **External utf8mb4 DSPA Database:** Production clusters accepting raw non-ASCII S3 filenames move pipeline metadata to managed utf8mb4 MariaDB or MySQL via `dspa.spec.database.externalDB`.
> - **Durable Storage & High-Volume Eventing:** Production object storage replaces archived MinIO CE with Red Hat ODF (Ceph RGW) or enterprise S3; burst volumes above 100 uploads/sec promote the 25m Python webhook to Red Hat Streams for Apache Kafka + KEDA.
> - **Entitled UBI 9 Builds & Image Scanning:** Regulated UBI 9 builds mirror EPEL and RHEL packages through Red Hat Satellite and Quay with Clair vulnerability scanning and signed digests rather than unsubscribed public repos.
> - **Isolated CPU vs. GPU Worker Pools:** Dedicated autoscaled CPU or batch GPU pools keep Docling and Granite ingestion bursts isolated from live vLLM serving nodes.

With our sovereign ingestion control plane hardened, audited, and concurrency-measured, **[Part 05](https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402)** shifts purely to **Healthcare (NHIA) data engineering** — tackling 200 vs. 300 DPI OCR, inter-CJK space normalization, dynamic column cuts, and temporal rule staging.

When building self-hosted RAG ingestion on Kubernetes, which control-plane seam bit your team hardest first — database encodings, container OCR packaging, or burst worker sizing? Share your experience in the comments.

**Series Navigation:** **[<- Previous: Post #03 — Where AI Readiness Gates Fail on OpenShift AI 3.5](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel)** · *Part 04 (You are here)* · **[Next: Post #05 — Taming Real Taiwan PDFs ->](https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402)**

### Full Retina Edition & Declarative Manifests
- **Full Retina Edition (GitHub Pages):** [Sovereign RAG Pipelines on OpenShift AI 3.5: Control-Plane Scars](https://michlin0825.github.io/showroom-to-bare-metal/track-a/04-sovereign-zhtw-rag-platform/)
- **Reproducible Code & Manifests:** All declarative manifests, multi-stage UBI 9 builds, and KFP v2 pipelines for this build live in **[`manifests/lab-a3/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a3)**.
