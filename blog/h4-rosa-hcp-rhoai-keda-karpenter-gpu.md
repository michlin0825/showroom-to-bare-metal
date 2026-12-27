---
title: "Elastic AI on ROSA HCP: RHOAI 3.5, KEDA, Karpenter GPUs & Zero-Drop SSE"
published: true
description: "Live 2-layer GPU autoscaling benchmark on hardened AWS ROSA HCP 4.22.25 with Red Hat OpenShift AI 3.5, KEDA, Karpenter GPU AutoNode, CMK private ECR, and External OIDC: 2.25x faster 24.58 GB cold pulls (4m 29s vs. 10m 04s), 54/54 zero-drop SSE streams across scale-in, 69.9% off-hours GPU spend reduction (26.8% total vs. 1x / 47.1% total vs. 2x), and 5 real production battle scars."
tags: aws, openshift, ai, finops
series: "AWS ROSA HCP in Production: Managed OpenShift & Hybrid Fleet"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/h4-cover.png
---

Scaling an LLM inference service like a standard CPU microservice either stalls user prompts behind silent queues or burns thousands of dollars a month on idle cloud GPUs. Even when teams add queue-based autoscaling, stock container pulls over a NAT Gateway and default pod drains turn a clean architecture diagram into a 20-minute cold start and truncated responses.

In this walkthrough, we chain **Kubernetes Event-driven Autoscaling (KEDA)** with hosted **Red Hat build of Karpenter (AutoNode)** live on private **ROSA HCP** 4.22.25 and **Red Hat OpenShift AI (RHOAI)** 3.5. Private Customer-Managed Key (CMK) Amazon ECR and 750 MB/s gp3 storage cut our 24.58 GB cold pull **2.25×** to **4m 29s**, a three-part drain held **54/54** streaming responses with zero drops across scale-in, and scheduled off-hours shutdown cut Dev/UAT GPU pool spend by **69.9%** (**26.8%** lower total cluster spend vs. 1× 24×7, or **47.1%** lower total vs. 2× peak).

*(Part 04 of our "AWS ROSA HCP in Production: Managed OpenShift & Hybrid Fleet" series — written to stand completely on its own, covering queue-driven GPU elasticity, private ModelCar mirroring, zero-drop Server-Sent Events draining, and honest cloud AI FinOps.)*

---

## 1. Why CPU Autoscaling Fails LLMs — and Why Two Decoupled Layers Win

In Part 03, hosted Karpenter AutoNode packed 50 stateless CPU pods onto right-sized Spot instances in 3m 30s. Sixty days into an enterprise ROSA HCP rollout, the AI platform team brings a fundamentally different workload to the same cluster: **Llama-3.2-3B-Instruct** served via **vLLM** on NVIDIA L4 (g6.xlarge) and A10G (g5.xlarge) GPUs.

Three physical realities break standard Kubernetes autoscaling the moment LLM inference enters the cluster:

- **CPU Stays Flat While Prompts Queue:** During our live 28-way concurrent burst against a single vLLM replica capped at 16 active sequences (`--max-num-seqs=16`), 12 user requests sat stalled in the waiting queue while pod CPU hovered steadily at 1,015m (just 50.8% of its 2-CPU request). A default 70% CPU Horizontal Pod Autoscaler would never fire a single scale-out event.
- **24.58 GB Cold Pulls Expose Every Storage and Network Bottleneck:** Booting a fresh GPU node is only half the wait. Pulling a 17.94 GB vLLM CUDA runtime, a 6.46 GB ModelCar (OCI-packaged model weights) image, and a 0.19 GB RBAC proxy across a public NAT Gateway onto stock 125 MB/s gp3 disks consumed **10m 04s** on our stock baseline run — pushing end-to-end scale-out to **19m 44s (1,184s)**.
- **Default Pod Termination Truncates Live Streams:** Standard Kubernetes rollouts send SIGTERM while kube-proxy still routes traffic and before long-running token streams finish. During our unhardened scale-in test, default termination dropped active **Server-Sent Events (SSE)** responses mid-sentence.

> **Live Build Context at a Glance**
> - **Hardened Baseline Inherited From Part 02:** Private Red Hat OpenShift Service on AWS with Hosted Control Planes (ROSA HCP) 4.22.25 on Kubernetes v1.35.10 in us-east-1 (VPC 10.2.0.0/16, zero public load balancers), provisioned in 12m 37s with Amazon Cognito External OIDC, one Customer-Managed Key (CMK) encrypting etcd, EBS, and ECR, Instance Metadata Service v2 (IMDSv2) required, and private S3/ECR VPC endpoints.
> - **Controlled A/B Evidence:** Every optimization below was measured live on the same ROSA HCP 4.22.25 stack (RHOAI 3.5.7, NVIDIA GPU Operator v26.7.3, and KEDA v2.20.2) against our archived stock-default run (public NAT pull, 125 MB/s gp3, default drain), using identical Llama-3.2-3B ModelCar weights (`@sha256:86547525...`) on an untainted 2× m5.2xlarge platform base. Each posture reflects a **single live run (n = 1)** proving deterministic pull, PDB, and graceful-drain mechanics rather than multi-run statistical confidence.

Figure 1 maps the full two-layer architecture inside our private VPC. Notice the clean separation of responsibility: **KEDA and Karpenter never communicate directly.** Their sole handshake is a Pending GPU pod requesting `nvidia.com/gpu: 1` with a matching toleration:

![ROSA HCP 4.22.25 Two-Layer Elastic AI and Private ECR Architecture](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h4/00-h4-keda-karpenter-2layer-ai-arch.png?v=2)

