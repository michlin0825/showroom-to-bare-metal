---
title: "Governing Hybrid AI on OpenShift AI 3.5: MaaS Token Limits, Gateway API, & Cloud-Burst Failover"
published: true
description: "Multi-tenant MaaS on bare-metal OpenShift AI 3.5.6: Free 429 vs Gold 200 token limits, Local 3B + External NVIDIA NIM 120B behind ONE Gateway, IPP secret label fix, & zero-downtime EOL swap."
tags: openshift, ai, kubernetes, devops
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/02-cover.png
---

Serving one unauthenticated model on a local GPU is a great demo, not an enterprise AI platform. The moment multiple teams share that cluster, platform engineers hit four urgent headaches: stopping noisy-neighbor GPU saturation, enforcing per-tier token budgets, bursting heavy queries to cloud flagships without handing out provider API keys, and surviving upstream cloud model retirements with zero downtime.

In this walkthrough, we built a multi-tenant, hybrid **Model-as-a-Service (MaaS)** gateway on bare-metal **Red Hat OpenShift AI (RHOAI) 3.5.6** — unifying a local 8 GB GPU and an external 120B cloud model behind one endpoint. Along the way, we proved live Free-tier HTTP 429/403 containment alongside uninterrupted Gold-tier failover, and turned an unexpected cloud model retirement into a **4-second** declarative swap.

*(Part 02 of our ["Showroom to Bare Metal"](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) series — written to stand completely on its own.)*

---

## 1. From Single-Model Demo to Multi-Tenant Hybrid Governance

Handing every application team direct GPU URLs and external vendor API keys works in a hackathon and collapses the first week of enterprise rollout. One runaway script saturates the local GPU for every other department, while a cloud vendor deprecating an API model forces dozens of internal apps to redeploy at once.

To solve that cleanly beyond a single-model cloud workshop, we placed an external **120B US/NVIDIA NIM** *(NVIDIA Inference Microservices)* **cloud-burst model** behind the **exact same** bare-metal MaaS Gateway as our local Llama-3.2-3B-Instruct GPU — proving two live governance tiers:

- **`maas-free-subscription` (`sandbox-free`):** Locked strictly to our local 3B GPU at **100 tokens / 1 min**, tripping HTTP 429 on bursts and HTTP 403 on unauthorized cloud models.
- **`maas-gold-subscription` (`prod-ai-gold`):** Unlocks **20,000 tokens / 1 min** locally **plus 10,000 tokens / 1 min** bursting seamlessly to our external 120B NVIDIA NIM flagship.

> **Bare-Metal Testbed at a Glance:** We adapted Red Hat's AI inference operations workshop (`rhpds/redhat-ai-inference`) onto a single ~$3K bare-metal **Minisforum MS-01** running Single Node OpenShift (SNO) 4.20.43 and supported **RHOAI 3.5.6** on the Extended Update Support (`eus-3.5`) channel. The node runs inside Free ESXi 8 (capped at 8 vCPUs per VM) with 52 GB RAM, direct PCIe passthrough for 1× 8 GB / 50 W NVIDIA RTX A1000, and OpenShift's cloud-agnostic `platform: none` mode (no built-in LoadBalancer controller). *(Post #02 covers hybrid MaaS governance here; [Post #03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel) adds automated model evaluation and concurrency SLAs.)*

![Red Hat OpenShift AI 3.5.6 MaaS Subscriptions view showing Free tier limited to 100 tokens per minute on local llama-32-3b-instruct and Gold tier with 20,000 tokens per minute local plus 10,000 tokens per minute external cloud burst](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/01-maas-governance-hero.png)

_Figure 1: Live Red Hat OpenShift AI 3.5.6 **Subscriptions** view — isolating `sandbox-free` (100 tok/1 min local only) from `prod-ai-gold` (20,000 tok/1 min local + 10,000 tok/1 min external NVIDIA NIM cloud burst) behind one gateway._

> 💡 **Key Takeaway:** Enterprise MaaS decouples internal applications from both local GPU hardware and external cloud vendors, letting platform teams govern token budgets and swap retired cloud models via a 1-line GitOps edit.

---

## 2. Plain-English Architecture: Why Gateway API & What Each Piece Does

Classic OpenShift **`Route`** objects are fantastic for TLS termination and simple host/path forwarding. AI governance, however, needs to inspect JSON request bodies (`{"model": "..."}`), count **streaming LLM tokens** inside response payloads, and inject cluster-side cloud API keys mid-flight — tasks classic Routes were never built to do.

That is why RHOAI 3.5 adopts the Kubernetes **Gateway API** (`Gateway` + `HTTPRoute`) powered by Envoy and Istio. Platform admins own one shared `Gateway` in `openshift-ingress`, while individual models attach via `HTTPRoute`s. On bare-metal `platform: none` (no AWS NLB or MetalLB), a standard OpenShift **`reencrypt` `Route`** *(which decrypts TLS at the router and re-encrypts traffic to the backend Service)* simply serves as the cluster front door into Envoy.

![Hybrid MaaS Governance, EvalHub, and Bare-Metal Inference Architecture on OpenShift 4.20 SNO and RHOAI 3.5.6](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/00-architecture-diagram.png?v=4)

_Figure 2: End-to-end hybrid MaaS architecture on bare-metal OpenShift 4.20.43 SNO — one governed `maas-default-gateway` fronted by an OpenShift `reencrypt` Route enforces Authorino, Limitador, and IPP policies across both local RTX A1000 (3B) and external NVIDIA NIM (120B)._

Each component in our lean 5-module `DataScienceCluster` *(DSC — RHOAI's top-level Custom Resource that toggles platform components)* plays one clear role in a request's journey:

| Component | Plain-English Role | Live Namespace / Footprint |
| :--- | :--- | :--- |
| **`maas-default-gateway`** | Shared Envoy/Istio front door at `https://maas.apps.ai.lab.local`. Every tenant calls this single URL for both local GPUs and cloud-burst models. | `openshift-ingress` (`PROGRAMMED = True`) |
| | | |
| **Authorino** *(Kuadrant / Red Hat Connectivity Link — Gateway API policy operator)* | **The Bouncer.** Validates every Bearer API key (`sk-oai-...`), resolves the tenant's tier (Free vs. Gold), and blocks unauthorized models with **HTTP 403**. | `kuadrant-system` (tuned 25m CPU) |
| | | |
| **Limitador** *(Kuadrant / Red Hat Connectivity Link)* | **The Token Meter.** Reads real prompt and completion token counts from every call and trips **HTTP 429** once a tenant exhausts its per-minute bucket. | `kuadrant-system` (tuned 50m CPU) |
| | | |
| **`TelemetryPolicy`** | **The FinOps Meter.** Labels Prometheus metrics with `cost_center` (`sandbox-free` vs. `prod-ai-gold`), `subscription`, `model`, and `user` for chargeback. | `openshift-ingress` |
| | | |
| **Inference Payload Processing (IPP, `payload-processing`)** | **The Cloud-Burst Translator.** Inspects `"model"` in the JSON body, resolves `ExternalModel` CRDs *(Kubernetes objects registering external cloud LLM endpoints)*, and injects the cluster-side NVIDIA NIM API key on egress. | `openshift-ingress` (`apikey-injection`) |
| | | |
| **PostgreSQL 16** *(backed by LVMS, OpenShift's local NVMe storage operator)* | **Shared Control-Plane DB.** One lean 5 Gi NVMe-backed pod hosts both `maas` (API key hashes, subscriptions) and `evalhub` (Post #03 evaluation jobs). | `redhat-ods-applications` (25m CPU) |

> 💡 **Key Takeaway:** We found it easiest to picture the request flow as a straight pipeline: **Route (front door) -> Gateway (Envoy) -> Authorino (403 check) -> Limitador (429 token meter) -> IPP (cloud key injection) -> Local vLLM or External Cloud API**.

---

## 3. Inspecting Live APIs First: Catching 3.6-ea vs. 3.5.6 Schema Drift

The upstream workshop repository targets early-access **RHOAI 3.6.0-ea.2**, whereas our cluster runs production-supported **RHOAI 3.5.6 (eus-3.5)**. Checking `oc explain` against the live cluster before applying manifests caught five critical API differences immediately:

| Layer | Upstream Workshop (3.6.0-ea.2) | Live RHOAI 3.5.6 (`eus-3.5`) Reality |
| :--- | :--- | :--- |
| **Enable MaaS in DSC v2** | `kserve.modelsAsService` (legacy) | **Deprecated.** Admission validation (Common Expression Language / CEL) blocks enabling it; use **`spec.components.aigateway.modelsAsAService.managementState: Managed`**. |
| | | |
| **LLM Serving CRD** | LLMInferenceService v1alpha1 | **`serving.kserve.io/v1alpha2`**; pass custom vLLM flags via env **`VLLM_ADDITIONAL_ARGS`**. |
| | | |
| **ExternalModel API** | `maas.opendatahub.io/v1alpha1` | Accepted and auto-reconciled into **`inference.opendatahub.io/v1alpha1`** (`ExternalModel` + upstream endpoint/auth CRD `ExternalProvider`) read by `payload-processing`. |
| | | |
| **MaaSModelRef Targets** *(catalog registration CRD)* | Local KServe only in basic labs | `spec.modelRef.kind` accepts **`LLMInferenceService`** and **`ExternalModel`** natively. |
| | | |
| **API Key Expiry UI** | Docs mention 1–365 days | Live RHOAI 3.5.6 UI enforces **1–90 days** (we issued 30-day keys). |

```bash
oc explain datasciencecluster.spec.components.aigateway | head -n 18
oc explain maasmodelref.spec.modelRef | grep -E "enum:|kind|name"
oc api-resources | grep -iE "maas|externalmodel|llminfer"
```

> 💡 **Key Takeaway:** Checking live CRD schemas with `oc explain` took 10 seconds and saved us from chasing silent validation errors across early-access vs. EUS releases.

---

## 4. Surviving Bare-Metal Physics: 8 vCPU Budgets & Bare-Metal Gateways

Enabling OpenShift AI, Kuadrant, MaaS, EvalHub, and MLflow *(the latter two used for automated evaluation tracking in Post #03)* on an 8 vCPU Free ESXi SNO host (7,500m allocatable) immediately pushed CPU requests past 95% and stalled new pods. Staying 100% declarative, we reclaimed over **1.1 vCPU** cleanly:
- Kept our DataScienceCluster v2 (`01-rhoai-dsc.yaml`) lean with only 5 active modules (`aigateway.modelsAsAService`, `dashboard`, `kserve`, `mlflowoperator`, and `trustyai`).
- Tuned idle operator controllers in `00-operators.yaml` (`Subscription.spec.config.resources`) to 25m (+725m reclaimed).
- Patched Limitador to 50m (+200m), consolidated onto one shared `maas-default-gateway` instead of deploying a second workshop gateway (+100m), and set PostgreSQL and MLflow to 25m (+100m).

```bash
KNS=kuadrant-system
L=$(oc get limitador -n "$KNS" -o name | head -n1)
R='{"spec":{"resourceRequirements":{"requests":{"cpu":"50m"}}}}'
[ -n "$L" ] && oc patch "$L" -n "$KNS" --type merge -p "$R"
```

Next came the bare-metal ingress hurdle. On AWS, creating `Gateway/maas-default-gateway` provisions an NLB that writes a hostname into `Service.status.loadBalancer.ingress` — which `maas-api` waits on before `MaaSTenantConfig/default-tenant` flips to `Ready`. On `platform: none`, that Service stays `<pending>` forever. Exposing the gateway via an OpenShift **`reencrypt` `Route`** (`maas.apps.ai.lab.local`, defined in `03-kuadrant-and-gateways.yaml`) and patching that exact hostname into the Service's `status` subresource brought `maas-default-gateway` straight to **`PROGRAMMED = True`** and `{"status":"healthy"}`:

```bash
INS=openshift-ingress; H=maas.apps.ai.lab.local
SVC=svc/maas-default-gateway-data-science-gateway-class
P="{\"status\":{\"loadBalancer\":{\"ingress\":[{\"hostname\":\"$H\"}]}}}"
oc patch "$SVC" -n "$INS" --subresource=status --type=merge -p "$P"
oc get gateway maas-default-gateway -n "$INS"
curl -sk https://maas.apps.ai.lab.local/maas-api/health; echo
```

*(Lab vs. production note: on multi-node bare-metal clusters, deploy MetalLB in L2/BGP mode or an external F5/HAProxy load balancer to populate `status.loadBalancer.ingress` automatically; on this single-IP SNO lab node, pairing a `reencrypt` Route with the status patch avoids requiring a second routable IP pool.)*

---

## 5. Wiring Hybrid Subscriptions & Scoped Tenant API Keys

With the gateway healthy, we deployed both backends in `sr-a2-evalhub-maas` — our local Llama-3.2-3B-Instruct (`v1alpha2`, tuned for 8 GB VRAM with `--dtype=half --max-model-len=2048 --gpu-memory-utilization=0.88 --enforce-eager`, plus `HF_HOME=/tmp/hf_home` so Hugging Face cache writes succeed under OpenShift's default non-root `restricted-v2` Security Context Constraint) plus our external NVIDIA NIM target — and defined two declarative `MaaSSubscription` CRs in `models-as-a-service`:

```yaml
apiVersion: maas.opendatahub.io/v1alpha1
kind: MaaSSubscription
metadata:
  name: maas-gold-subscription
  namespace: models-as-a-service
spec:
  priority: 10
  owner:
    groups: [{ name: maas-gold-users }]
  tokenMetadata:
    costCenter: prod-ai-gold
  modelRefs:
    - name: llama-32-3b-instruct
      namespace: sr-a2-evalhub-maas
      tokenRateLimits: [{ limit: 20000, window: 1m }]
    - name: nvidia-llama-33-70b # stable alias preserved after §6 EOL swap to 120B
      namespace: sr-a2-evalhub-maas
      tokenRateLimits: [{ limit: 10000, window: 1m }]
```

![Red Hat OpenShift AI 3.5.6 MaaS Governance admin dashboard showing maas-free-subscription Ready at priority 0 with 1 model and maas-gold-subscription Ready at priority 10 with 2 models](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/01b-maas-governance-admin.png)

_Figure 3: Admin **MaaS governance** console confirming both `MaaSSubscription` CRs reconciled (`Ready`), with `maas-free-subscription` at priority 0 (1 model) and `maas-gold-subscription` at priority 10 (2 models)._

We then generated two 30-day scoped API keys in **Gen AI studio -> API keys** (stored outside Git with `chmod 600` and never echoed to terminal logs). In enterprise production, we would map OpenShift `Group` memberships via corporate OIDC/SSO (such as Microsoft Entra ID or LDAP) and prefer capability-based aliases (such as `tier-gold-flagship`) over version-bound names so upstream swaps stay clean:

![Red Hat OpenShift AI 3.5.6 API keys dashboard listing active tenant-gold-key and tenant-free-key with 30-day expiration](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/02-maas-api-keys-tiers.png)

_Figure 4: **Gen AI studio -> API keys** listing both active tenant keys (`tenant-gold-key` and `tenant-free-key`) scoped strictly to their subscriptions._

> 💡 **Key Takeaway:** Both `GET /v1/models` discovery and `/v1/chat/completions` routing stay strictly scoped per API key — a Free tenant does not even see the external cloud model in its catalog.

---

## 6. Two Real-World Cloud-Burst Surprises (Secret Filtering & Live Model Retirement)

When we sent our first Gold-tier request toward the external NVIDIA NIM backend, Authorino passed it, Limitador passed it, and `ExternalProvider` reported `Ready` — yet the call failed with:

```text
inference error: Internal - authType 'apikey' credentials not found
HTTP=500
```

Our Secret (`nvidia-nim-api-key`) had the exact `api-key` field and `payload-processing` held cluster-wide RBAC to read Secrets. Reading the upstream controller source (`opendatahub-io/ai-gateway-payload-processing`) uncovered a smart least-privilege design: to avoid caching every Secret in the cluster in RAM, the `apikey-injection` informer watches **only** Secrets carrying one specific label:

```bash
NS=sr-a2-evalhub-maas; S=nvidia-nim-api-key
oc label secret "$S" -n "$NS" inference.llm-d.ai/ipp-managed=true
```

The instant that label landed, `payload-processing` picked up the credential with zero pod restarts — and three seconds later, our live request punched straight out to NVIDIA's cloud API and collided with a **real Day-2 production incident**:

```json
{"status":410,"title":"Gone","detail":"The model 'meta/llama-3.3-70b-instruct' has reached its end of life on 2026-08-26T09:00:00Z and is no longer available."}
```

If 30 internal apps had hardcoded NVIDIA's URL and model ID directly, every one of them would have stayed broken until 30 teams redeployed. Because our clients talked solely to `maas.apps.ai.lab.local`, we queried NVIDIA NIM's live catalog for a **US/non-PRC flagship** — avoiding People's Republic of China weights to satisfy regulated Taiwan and enterprise origin policies — and selected `nvidia/nemotron-3.5-super-vl-120b-a12b` (120B total / 12B active). We updated **one single line** (`spec.targetModel`) in `07-external-nim-and-maas-tiers.yaml` and ran `oc apply`. Four seconds later, traffic returned **HTTP 200 OK** with zero client changes.

> 💡 **Key Takeaway:** Decoupling internal client model aliases (`ExternalModel/metadata.name`) from upstream provider IDs (`spec.targetModel`) turned an unexpected cloud End-of-Life (HTTP 410) into a 4-second declarative fix.

---

## 7. Live Enforcement Proof: 429 Containment, 403 Isolation, & Hybrid 200 Continuity

Running our enforcement suite against `https://maas.apps.ai.lab.local/v1/chat/completions` proved noisy-neighbor containment and uninterrupted Gold-tier hybrid failover side-by-side on the exact same 8 GB node:

![Live terminal proof showing Free tier hitting HTTP 429 after 106 tokens and HTTP 403 on external model while Gold tier succeeds with HTTP 200 on both local 3B and external NVIDIA Nemotron 120B](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/03-maas-429-vs-200-hybrid-proof.png?v=2)

_Figure 5: Live enforcement output — Free tier exhausts its 100 tok/1m bucket on Call #1 (106 tokens), trips **HTTP 429** on Call #2, and receives **HTTP 403** on the external model; one second later on the same GPU, Gold tier receives **HTTP 200** locally **and** bursts cleanly to `nvidia/nemotron-3.5-super-vl-120b-a12b`._

*(Why did Call #1 succeed with 106 tokens under a 100-token cap? Because exact LLM token totals are only known once generation finishes, Limitador debits actual tokens post-response — Call #1's 106 tokens exhaust the 100-token bucket so Call #2 is immediately blocked with HTTP 429.)*

| Test Case (`maas.apps.ai.lab.local`) | Key Tier | Target Model | Expected | Live Result | Enforcer |
| :--- | :--- | :--- | :---: | :---: | :--- |
| **1. Free Call #1 (within quota)** | FREE | Local 3B (RTX A1000) | 200 | **HTTP 200** (106 tok) | Authorino + vLLM |
| | | | | | |
| **2. Free Call #2 (+1s, over 100 tok/1m)** | FREE | Local 3B (RTX A1000) | 429 | **HTTP 429** (Too Many Requests) | **Limitador** |
| | | | | | |
| **3. Free -> Unauthorized Cloud Model** | FREE | External 120B (NIM) | 403 | **HTTP 403** (model not in sub) | **Authorino** |
| | | | | | |
| **4. Forged / Invalid Key** | `BAD` | Any Model | 403 | **HTTP 403** | **Authorino** |
| | | | | | |
| **5. Gold -> Local 3B (+1s after Free 429)** | GOLD | Local 3B (RTX A1000) | 200 | **HTTP 200** (106 tok, uninterrupted) | Isolated 20k/1m bucket |
| | | | | | |
| **6. Gold -> External Cloud Burst (120B)** | GOLD | External 120B (NIM) | 200 | **HTTP 200** (post-410 hot-swap) | **IPP apikey-injection** |

> 💡 **Key Takeaway:** Enforcing quotas and model catalogs at the Envoy edge stopped noisy-neighbor saturation and unauthorized cloud spend before a single extra GPU cycle or cloud cent was burned.

---

## What's Next & Join the Conversation

Our hybrid MaaS gateway now governs every token cleanly — which opens the next critical question before shipping to production: **how do we prove our models are actually accurate on local languages and fast enough under concurrent load?**

In **[Post #03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel)**, we plug EvalHub v1 and MLflow 3.14 straight into this governed gateway, pit our local 3B model (on the 8 GB GPU) against the 40× larger 120B cloud model on Taiwan TMMLU+ law, and push our 50 W RTX A1000 to 520.5 tok/s to find its exact interactive SLA ceiling.

How is your team handling model-level rate limiting and cloud-provider API key rotation today — at the application layer or at an API gateway? Curious to hear what has worked well in production.

**Series Navigation:** **[<- Previous: Post #01 — OpenShift AI 3.5 on an 8 GB GPU](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5)** · *Part 02 (You are here)* · **[Next: Post #03 — EvalHub, Taiwan TMMLU+, & Concurrency SLAs ->](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel)**

### Reproducible Code & Manifests
All modular, zero-`sed`, secret-free YAML manifests (00–07), EvalHub JSON payloads (08–11), and enforcement scripts live in **[`manifests/lab-a2/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a2)**.