*Figure 1: Two-layer GPU elasticity on ROSA HCP 4.22.25 — Layer 1 (KEDA on the untainted m5.2xlarge base) scales vLLM pods from verified-TLS Thanos PromQL metrics, while Layer 2 (hosted Karpenter AutoNode in Red Hat's control plane) provisions On-Demand g6.xlarge/g5.xlarge nodes backed by CMK-encrypted private ECR and tuned 750 MB/s gp3 storage.*

> **Key Takeaway:** Decoupling pod demand (KEDA watching vLLM request queues) from GPU supply (hosted Karpenter watching Pending GPU pods) keeps both controllers simple while allowing each layer to follow its own security and FinOps rules.

---

## 2. Executive Scoreboard: Live Cold-Start Physics & Monthly GPU FinOps

Before walking through each production control, Figure 2 pairs our measured cold-start telemetry (before and after hardening) with an auditable monthly FinOps model at public us-east-1 On-Demand rates ($0.8048/hour g6.xlarge EC2 + $0.1710/hour ROSA 4-vCPU license + $0.0816/hour tuned 120 GiB gp3 8000 IOPS / 750 MB/s = **$1.0574/hour** per active GPU node):

![Live ROSA HCP 4.22.25 GPU Cold-Start Telemetry and Monthly FinOps Model](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h4/01-h4-gpu-coldstart-and-finops-chart.png?v=2)

*Figure 2: Panel A compares live end-to-end boot times across stock NAT/125 MB/s defaults (19m 44s) versus private CMK ECR + 750 MB/s gp3 (14m 57s burst with g6 → g5 failover; 13m 17s 0 → 1 wake-up); Panel B reconciles monthly GPU pool spend against the fixed platform floor.*

| Live Benchmark Metric (24.58 GB Total Pull) | Stock Default Baseline (NAT + 125 MB/s gp3) | Production-Hardened Stack (Private ECR + 750 MB/s gp3) | Measured Improvement |
| :--- | :---: | :---: | :--- |
| **Cold Pull: `vllm-cuda-rhel9` (17.94 GB)** | 7m 09.7s (41.7 MB/s) | **2m 24.3s (124.3 MB/s on g6.xlarge)** | **2.98× faster** (4m 45.4s saved) |
| **Cold Pull: `modelcar-catalog` (6.46 GB)** | 2m 48.0s (38.5 MB/s) | **2m 01.4s (53.2 MB/s, gzip CPU cap)** | **1.38× faster** (46.6s saved) |
| **Combined 3-Image Cold Pull (24.58 GB)** | 10m 03.8s (40.7 MB/s) | **4m 28.7s (91.5 MB/s on g6.xlarge)** | **2.25× faster** ($0 NAT egress) |
| **1 → 2 Burst End-to-End (28-Way Load)** | 1,184s (19m 44s) | **897s (14m 57s, incl. g6 → g5 failover)** | **4m 47s faster** |
| **0 → 1 Scheduled Wake-Up (g6.xlarge)** | — | **797s (13m 17s: 13s EC2 → 405s GPU Op → 797s vLLM)** | **6m 27s faster** vs. stock burst *(5-stage anatomy in Section 5)* |
| **2 → 1 Scale-In SSE Streaming Integrity** | 40/42 OK (2 truncated mid-stream) | **54/54 OK (100.0%, 0 drops across 759s)** | **Zero user-visible truncation** |
| **Off-Hours Scale-to-Zero Drain (1 → 0)** | — | **551s (9m 11s) → 0 pods, 0 GPUs, 0 GPU EBS** | **$0.00/hour GPU meter** |

### Honest CFO Cost Deconstruction (Fixed Floor vs. Variable GPU Lane)

A common cloud AI FinOps pitfall is quoting headline GPU percentage cuts without showing the fixed platform floor underneath. Using public us-east-1 On-Demand list rates verified December 2026 (illustrative estimate, not a project quote; private discounts excluded), the mandatory 2-worker untainted base ($0.25/hour HCP + 2× m5.2xlarge compute and ROSA licenses) sets a fixed compute floor of **$1,242/month** — all monthly totals below are rounded from exact cents, excluding base worker default root EBS (~$48/month), 24.40 GB private ECR storage (~$2.50/month), and fixed VPC NAT plus ECR interface endpoints (~$128/month), which stay identical across every row:

| Operating Posture (us-east-1 List Rates) | Fixed Base Floor (CP + 2× m5.2xlarge) | Variable GPU Pool ($1.0574/hr g6.xlarge) | Monthly Total | GPU Pool Savings | Total Cluster Savings |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Static Peak 24×7** (2× g6.xlarge, 1,460h) | $1,242 | $1,544 | **$2,786/mo** | Baseline | Baseline |
| **Interactive Prod Elastic** (1 warm + 110h burst) | $1,242 | **$888** | **$2,131/mo** | **42.5% lower** | **23.5% lower** |
| **Dev / UAT Scheduled** (10h/day × 22d, 0 off-hrs) | $1,242 | **$233** | **$1,475/mo** | **69.9% lower** vs. 1× ($772) / **84.9% lower** vs. 2× | **26.8% lower** vs. 1× ($2,014) / **47.1% lower** vs. 2× Peak |

- **Where Fixed-Floor Dilution Matters:** On a small 1–2 GPU lab cluster, the $1,242/month base accounts for roughly half of peak spend, compressing a 69.9% GPU cut vs. 1× 24×7 to **26.8% total cluster savings** (and compressing the 42.5% elastic GPU cut vs. 2× peak to **23.5% total savings**).
- **Where Enterprise Scale Multiplies the Payoff:** On an 8-GPU Dev/UAT inference pool ($6,175/month static GPUs + $1,242/month base = $7,417/month), GPUs represent 83.3% of compute spend — so a 220-hour/month off-hours schedule ($1,861/month GPUs + $1,242 base = $3,103/month) translates directly into **~58% total cluster savings** (crossing **60%+** at 10+ GPUs).

> **Key Takeaway:** Private ECR plus tuned gp3 slashes cold image pulls by 2.25×, yet a 13m 17s cold GPU boot still far exceeds 60-second HTTP timeouts and 2-minute Spot reclamation notices — proving that `minReplicas: 1` for interactive production and On-Demand GPU capacity remain non-negotiable.

---

## 3. Pillar 1: Private CMK ECR Mirroring & Tuned gp3 Eliminate the Pull Wall

Pulling 24.58 GB of AI container layers across a public NAT Gateway fails three production checks at once: every new GPU node pays AWS NAT data-processing fees ($0.045/GB), external registry throttling injects unpredictable tail latency, and restricted enterprise clusters forbid direct worker egress to `quay.io` or `registry.redhat.io`.

### Closed-Environment 24.40 GB Mirroring Blueprint

Instead of streaming 24.40 GB across the two heavyweight images (vLLM 17.94 GB + ModelCar 6.46 GB, representing 99.3% of the 24.58 GB total pod pull alongside the 0.19 GB RBAC proxy) through a laptop over residential broadband, we run a cloud-to-cloud mirror from our c6i.xlarge AWS Systems Manager (SSM) Bastion inside us-east-1 into two CMK-encrypted Amazon ECR repositories (`rhaii/vllm-cuda-rhel9` and `redhat-ai-services/modelcar-catalog`) — completing all 24.40 GB in just **7m 37s** (101s ModelCar + 356s multi-arch vLLM) — and bind ROSA HCP's declarative digest mirror:

```bash
# 1. Pre-create CMK-encrypted ECR repos (ECR never auto-creates repos on push)
# 2. Cloud-to-cloud mirror preserving multi-arch manifest list digests (--all)
skopeo copy --all --preserve-digests --authfile /tmp/auth.json \
  docker://quay.io/redhat-ai-services/modelcar-catalog@sha256:86547525... \
  docker://222222222222.dkr.ecr.us-east-1.amazonaws.com/redhat-ai-services/modelcar-catalog@sha256:86547525...

# 3. Declarative ROSA HCP digest mirror (managed ImageDigestMirrorSet / IDMS in Hosted CP)
rosa create image-mirror --cluster rosa-h4 --type digest \
  --source registry.redhat.io/rhaii/vllm-cuda-rhel9 \
  --mirrors 222222222222.dkr.ecr.us-east-1.amazonaws.com/rhaii/vllm-cuda-rhel9
```

Four operational details make this pattern survive Day-2 production cleanly:

- **Zero 12-Hour ECR Token Expiry:** Storing `aws ecr get-login-password` inside OpenShift's global pull secret breaks every 12 hours when the token expires. Attaching `AmazonEC2ContainerRegistryReadOnly` plus CMK `kms:Decrypt` directly to `ManagedOpenShift-HCP-ROSA-Worker-Role` lets kubelet's native AWS ECR credential provider refresh short-lived tokens automatically forever.
- **Pin ModelCar by `@sha256:` Digest:** ROSA HCP `image-mirror` only supports `--type digest`. Pinning `storageUri: oci://quay.io/redhat-ai-services/modelcar-catalog@sha256:86547525...` guarantees 100% private ECR interception, whereas a mutable tag silently bypasses the mirror and falls back to public `quay.io`.
- **CRI-O Mirror Transparency:** Even while CRI-O pulls every byte privately from ECR over the $0 S3 Gateway Endpoint, `oc describe pod` and kubelet events still print the canonical upstream `quay.io` and `registry.redhat.io` URIs — confirming interception belongs to `rosa list image-mirrors` and the **2.98×** throughput jump rather than pod event hostnames.
- **Scaling to Air-Gapped Enclaves:** In fully disconnected or `zero_egress` environments without a bastion internet path, the same two digest targets move cleanly into an oc-mirror v2 ImageSetConfiguration bundle carried into the enclave via S3 or portable media.

### Tuning OpenshiftEC2NodeClass for 750 MB/s Unpack & CMK Parity

Fast network transfer means nothing if a stock 125 MB/s gp3 root volume bottlenecks container layer extraction. On OpenshiftEC2NodeClass, we provision 120 GiB gp3 disks at 8,000 IOPS and 750 MB/s throughput, encrypted with the exact same Customer-Managed KMS key as etcd and requiring IMDSv2:

```yaml
apiVersion: karpenter.hypershift.openshift.io/v1
kind: OpenshiftEC2NodeClass
metadata:
  name: gpu-modelcar-class
spec:
  version: "4.22.25"
  metadataOptions:
    httpTokens: Required
  subnetSelectorTerms:
    - tags: { karpenter.sh/gpu-discovery: rosa-h4 }
  securityGroupSelectorTerms:
    - tags: { karpenter.sh/gpu-discovery: rosa-h4 }
  blockDeviceMappings:
    - deviceName: /dev/xvda
      rootVolume: RootVolume
      ebs:
        volumeSizeGiB: 120
        volumeType: GP3
        iops: 8000
        throughput: 750
        encrypted: Encrypted
        kmsKeyID: "arn:aws:kms:us-east-1:222222222222:key/2fd8d8a4-..."
        deleteOnTermination: Delete
```

One easy Day-1 schema trap verified via `oc explain`: unlike upstream AWS Karpenter EC2NodeClass (which accepts lowercase `gp3` and boolean `true`), ROSA HCP's OpenshiftEC2NodeClass strictly enforces capitalized string enums (`GP3`, `Encrypted`, `Delete`, and `RootVolume`) on admission.

### Live Battle Scar #1: The Single-Blob Gzip CPU Ceiling on ModelCar Images

- **Symptom:** Moving from public NAT + 125 MB/s gp3 to private ECR + $0 S3 Gateway + 750 MB/s gp3 accelerated the multi-layer 17.94 GB `vllm-cuda-rhel9` image **2.98×** (7m 10s down to **2m 24s** at **124.3 MB/s**), yet the 6.46 GB ModelCar image only improved **1.38×** (2m 48s down to **2m 01s** at **53.2 MB/s**).
- **Cause:** Checking our skopeo mirror log exposed the physics: `vllm-cuda-rhel9` unpacks multiple layers concurrently across CPU cores, whereas `modelcar-catalog` packages almost all 6.46 GB of safetensors weights inside **one monolithic gzip blob** — capping CRI-O decompression on a single vCPU core of our 4-vCPU g6.xlarge regardless of 750 MB/s disk headroom.
- **Fix / Production Alternative:** Keeping private ECR + 750 MB/s gp3 as our baseline already saves 5m 35s per GPU boot and eliminates NAT fees; for latency-critical 70B+ models, teams can repackage ModelCar weights with `zstd:chunked` or mount read-only weights from high-throughput **Amazon FSx for Lustre** or **Amazon EFS** to bypass single-thread gzip extraction.

> **Key Takeaway:** Private CMK ECR over a $0 S3 Gateway Endpoint combined with 750 MB/s gp3 cuts cold GPU pulls 2.25× with zero 12-hour credential drift, while exposing single-blob gzip CPU decompression as the next physical floor.

---

## 4. Pillar 2: Queue-Driven KEDA + Karpenter GPU Scale-Out & Multi-Family Failover

With fast, private image delivery locked in, Layer 1 connects vLLM's live request queues to Kubernetes pod replicas without exposing any insecure Prometheus bypasses.

### Verified-TLS KEDA on Thanos :9092 (Zero unsafeSsl)

We enable OpenShift User Workload Monitoring — letting RHOAI 3.5.7 auto-scrape `vllm:num_requests_waiting` with zero custom PodMonitor manifests — install Red Hat's **Custom Metrics Autoscaler (KEDA)** with `caConfigMaps: [openshift-service-ca-bundle]`, and deploy our Llama-3.2-3B workload as a GA InferenceService (v1beta1, RawDeployment, `autoscalerClass: keda`). Red Hat's odh-model-controller automatically reconciles both the ScaledObject and its `inference-prometheus-auth` TriggerAuthentication — querying `thanos-querier.openshift-monitoring.svc.cluster.local:9092` over verified TLS (`unsafeSsl: "false"`) using a namespace-scoped ServiceAccount token.

Two asymmetric Prometheus triggers protect both scale-out speed and scale-in safety:

```yaml
autoScaling:
  behavior:
    scaleUp:   { stabilizationWindowSeconds: 0 }
    scaleDown: { stabilizationWindowSeconds: 300 }
  metrics:
    - type: External
      external:
        metric:
          backend: prometheus
          serverAddress: https://thanos-querier.openshift-monitoring.svc.cluster.local:9092
          namespace: h4-ai
          query: sum(vllm:num_requests_waiting{namespace="h4-ai"}) or vector(0)
        target: { type: Value, value: "4" }
    - type: External
      external:
        metric:
          backend: prometheus
          serverAddress: https://thanos-querier.openshift-monitoring.svc.cluster.local:9092
          namespace: h4-ai
          query: sum(vllm:num_requests_running{namespace="h4-ai"}) or vector(0)
        target: { type: Value, value: "16" }
```

The live terminal proof below shows KEDA mounted `openshift-service-ca-bundle` cleanly and generated both `unsafeSsl=false` Prometheus triggers pointing at `thanos-querier:9092`:

![Live KEDA Controller and Verified-TLS Thanos ScaledObject Proof](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h4/02-h4-live-keda-scaledobject-thanos.png?v=2)

*Figure 3: Live `oc` verification showing KEDA "Installation Succeeded" with `openshift-service-ca-bundle`, `ScaledObject/llama-3-2-3b-predictor` READY=True, and both verified-TLS (`unsafeSsl=false`) triggers against `thanos-querier:9092`.*

Opening the RHOAI 3.5 Dashboard (authenticated as `platform-eng@example.com` via Amazon Cognito External OIDC over our single SSM tunnel) shows `llama-3-2-3b` registered and serving Ready under the vLLM NVIDIA GPU ServingRuntime for KServe:

![Live RHOAI 3.5 Dashboard Authenticated via Cognito External OIDC Showing Llama-3.2-3B Ready](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h4/02b-h4-live-rhoai35-dashboard-llm-serving.png)

*Figure 4: Private RHOAI 3.5 Dashboard logged in as `platform-eng@example.com` via Cognito External OIDC, showing `llama-3-2-3b` in namespace `h4-ai` with 1 warm GPU replica Ready.*

### Live 28-Way Burst & Automatic Multi-Family GPU Failover

At t = 0s, we launched a 28-way concurrent prompt burst (`h4-loadgen`, compliant with PodSecurity: restricted). Because vLLM caps active batches at 16 (`--max-num-seqs=16`), `vllm:num_requests_waiting` jumped immediately to **12** (tripling our threshold of 4). KEDA requested replica #2 within seconds; the Pending pod carrying `nvidia.com/gpu: 1` immediately triggered hosted Karpenter AutoNode (`NodePool/gpu-inference`, pinned to `on-demand` across g6 and g5 families in us-east-1a and us-east-1b — using g5.xlarge at ~$1.006/hour EC2 strictly as an automatic capacity fallback behind our cheaper $0.8048/hour g6.xlarge primary).

During the live burst, AWS threw a real-world capacity curveball — and proved why multi-family GPU NodePools beat single-family MachinePools.

**Pull-Speed Note:** Pod #1 on our primary **g6.xlarge** (0 → 1 wake-up) pulled 24.58 GB in **4m 29s** (91.5 MB/s), whereas Pod #2 landed on an older-gen **g5.xlarge** capacity fallback during this 1 → 2 burst and pulled in **5m 16s** active pull time (5m 20s wall clock) due to slower per-core decompression throughput.

- **t = 0s → 161s (Failover Join & NFD Label):** Karpenter first launched `gpu-inference-w4t4d` (g6.xlarge in us-east-1b), which stalled in READY=Unknown. Without any operator intervention, Karpenter launched fallback NodeClaim `gpu-inference-nt6l9` (g5.xlarge in us-east-1a), joining the cluster and receiving Node Feature Discovery's `nvidia.com/gpu.present=true` label by **161s** (requiring an explicit `nvidia.com/gpu:NoSchedule` toleration on `ds/nfd-worker` so NFD schedules onto tainted GPU nodes before GPU Operator runs).
- **t = 161s → 421s (GPU Operator Driver Init):** NVIDIA GPU Operator's Driver Toolkit and device-plugin initialized across **4m 20s** before advertising allocatable `nvidia.com/gpu=1` and letting kube-scheduler place Pod #2.
- **t = 421s → 741s (Private ECR Pull on g5.xlarge Fallback):** Pod #2 pulled all 24.58 GB from private ECR onto its 750 MB/s gp3 disk in **5m 16s** active pull time (modelcar 2m 05s + vllm 3m 07s at 95.7 MB/s + rbac-proxy 3.6s; 5m 20s wall clock).
- **t = 741s → 897s (14m 57s Total):** After **2m 36s** of vLLM startup and VRAM weight load, Pod #2 passed readiness (pods=2), draining waiting prompts from **12 down to 5** immediately — still **4m 47s faster** than our stock baseline even while absorbing a live g6 → g5 hardware failover.

In the peak-burst terminal capture below, the NODECLAIM table shows all three claims side by side — the stalled g6.xlarge (Unknown) and Karpenter's automatic g5.xlarge failover (True) serving alongside our warm g6.xlarge:

![Live Peak 1-to-2 GPU Burst Showing KEDA Pods and Karpenter g6-to-g5 Multi-Family Failover](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h4/03-h4-live-keda-gpu-scaleout-1to2.png?v=2)

*Figure 5: Live peak burst terminal proof (pods=2, gpus=2) capturing Karpenter's real-time multi-family failover from stalled g6.xlarge (`gpu-inference-w4t4d`, Unknown) to g5.xlarge (`gpu-inference-nt6l9`, True) across us-east-1a.*

In the Workload AWS EC2 Console (222222222222), **Instances (5)** appear running at peak after Karpenter consolidated from the pricier g5.xlarge fallback back onto two cheaper Multi-AZ g6.xlarge nodes across us-east-1a and us-east-1b (2× g6.xlarge GPUs + 2× m5.2xlarge base + 1× c6i.xlarge SSM Bastion):

![AWS EC2 Console at Peak Burst Showing 2 On-Demand g6.xlarge GPU Nodes Running Across Two AZs](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h4/06a-h4-live-aws-ec2-gpu-peak-2x-running.png)

*Figure 6: Workload AWS EC2 Console (222222222222, us-east-1) at peak GPU burst — 5 Running instances including 2 On-Demand g6.xlarge GPU workers across us-east-1a and us-east-1b.*

### Live Battle Scar #2: RHOAI 3.5 LLMInferenceService Mandates wva vs. GA InferenceService + KEDA

- **Symptom:** Attempting to deploy RHOAI 3.5's newer LLMInferenceService (v1alpha2) with a standalone KEDA scaling spec failed admission immediately with a hard CRD error:

```text
The LLMInferenceService "llama-3-2-3b" is invalid:
spec.scaling: Invalid value: "object": wva is required when scaling is configured
```

- **Cause:** Running `oc explain llminferenceservice.spec.scaling --recursive` confirmed that LLMInferenceService v1alpha2 ties autoscaling to Red Hat's **Workload-Variant-Autoscaler (WVA)** controller (Technology Preview in RHOAI 3.5), rather than raw KEDA Prometheus triggers.
- **Fix:** For GA production queue autoscaling on RHOAI 3.5 today, we deploy KServe InferenceService (v1beta1, RawDeployment) with `serving.kserve.io/autoscalerClass: keda`, which natively owns the ScaledObject, verified-TLS Thanos auth, and `serving.kserve.io/stop` scale-to-zero annotation.

### Live Battle Scar #3: RHOAI 3.5 Dashboard Returns HTTP 403 Under External OIDC

- **Symptom:** Inheriting Part 02's Amazon Cognito External OIDC (`--external-auth-providers-enabled`) gave instant HTTP 200 login on the OpenShift Web Console, yet opening `rh-ai.apps.rosa...` returned **HTTP 403** with `GatewayConfig/default-gateway` stuck in Not Ready:

```text
message: Cluster is in OIDC mode but GatewayConfig has no OIDC configuration
reason: NotReady
```

- **Cause:** Unlike OpenShift's Web Console (wired automatically by `rosa create external-auth-provider`), RHOAI 3.5's Dashboard sits behind its own kube-auth-proxy managed by `GatewayConfig/default-gateway`. When ROSA HCP runs in External OIDC mode, OpenShift's built-in OAuth server is disabled, leaving kube-auth-proxy without an issuer, callback URL, or client secret.

Figure 7 illustrates both authentication paths across the exact same private SSM tunnel so platform teams can wire RHOAI External OIDC cleanly on Day 1:

![External OIDC on ROSA HCP Comparing OpenShift Console Auto-Wiring vs. RHOAI 3.5 GatewayConfig](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h4/00b-h4-cognito-oidc-console-vs-rhoai-gateway.png?v=2)

*Figure 7: Side-by-side External OIDC flow — Path A (OpenShift Console `/auth/callback`) works automatically on creation, while Path B (RHOAI 3.5 Dashboard `/oauth2/callback`) requires three explicit wiring steps before returning HTTP 200.*

- **Fix:** We added `https://rh-ai.apps.rosa.../oauth2/callback` to the Cognito App Client's allowed callbacks, stored the Cognito client secret in `Secret/cognito-oidc-client-secret` inside `openshift-ingress`, patched `GatewayConfig/default-gateway` with `spec.oidc` (`issuerURL`, `clientID`, `clientSecretRef`), and appended `cluster-admins` to `Auth/auth` `spec.adminGroups`.

> **Key Takeaway:** Inspecting live CRDs before templating RHOAI 3.5 autoscalers, allowing multiple GPU families (g6 + g5) so AWS capacity hiccups self-heal automatically, and wiring `GatewayConfig/default-gateway` alongside Cognito External OIDC from Day 1 kept our cluster resilient across every live surprise.

---

## 5. Pillar 3: Zero-Drop SSE Draining & Honest Scale-to-Zero Physics

Fast GPU scale-out only solves half the lifecycle. Retiring expensive GPU nodes safely — without breaking active LLM conversations — requires engineering both the pod drain handshake and the off-hours schedule explicitly.

### Why Standard Pod Drains Break LLM Streaming (and Why On-Prem Needs This Too)

LLM inference endpoints hold long-lived HTTP SSE connections open for 5 to 45 seconds while streaming tokens back to the caller. Under default Kubernetes termination, kubelet sends SIGTERM at the exact instant the pod starts leaving the Service Endpoints table: kube-proxy keeps forwarding new requests for several seconds while vLLM aborts open connections mid-sentence.

In our archived stock-default run (setting only `terminationGracePeriodSeconds: 120` with no preStop, no `--shutdown-timeout`, and no PodDisruptionBudget), scale-in caused a **~2m 25s (145s) total zero-ready-pod inference blackout** — `ready_vllm_pods` plunged to 0 across six consecutive telemetry polls (t = 349s through t = 471s, recovering at t = 494s) as Karpenter consolidation disrupted the surviving GPU pod mid-scale-in — and truncated **2 of 42** live SSE streams at tokens 368/512 and 350/512.

Closing that gap takes **three coordinated layers** working together — and notably, **this exact formula applies equally to fixed bare-metal on-premises GPU clusters** during every vLLM rolling upgrade, monthly RHCOS/NVIDIA driver CVE node drain, and Kueue GPU rebalancing event:

1. **`lifecycle.preStop` (sleep 15):** Holds off SIGTERM for 15 seconds after pod termination begins so kube-proxy and OpenShift Ingress finish removing the pod IP from all routing tables before vLLM starts shutting down.
2. **vLLM `--shutdown-timeout=90`:** Tells vLLM to stop accepting new requests upon receiving SIGTERM while allowing every already-in-flight SSE stream up to 90 seconds to finish emitting `data: [DONE]`.
3. **`terminationGracePeriodSeconds: 120` + PodDisruptionBudget (`minAvailable: 1`):** Gives kubelet a 120-second budget (15s preStop + 90s drain + 15s safety margin) before SIGKILL, while the PDB guarantees Karpenter consolidation can never evict the surviving warm GPU replica.

```yaml
# Inside ServingRuntime/llama-3-2-3b (paired with terminationGracePeriodSeconds: 120 & PDB minAvailable: 1)
args:
  - --port=8080
  - --model=/mnt/models
  - --served-model-name={{.Name}}
  - --shutdown-timeout=90
lifecycle:
  preStop:
    exec:
      command: ["/bin/sh", "-c", "sleep 15"]
```

### Live Proof: 54/54 SSE Streams With Zero Drops Across 2 → 1 Scale-In

Right as we stopped the 28-way burst, we launched a continuous streaming canary (`h4-sse-canary`) firing multi-hundred-token SSE requests across the entire 12-minute scale-in and GPU consolidation window. Once burst `vllm:num_requests_waiting` dropped to 0, KEDA honored its 300-second scale-down stabilization window — with the canary's 1–3 active running requests computing `ceil(3/16) = 1` desired replica — retiring replica #2 cleanly at **204s** of the post-burst window while keeping replica #1 protected, and letting Karpenter terminate GPU node #2 at **759s (12m 39s)** with **`SSE_CANARY_DONE=True STREAMS_OK=54 (0 drops)`**!

In OpenShift's live **Observe → Metrics** view below (captured over the full 1-hour window with both PromQL queries visible), we can trace the entire lifecycle left-to-right: 16 running + 12 waiting at burst start, waiting dropping as GPU #2 joins (with a brief 2:14–2:20 PM dip back to 16 running / 12 waiting as Karpenter rebalanced g5.xlarge back to g6.xlarge before peaking near 30 running), and the gentle 1–3 running canary tail completing cleanly during scale-in:

![OpenShift Observe Metrics 1-Hour Curve Showing vLLM Running and Waiting Queues Across Burst and Scale-In](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h4/04-h4-live-ocp-metrics-vllm-queue-curve.png)

*Figure 8: Live OpenShift Observe → Metrics 1-hour chart authenticated via Cognito OIDC, showing `sum(vllm:num_requests_running{namespace="h4-ai"})` (green) and `sum(vllm:num_requests_waiting{namespace="h4-ai"})` (blue) across the full 1 → 2 → 1 burst, g5-to-g6 rebalance, and zero-drop canary window.*

The matching terminal proof below shows the completed canary alongside our surviving warm g6.xlarge GPU node:

![Live Safe 2-to-1 Scale-In Proof Showing 54 of 54 SSE Streams Completed With Zero Drops](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h4/04b-h4-live-safe-scalein-sse-zero-drops.png?v=2)

*Figure 9: Live post-scale-in terminal proof showing `h4-sse-canary` Succeeded with `STREAMS_OK=54 (0 drops)` and 1 warm g6.xlarge surviving intact under the three-part SSE drain and PDB.*

**Single-Run Reproducibility Note:** Our 54/54 vs. 40/42 SSE comparison comes from one live scale-in run per posture (n = 1, not a statistically powered sample), while the underlying 145-second zero-pod blackout without a PDB and mid-stream SIGTERM aborts without `preStop` and `--shutdown-timeout` reflect deterministic Kubernetes termination mechanics.

### Off-Hours Scale-to-Zero ($0/hr) & Timed Cold-Start Waterfall

For Dev, UAT, and batch workloads that sit idle 14 hours every night and all weekend, leaving even 1 warm GPU running wastes $539/month per GPU. Instead of hacking KEDA into unsupported 0-replica Prometheus polling (an empty GPU pool emits zero vLLM metrics!), we trigger Red Hat's official RHOAI 3.5 stop annotation — which a simple Kubernetes CronJob toggles at 19:00 and 08:30:

```bash
# 19:00 off-hours shutdown -> 0 pods, 0 GPU nodes, 0 GPU EBS ($0.00/hr)
oc annotate isvc llama-3-2-3b -n h4-ai serving.kserve.io/stop="true" --overwrite

# 08:30 pre-shift wake-up -> 1 warm GPU ready before first user arrives
oc annotate isvc llama-3-2-3b -n h4-ai serving.kserve.io/stop="false" --overwrite
```

Patching `serving.kserve.io/stop="true"` scaled `llama-3-2-3b` to 0 pods immediately and triggered Karpenter's `consolidateAfter: 60s` drain; all GPU nodes and their ephemeral 120 GiB gp3 volumes vanished in **551s (9m 11s)**:

![Live Off-Hours Scale-to-Zero Showing Zero vLLM Pods and Zero GPU Nodes](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h4/05-h4-live-keda-gpu-scalein-to-zero.png?v=2)

*Figure 10: Live off-hours verification after setting `serving.kserve.io/stop="true"` — STOP=true, zero vLLM pods, and `No resources found` for GPU nodes.*

Refreshing the Workload AWS EC2 Console (222222222222) confirms the CFO proof directly in AWS: **Instances (5) dropped cleanly to Instances (3)**, leaving zero GPU instances billing overnight:

![AWS EC2 Console After Off-Hours Scale-to-Zero Showing Zero GPU Instances Remaining](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h4/06b-h4-live-aws-ec2-gpu-idle-terminated.png)

*Figure 11: Same Workload AWS EC2 Console view (222222222222) after off-hours shutdown — Instances (3) remaining (2× m5.2xlarge base + c6i.xlarge bastion), confirming $0.00/hour GPU spend.*

Finally, patching `serving.kserve.io/stop="false"` timed every stage of a realistic 08:30 morning wake-up from scratch on a brand-new g6.xlarge (us-east-1b):

![Live Timed 0-to-1 Morning Wake-Up Cold-Start Waterfall](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h4/05b-h4-live-cron-wakeup-coldstart-waterfall.png?v=2)

*Figure 12: Live timed 0 → 1 wake-up waterfall — EC2 running at 13s, NVIDIA GPU Operator advertising `nvidia.com/gpu=1` and pod scheduled at 405s (6m 45s), and vLLM serving Ready=True at 797s (13m 17s).*

### Physical Anatomy of a 797-Second GPU Cold Boot (and Scaling From 3B to 70B+)

Decomposing Figure 12's live `wake_0to1` telemetry against our pod pull events shows exactly where every second went — and which levers compress cold boots below 3 minutes on larger enterprise GPU pools:

| Cold-Boot Stage | Elapsed Window | Duration & Share | Next-Frontier Lever (Enterprise & 70B+ Scale) |
| :--- | :---: | :---: | :--- |
| **1. EC2 Instance Launch** | 0s → 13s | **13s (1.6%)** | Already minimal via direct Karpenter EC2 Fleet API |
| **2. RHCOS Boot, Ignition & NFD Label** | 13s → 146s | **2m 13s (16.7%)** | Fixed RHCOS join overhead (pre-warmed pool for sub-60s SLAs) |
| **3. NVIDIA GPU Operator Driver Init** | 146s → 405s | **4m 19s (32.5%)** | Pre-baked GPU AMI or pre-compiled driver container cache |
| **4. Private CMK ECR Pull & Unpack (24.58 GB)** | 405s → 674s | **4m 29s (33.8%)** | `zstd:chunked` layers or shared **Amazon FSx for Lustre / EFS** |
| **5. vLLM Runtime Boot & VRAM Weight Load** | 674s → 797s | **2m 03s (15.4%)** | Direct GPU weight streaming (Run:ai Model Streamer / Tensorizer) |

Scaling this architecture from our 6.46 GB Llama-3.2-3B testbed onto 40–140 GB Llama-3.3-70B FP8 models on multi-GPU L40S or H100 nodes changes Stage 4 — replacing ModelCar root-disk unpack with shared **Amazon FSx for Lustre** or **EFS** — while Layer 1 KEDA queue scaling, Layer 2 multi-family Karpenter NodePools, and the three-part SSE drain stay 100% invariant.

### Live Battle Scar #4: Spot GPU Quotas & 2-Minute Reclamation vs. 13-Minute Cold Boots

- **Symptom & Cause:** Fresh AWS member accounts frequently default to 0 Spot G/VT vCPU quota (our account carried 504 On-Demand G/VT vCPUs vs. 0 Spot G/VT vCPUs). Even with Spot G-family quota unlocked, AWS issues only a **2-minute interruption warning** — less than one-sixth of our **13m 17s** replacement boot time.
- **Fix:** We pinned interactive LLM GPU NodePools strictly to `karpenter.sh/capacity-type: ["on-demand"]` across multiple families (g6, g5), reserving Spot strictly for stateless CPU tiers (Part 03) or checkpointed offline batch inference.

### Live Battle Scar #5: Three Silent Automation Traps Under Hardened External OIDC

- **Symptom & Cause:** Hardening Day-1 automation under External OIDC hit three subtle CLI traps: `rosa list operator-roles` empty-state text (`"No operator roles found for rosa-h4"`) falsely trips `grep -q`; OpenShift Cluster Manager (OCM) leaves `.console.url` as `null` for ~2 minutes after `state=ready`, breaking Cognito callback updates; and `oc whoami -t` returns empty on X.509 break-glass kubeconfigs.
- **Fix:** We switched operator-role checks to `aws iam list-roles`, polled `rosa describe cluster -o json` until `.console.url` matched `https://*`, and minted short-lived bearer tokens via `oc create token prometheus-k8s -n openshift-monitoring --duration=4h`.

> **Key Takeaway:** Pairing our three-part SSE drain with a PodDisruptionBudget eliminates both mid-stream truncation and 2-minute scale-in blackouts on cloud and on-prem GPUs alike, while `serving.kserve.io/stop` delivers clean $0/hour off-hours GPU savings without empty-metric polling hacks.

---

## 6. Objective Evaluation Criteria: Choosing the Right GPU Elasticity Tier

No single minimum-GPU policy fits every enterprise AI workload. Matching `minReplicas` and wake-up mechanics to actual user latency budgets prevents both 13-minute cold-start outages and unnecessary 24×7 GPU burn:

| Workload Tier | Recommended GPU Policy | Live Timing / SLA | Monthly GPU Cost (g6.xlarge) |
| :--- | :--- | :--- | :---: |
| **Option A: Interactive Prod (Chat, RAG, Agents)** | `minReplicas: 1` warm On-Demand GPU + KEDA burst (1 → N) + 3-part SSE drain | **0s** baseline latency; **13–15m** burst capacity; **0** SSE drops | **$888/mo** (1 warm + 110h burst, 42.5% lower vs. 2× Peak) |
| **Option B: Dev, UAT, & Business-Hours Internal AI** | CronJob toggling `serving.kserve.io/stop="true"` at 19:00 and `"false"` at 08:30 | **0s** during business hours (after 13m 17s pre-shift wake); **$0/hr** nights/weekends | **$233/mo** GPU pool (220h/mo: 69.9% lower GPU spend / 26.8% lower total cluster vs. 1× 24×7) |
| **Option C: Async / Offline Batch Inference** | Scale-to-zero (min=0) behind an async queue (SQS/KEDA) or AI Gateway request-holding proxy | **13–15m** cold start absorbed transparently by async queue | Pay strictly per batch job minute |

- **Where Option A Fits Best:** Fits customer-facing portals, internal copilots, and real-time RAG APIs where a 13-minute cold start breaks user SLAs, yet paying 24×7 for peak afternoon burst concurrency wastes over 40% of GPU spend.
- **Where Option B and Option C Fit Best:** Option B fits every non-production and regional business-hours cluster where a predictable 08:30 wake-up eliminates overnight burn; Option C fits overnight document extraction, embeddings, and compliance batch pipelines that already decouple submission from completion.

> **Production Guardrails Beyond This Benchmark**
> - **RHOAI 3.5 Autoscaler Support Tiers:** Per [Red Hat's OpenShift AI documentation](https://docs.redhat.com/en/documentation/red_hat_openshift_ai_self-managed/3.5), KServe InferenceService (v1beta1, RawDeployment) with KEDA is GA and production-ready today, whereas LLMInferenceService (v1alpha2) with Workload-Variant-Autoscaler (WVA) is evolving as Technology Preview — teams evaluating WVA can review current release notes before binding production SLAs to it.
> - **Day-2 NodeClass Upgrade Governance:** Pinning `spec.version: "4.22.25"` on OpenshiftEC2NodeClass guarantees exact AMI alignment during testing; for automated cluster upgrades, either coordinate `spec.version` bumps in GitOps or omit it so Karpenter tracks the Hosted Control Plane version alongside `expireAfter: 720h`.
> - **Persistent Storage & Larger Models:** Scaling GPU nodes to zero terminates ephemeral 120 GiB gp3 root volumes ($0/hour), while persistent model PVCs (EFS or FSx for Lustre for 70B+ multi-GPU models) continue billing independently.
> - **Zero-Wait Burst Overflow:** Because adding a cold GPU still takes 13–15 minutes even with private ECR, latency-sensitive production tiers experiencing sudden 10× traffic spikes pair KEDA burst scaling with temporary overflow routing (or provisioned headroom) through an AI Gateway until GPU #2 passes readiness.

---

## 7. Whiteboard Mental Model & Five-Point Production Checklist

The mental model we draw for AI platform and FinOps reviews is **The Two-Layer Decoupled GPU Loop**:

1. **Layer 1 — Queue-Driven Pod Scaling (KEDA on Base Workers):** Queries `thanos-querier:9092` over verified TLS (`openshift-service-ca-bundle`) on `vllm:num_requests_waiting` (0s up) and `vllm:num_requests_running` (300s down) to add or retire vLLM pods.
2. **Layer 2 — Pending-Pod GPU Provisioning (Hosted Karpenter AutoNode):** Watches Pending pods requesting `nvidia.com/gpu: 1`, launches multi-family On-Demand g6/g5 nodes with CMK-encrypted 750 MB/s gp3 disks, and pulls heavyweight images from private CMK ECR over a $0 S3 Gateway Endpoint.
3. **Graceful Exit & Off-Hours Schedule:** Protects live SSE streams via the three-part graceful drain plus PDB (`minAvailable: 1`), and parks Dev/UAT GPUs at $0/hour overnight via `serving.kserve.io/stop`.

### Five-Point Production Elastic AI Checklist on ROSA HCP

1. **Private CMK ECR & Digest Pinning:** Pre-creating CMK-encrypted ECR repos, mirroring vLLM and ModelCar cloud-to-cloud with `skopeo copy --all --preserve-digests`, attaching `AmazonEC2ContainerRegistryReadOnly` to the worker IAM role, and pinning `storageUri` by `@sha256:` guarantees 100% private pull interception with zero 12-hour token expiry.
2. **Tuned gp3 & Multi-Family On-Demand GPU Pool:** Configuring OpenshiftEC2NodeClass with capitalized enums (`GP3`, `Encrypted`, `Delete`), 750 MB/s throughput, and IMDSv2 across both g6 and g5 On-Demand families lets AWS AZ capacity gaps self-heal automatically.
3. **Verified-TLS KEDA & External OIDC Parity:** Mounting `openshift-service-ca-bundle` on KEDA, deploying GA InferenceService (`autoscalerClass: keda`), and wiring `GatewayConfig/default-gateway` + `/oauth2/callback` + `Auth/auth` alongside Cognito OIDC keeps scaling and dashboard access locked down from Day 1.
4. **Three-Part Zero-Drop SSE Drain:** Combining preStop sleep 15, vLLM `--shutdown-timeout=90`, `terminationGracePeriodSeconds: 120`, and PodDisruptionBudget (`minAvailable: 1`) prevents both mid-stream cuts and zero-pod scale-in blackouts on cloud and on-prem GPU clusters.
5. **Honest Minimum-GPU Policy:** Holding `minReplicas: 1` for interactive production (13m 17s cold boot cannot serve live HTTP requests), scheduling Dev/UAT to $0/hour off-hours via `serving.kserve.io/stop`, and reporting the fixed base floor alongside variable GPU savings keeps AI FinOps forecasts credible.

How does your team handle LLM traffic spikes on cloud GPUs today — holding 24×7 peak capacity, bursting on inference queues with private model mirrors, or overflowing to external model APIs while cold GPUs boot?

---

**Series Navigation:** **[← Part 01: Designing Your ROSA HCP Baseline](https://dev.to/michlin0825/from-bare-metal-to-managed-cloud-without-starting-over-designing-your-rosa-hcp-baseline-pgo)** · **[← Part 02: Private ROSA HCP in an AWS SRA Perimeter](https://dev.to/michlin0825/the-only-version-regulated-enterprises-accept-private-rosa-hcp-inside-an-aws-sra-multi-account-3pkk)** · **[← Part 03: Karpenter AutoNode & ROSA HCP FinOps](https://dev.to/michlin0825/rosa-hcp-karpenter-autonode-vs-cluster-autoscaler-cutting-compute-40-44k6)** · *Part 04 (You Are Here)*

*Up next in this series: Multi-AZ upgrades, Cross-Region Disaster Recovery, and hybrid bare-metal fleet governance on ROSA HCP.*

*Full Retina Edition & IaC Note: Read the [Full Retina Edition on GitHub Pages](https://michlin0825.github.io/showroom-to-bare-metal/track-h/h4-rosa-hcp-rhoai-keda-karpenter-gpu/) to zoom any diagram, OpenShift Metrics chart, or AWS EC2 Console proof cleanly. Key OpenshiftEC2NodeClass, KEDA, and zero-drop vLLM snippets are shown inline above; full turnkey Track H automation bundles stay private for live peer and hiring-manager walkthroughs on request, while our permanent open-source declarative IaC showcase remains available in [manifests/lab-a1 through lab-a5](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests).*
