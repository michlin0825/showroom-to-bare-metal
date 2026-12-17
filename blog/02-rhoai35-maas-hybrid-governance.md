---
title: "Governing Hybrid AI on OpenShift AI 3.5: MaaS Token Limits, Gateway API, & Cloud-Burst Failover"
published: true
description: "Multi-tenant MaaS on bare-metal OpenShift AI 3.5.6: Free 429 vs Gold 200 token limits, Local 3B + External NVIDIA NIM 120B behind ONE Gateway, IPP secret label fix, & zero-downtime EOL swap."
tags: openshift, ai, kubernetes, devops
series: "Showroom to Bare Metal"
---

_How I stood up a multi-tenant, hybrid Model-as-a-Service (MaaS) gateway on a single bare-metal `8 GB` RTX A1000 node — enforcing Free (`HTTP 429` / `403`) vs. Gold (`HTTP 200`) token quotas across a local `Llama-3.2-3B` GPU and an external `120B` NVIDIA NIM cloud burst, surviving an undocumented IPP Secret-label trap and a live upstream model EOL (`HTTP 410`) with zero client changes._

---

## 1. The Hook & 30-Second Proof

### The Base Lab & How We Adapted It for Bare Metal
This two-part build is anchored on Red Hat's official AI inference operations workshop, **[`rhpds/redhat-ai-inference`](https://github.com/rhpds/redhat-ai-inference)**. Upstream, the 6-module cloud workshop walks through Red Hat OpenShift AI's full production inference lifecycle on cloud GPUs (`RHOAI 3.6-ea.2`, `gpt-oss-20b`, automatic cloud LoadBalancers):
* **Modules 1, 3 & 4 (_Deploy, Model-as-a-Service & Integrate_):** Serving an LLM with `LLMInferenceService`, enforcing API keys, subscriptions, and token rate limits via **RHCL / Kuadrant**, and routing client apps through a shared MaaS Gateway.
* **Modules 2, 5 & 6 (_Evaluate with EvalHub, Validate & Monitor_):** Benchmarking model accuracy in **`EvalHub` -> `MLflow`** and tracking inference performance & FinOps telemetry.

**How we adapted — and hardened — it for constrained bare metal:**
1. **Stripped the cloud safety net:** Rebuilt the entire stack on a single **Minisforum MS-01** (`OpenShift 4.20.43 SNO`, **`8 vCPU`** Free ESXi 8 cap, `52 GB` RAM, **`1× 8 GB NVIDIA RTX A1000 / 50W`**, **`platform: none`** with zero cloud LB) running supported **`RHOAI 3.5.6 (eus-3.5)`** — swapping `gpt-oss-20b` for `Llama-3.2-3B-Instruct` tuned cleanly for `8 GB` VRAM.
2. **Split into two focused field guides:** **Part 1 (this post)** covers *Governance & Hybrid Cloud Burst* (Modules 1, 3, 4); **[Part 2 (Post #03)](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel)** covers *Quality Evaluation & Concurrency Capacity* (Modules 2, 5, 6).
3. **Extended beyond the workshop:** Added an **`ExternalModel` NVIDIA NIM Cloud Burst (`120B` US flagship)** behind the **exact same** bare-metal MaaS Gateway — proving multi-tier isolation (`Free 429/403` vs. `Gold 200` hybrid) and a live **`HTTP 410` model EOL zero-downtime hot-swap**.

In [Post #01](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5), we proved a single local `8 GB` GPU can serve `Llama-3.2-3B-Instruct` cleanly. But **serving one unauthenticated model is a demo — not an enterprise AI platform.** Real platform teams immediately face four hard governance questions:
1. How do we stop one sandbox developer ("noisy neighbor") from saturating our shared GPU?
2. How do we route **both** sovereign on-prem models (`Local 3B`) **and** external cloud-burst flagships (`NVIDIA NIM 120B`) through **one** OpenAI-compatible gateway URL — without leaking upstream provider API keys to end users?
3. How do we enforce per-tier **token-per-minute** quotas (`HTTP 429`) and model-level access isolation (`HTTP 403`) at the gateway edge?
4. What happens on Day-2 when an upstream cloud model hits End-of-Life (`HTTP 410 Gone`)?

Here is the live RHOAI `3.5.6` multi-tenant, multi-model subscription matrix running on bare metal:

![Red Hat OpenShift AI 3.5.6 MaaS Subscriptions view showing Free tier limited to 100 tokens per minute on local llama-32-3b-instruct and Gold tier with 20,000 tokens per minute local plus 10,000 tokens per minute external cloud burst](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/01-maas-governance-hero.png)

_Figure 1: Live Red Hat OpenShift AI 3.5.6 **`Subscriptions`** view — **`maas-free-subscription`** (`sandbox-free`) is locked to local `llama-32-3b-instruct` at `100 tok/1 min`, while **`maas-gold-subscription`** (`prod-ai-gold`) unlocks `20,000 tok/1 min` locally **plus** `10,000 tok/1 min` cloud burst to our external NVIDIA NIM flagship behind the exact same gateway._

### What You'll Learn in 8 Minutes
* **Plain-English orientation** to OpenShift AI 3.5's new MaaS stack: why Kubernetes **`Gateway` + `HTTPRoute`** replaces classic OpenShift `Route`s for AI traffic, and what `Authorino`, `Limitador`, `TelemetryPolicy`, `IPP payload-processing`, and `PostgreSQL 16` actually do.
* **Shift-left schema drift (`RHOAI 3.6-ea.2` vs. `3.5.6 eus-3.5`):** catching breaking API changes (`aigateway.modelsAsAService`, `LLMInferenceService v1alpha2`, `ExternalModel` auto-migration) before applying a single manifest.
* **Four bare-metal Battle Scars cloud sandboxes hide:**
  1. Surviving the `8 vCPU` (`7.5 vCPU` allocatable) SNO scheduling wall without hacking operator deployments.
  2. Making `maas-default-gateway` turn `PROGRAMMED = True` on `platform: none` (zero cloud LoadBalancer).
  3. **Hall-of-Fame Scar:** Fixing `HTTP 500: authType 'apikey' credentials not found` via IPP's undocumented `inference.llm-d.ai/ipp-managed=true` Secret label.
  4. **Real-World Day-2 Proof:** Zero-downtime hot-swap when `meta/llama-3.3-70b-instruct` returned live **`HTTP 410 Gone`** (EOL) — cutting over to **`nvidia/nemotron-3.5-super-vl-120b-a12b`** with zero client changes.

_(In **[Part 2 — Post #03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel)**, we run `EvalHub v1`, `MLflow 3.14.0`, a Taiwan `TMMLU+` Traditional Chinese `3B vs 120B` showdown, and a 6-point bare-metal concurrency SLA sweep through this exact governed gateway.)_

> 💡 **Key Takeaway:** Enterprise MaaS isn't just an API proxy — it decouples tenants from GPU hardware and cloud vendors so you can enforce token budgets, isolate tiers, and swap EOL cloud models with a 1-line GitOps edit.

---

## 2. Plain-English Architecture: Why Gateway API & What Each Component Does

If you've run OpenShift for years, you know classic **`Route`** (`route.openshift.io/v1`) and `LoadBalancer` Services by heart. So why does RHOAI 3.5 introduce Kubernetes **`Gateway`** + **`HTTPRoute`** (`gateway.networking.k8s.io/v1`)?

* **Classic OpenShift `Route` (L7 HTTP basics):** Great for TLS termination and host/path forwarding to one backend Service — *not* built to inspect JSON bodies (`{"model": "..."}`), call external auth engines, count **LLM streaming tokens** inside response payloads, or inject upstream cloud API keys mid-flight.
* **Kubernetes `Gateway` + `HTTPRoute` (Envoy / Istio data plane):** Separates infrastructure (`Gateway` owned by platform admins in `openshift-ingress`) from routing (`HTTPRoute` auto-created per model in tenant namespaces). Because it runs on Envoy, Red Hat Connectivity Link (**RHCL / Kuadrant**) and RHOAI's **Inference Payload Processor (IPP)** hook directly into every `/v1/chat/completions` request via `ext_authz` and `ext_proc` filters.
* **How bare metal bridges them:** On `platform: none` (no AWS NLB / MetalLB), an OpenShift **`reencrypt` `Route`** (`maas.apps.ai.lab.local`) simply acts as the front door into the `maas-default-gateway` Service!

![Hybrid MaaS Governance, EvalHub, and Bare-Metal Inference Architecture on OpenShift 4.20 SNO and RHOAI 3.5.6](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/00-architecture-diagram.png?v=4)

_Figure 2: End-to-end Lab A2 hybrid architecture on bare-metal OpenShift 4.20.43 SNO — one governed `maas-default-gateway` fronted by an OpenShift `reencrypt` Route enforces `Authorino` + `Limitador` + `IPP` policies across both local `RTX A1000` (`3B`) and external NVIDIA NIM (`120B`)._

Here is what each new component in our lean 5-component `DataScienceCluster` does in plain English:

| Component | Plain-English Role in Lab A2 | Live Namespace / Footprint |
| :--- | :--- | :--- |
| **`maas-default-gateway`** (`Gateway` + `HTTPRoute`) | Shared Envoy/Istio inference front door at `https://maas.apps.ai.lab.local`. Every tenant calls this **one** URL for both local GPUs and cloud-burst models. | `openshift-ingress` (`PROGRAMMED = True`) |
| | | |
| **`Authorino`** (`RHCL / Kuadrant`) | **The Bouncer.** Validates every Bearer API key (`sk-oai-...`), resolves the tenant's subscription tier (`Free` vs `Gold`), and blocks unauthorized models with **`HTTP 403`**. | `kuadrant-system` (tuned `25m` CPU) |
| | | |
| **`Limitador`** (`RHCL / Kuadrant`) | **The Token Meter.** Parses real prompt + completion token counts from every LLM call and trips **`HTTP 429 Too Many Requests`** the instant a tenant exhausts its per-minute bucket. | `kuadrant-system` (tuned `50m` CPU) |
| | | |
| **`TelemetryPolicy`** | **The FinOps Meter.** Labels Prometheus usage metrics with `cost_center` (`sandbox-free` vs `prod-ai-gold`), `subscription`, `model`, and `user` for chargeback. | `openshift-ingress` |
| | | |
| **`IPP payload-processing`** | **The Cloud-Burst Translator.** Reads `"model"` from the JSON body, resolves `ExternalModel` targets, and transparently injects your cluster-side NVIDIA NIM API key on egress. | `openshift-ingress` (`apikey-injection`) |
| | | |
| **`PostgreSQL 16` (LVMS)** | **The Shared Control-Plane DB.** One lean `5 Gi` NVMe-backed PostgreSQL pod holds **two** databases: `maas` (API key hashes, subscriptions, usage state) and `evalhub` (Part 2 eval jobs). | `redhat-ods-applications` (`25m` CPU) |

> 💡 **Key Takeaway:** Think of the request lifecycle as **Route (front door) -> Gateway (Envoy) -> Authorino (who are you? `403`) -> Limitador (how many tokens left? `429`) -> IPP (inject upstream key if external) -> Local vLLM GPU or External Cloud API**.

---

## 3. Shift-Left Before You Apply: Catching `RHOAI 3.6-ea` vs. `3.5.6` Drift

The upstream [`rhpds/redhat-ai-inference`](https://github.com/rhpds/redhat-ai-inference) repository targets early-access **`RHOAI 3.6.0-ea.2`**, whereas production-supported clusters run **`RHOAI 3.5.6 (eus-3.5)`**. Running `oc explain` against the live API server *before* applying a single YAML saved hours of blind debugging:

| Layer | Upstream Workshop (`3.6.0-ea.2`) | Live `RHOAI 3.5.6` (`eus-3.5`) Reality |
| :--- | :--- | :--- |
| **Enable MaaS in DSC v2** | `kserve.modelsAsService` (legacy) | **Deprecated!** One-way CEL blocks enabling it; use **`spec.components.aigateway.modelsAsAService: Managed`**. |
| | | |
| **LLM Serving CRD** | `LLMInferenceService v1alpha1` | **`serving.kserve.io/v1alpha2`**; pass custom vLLM flags via env **`VLLM_ADDITIONAL_ARGS`** (not raw `args:`). |
| | | |
| **ExternalModel API** | `maas.opendatahub.io/v1alpha1` | Still accepted, and auto-reconciles into **`inference.opendatahub.io/v1alpha1`** (`ExternalModel` + `ExternalProvider`) read by `payload-processing`. |
| | | |
| **MaaSModelRef Targets** | Local KServe only in basic labs | `spec.modelRef.kind` officially accepts **`enum: LLMInferenceService, ExternalModel`** — native hybrid catalog! |
| | | |
| **API Key Expiry UI** | Docs mention `1–365 days` | Live RHOAI `3.5.6` UI enforces **`1–90 days`** (we issued `30`-day keys). |

Verify these live schemas on your own cluster in 10 seconds before writing manifests:

```bash
oc explain datasciencecluster.spec.components.aigateway | head -n 18
oc explain maasmodelref.spec.modelRef | grep -E "enum:|kind|name"
oc api-resources | grep -iE "maas|externalmodel|llminfer"
```

> 💡 **Key Takeaway:** Knowing `oc explain` beats memorizing workshop YAML every time — Infrastructure-as-Code is easy, knowing the **exact schema version and controller contract** your cluster runs is gold.

---

## 4. Battle Scars #1 & #2: Bare-Metal `8 vCPU` Survival & `platform: none` Gateway

### Battle Scar #1: The `8 vCPU` (`7.5 vCPU` Allocatable) Single-Node CPU Wall
On a fresh Free ESXi 8 SNO clone (`8 vCPU` total -> **`7500m` / `7.5 vCPU` allocatable** after OpenShift's `500m` system reserve, where `1000m = 1 vCPU`), enabling OpenShift AI + RHCL/Kuadrant + MaaS + EvalHub + MLflow immediately pushes CPU requests past `95%` — causing new pods (`EvalHub`, `vLLM`) to stall in `Pending: Insufficient cpu`.

Instead of hacking operator Deployments (which OLM reverts immediately), we stayed **100% declarative**:
1. **Lean 5-component `DataScienceCluster v2`** ([`01-rhoai-dsc.yaml`](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/manifests/lab-a2/01-rhoai-dsc.yaml)): `aigateway.modelsAsAService`, `dashboard`, `kserve`, `mlflowoperator`, and `trustyai` (`mcpGuardrailsMode: false`) = `Managed`; everything else `Removed`.
2. **Official OLM `Subscription.spec.config.resources`** ([`00-operators.yaml`](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/manifests/lab-a2/00-operators.yaml)): pinned idle operator controllers (`rhods-operator`, `leader-worker-set`, `rhcl-operator`, `authorino-operator`, `limitador-operator`, `gpu-operator-certified`) to `25m–50m` CPU requests (**reclaimed `+725m`** cleanly!).
3. **Official `Limitador` CR tuning + Single-Gateway discipline:** Patched `Limitador.spec.resourceRequirements.requests.cpu: 50m` (`+200m`), dropped a redundant second `openshift-ai-inference` Gateway (`+100m`, since all models route via `maas-default-gateway`), and tuned PostgreSQL/MLflow to `25m` (`+100m`).

```bash
# Declarative Limitador CPU tuning (reclaims +200m on 8-vCPU SNO):
KNS=kuadrant-system
L=$(oc get limitador -n "$KNS" -o name | head -n1)
R='{"spec":{"resourceRequirements":{"requests":{"cpu":"50m"}}}}'
[ -n "$L" ] && oc patch "$L" -n "$KNS" --type merge -p "$R"
```

### Battle Scar #2: Making `maas-default-gateway` Turn `PROGRAMMED = True` Without a Cloud LB
On AWS, creating `Gateway/maas-default-gateway` triggers an AWS NLB that writes a hostname into `Service.status.loadBalancer.ingress` — which `maas-api` **requires** before `MaaSTenantConfig/default-tenant` will flip from `GatewayNotReady` to `Ready`.

On bare-metal `platform: none`, that `LoadBalancer` Service stays `<pending>` forever. The clean, repeatable bare-metal fix (codified in [`03-kuadrant-and-gateways.yaml`](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/manifests/lab-a2/03-kuadrant-and-gateways.yaml)):
1. Expose the gateway Service via a standard OpenShift **`reencrypt` `Route`** at `maas.apps.ai.lab.local` (using OpenShift's automatic `service.beta.openshift.io/serving-cert-secret-name` TLS cert).
2. Patch the Service's **`status` subresource** with that exact Route hostname so `Gateway` and `MaaSTenantConfig` reconcile cleanly:

```bash
INS=openshift-ingress; H=maas.apps.ai.lab.local
SVC=svc/maas-default-gateway-data-science-gateway-class
P="{\"status\":{\"loadBalancer\":{\"ingress\":[{\"hostname\":\"$H\"}]}}}"
oc patch "$SVC" -n "$INS" --subresource=status --type=merge -p "$P"
oc get gateway maas-default-gateway -n "$INS"
curl -sk https://maas.apps.ai.lab.local/maas-api/health; echo
# Expected: PROGRAMMED = True  |  {"status":"healthy"}
```

> 💡 **Key Takeaway:** On bare-metal `platform: none`, `maas-api` doesn't need an external hardware load balancer — it just needs an OpenShift `reencrypt` Route plus a 1-line `--subresource=status` hostname injection on the Gateway Service.

---

## 5. Building the Hybrid Multi-Tier MaaS Stack (Local `3B` + External NVIDIA NIM)

With the gateway healthy, we deployed **both** inference backends into project `sr-a2-evalhub-maas` and wired two declarative MaaS tiers in `models-as-a-service`:
* **Local Sovereign Backend ([`06-sr-a2-project-and-llama32.yaml`](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/manifests/lab-a2/06-sr-a2-project-and-llama32.yaml)):** `LLMInferenceService/llama-32-3b-instruct` (`v1alpha2`) running `vLLM` from our OCI ModelCar on `1× NVIDIA RTX A1000 (8 GB)` with `VLLM_ADDITIONAL_ARGS="--dtype=half --max-model-len=2048 --gpu-memory-utilization=0.88 --enforce-eager"` and `HF_HOME=/tmp/hf_home` (preserving strict `restricted-v2` SCC!).
* **External Cloud-Burst Backend + Two Governance Tiers ([`07-external-nim-and-maas-tiers.yaml`](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/manifests/lab-a2/07-external-nim-and-maas-tiers.yaml)):**
  * **`maas-free-subscription`** (`priority: 0`, `system:authenticated:oauth`, `costCenter: sandbox-free`): Local `3B` ONLY, capped at **`100 tokens / 1 minute`**.
  * **`maas-gold-subscription`** (`priority: 10`, `Group/maas-gold-users`, `costCenter: prod-ai-gold`): Local `3B` (`20,000 tok/1m`) **+** External `nvidia-llama-33-70b` (`10,000 tok/1m`).

Here is the exact declarative `MaaSSubscription` spec that `maas-controller` automatically compiles into Kuadrant `TokenRateLimitPolicy` rules enforced by Limitador:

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
    - name: nvidia-llama-33-70b
      namespace: sr-a2-evalhub-maas
      tokenRateLimits: [{ limit: 10000, window: 1m }]
```

![Red Hat OpenShift AI 3.5.6 MaaS Governance admin dashboard showing maas-free-subscription Ready at priority 0 with 1 model and maas-gold-subscription Ready at priority 10 with 2 models](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/01b-maas-governance-admin.png)

_Figure 3: Admin **`MaaS governance`** console confirming both `MaaSSubscription` CRs reconciled cleanly (`Ready`), with `maas-free-subscription` at priority `0` (`1` model) and `maas-gold-subscription` at priority `10` (`2` models)._

We then issued two scoped API keys in **Gen AI studio -> API keys** (`30`-day expiration, stored locally outside Git with `chmod 600` and **never echoed** to terminal output):

![Red Hat OpenShift AI 3.5.6 API keys dashboard listing active tenant-gold-key and tenant-free-key with 30-day expiration](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/02-maas-api-keys-tiers.png)

_Figure 4: **`Gen AI studio -> API keys`** showing both active tenant keys (`tenant-gold-key` and `tenant-free-key`) scoped strictly to their subscriptions with 30-day expiration — raw key values are shown once on creation and never exposed again._

> 💡 **Key Takeaway:** Both `GET /v1/models` discovery and `/v1/chat/completions` routing are strictly scoped per API key — a Free tenant doesn't even **see** the External Cloud model in their catalog, let alone burn your cloud budget.

---

## 6. Battle Scars #3 & #4: The Undocumented IPP Secret Label & Live `HTTP 410` Model EOL

### Battle Scar #3 (Hall of Fame): `HTTP 500: authType 'apikey' credentials not found`
When I first tested our Gold key against the External NVIDIA NIM model, `Authorino` authorized the request, `Limitador` passed it, and `ExternalProvider` showed `Phase: Ready` — **yet `curl` failed with:**

```text
inference error: Internal - authType 'apikey' credentials not found
HTTP=500
```

Inspecting `Secret/nvidia-nim-api-key` proved the `api-key` data key existed (`70` bytes). Inspecting `ClusterRole/payload-processing-reader` proved the pod had `get/list/watch` on `secrets`. So why couldn't `payload-processing` see our Secret?

Auditing the upstream controller source (`opendatahub-io/ai-gateway-payload-processing`, `pkg/plugins/apikey-injection/reconciler.go`) revealed a **deliberate least-privilege security gate**: to prevent the Inference Payload Processor from caching every Kubernetes Secret cluster-wide in RAM, its informer filters **exclusively** for Secrets carrying one exact label:

```bash
# Required by payload-processing apikey-injection Secret informer:
NS=sr-a2-evalhub-maas; S=nvidia-nim-api-key
oc label secret "$S" -n "$NS" inference.llm-d.ai/ipp-managed=true
```

The very second that label landed, `payload-processing` cached the credential and injected our upstream NVIDIA API key automatically — no pod restart required!

### Battle Scar #4 (Real-World Day-2 Proof): Live Upstream `HTTP 410 Gone` -> Zero-Downtime Hot-Swap
Three seconds after fixing Scar #3, our request punched cleanly through `maas-default-gateway` -> `payload-processing` -> `integrate.api.nvidia.com`... and hit a **real-world production incident**:

```json
{"status":410,"title":"Gone","detail":"The model 'meta/llama-3.3-70b-instruct' has reached its end of life on 2026-08-26T09:00:00Z and is no longer available."}
```

In a naive architecture where 30 internal apps hardcode `integrate.api.nvidia.com` and `meta/llama-3.3-70b-instruct`, every app breaks until 30 teams redeploy.

With RHOAI MaaS `ExternalModel`, I queried NVIDIA NIM's live catalog for a **US/non-PRC flagship** (`nvidia/nemotron-3.5-super-vl-120b-a12b` — `120B` total / `12B` active params, avoiding cross-strait procurement restrictions common in Taiwan regulated sectors), edited **one line** (`spec.targetModel`) in [`07-external-nim-and-maas-tiers.yaml`](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/manifests/lab-a2/07-external-nim-and-maas-tiers.yaml), and ran `oc apply`. **Four seconds later: `HTTP 200 OK` — with zero changes to client URLs, tenant API keys, or the MaaS model alias!**

> 💡 **Key Takeaway:** Reading controller behavior and official docs beats guessing every time — and decoupling client model aliases (`ExternalModel/metadata.name`) from upstream provider IDs (`spec.targetModel`) turns an upstream cloud EOL into a 5-second GitOps commit.

---

## 7. Live Proof Matrix: `429` Containment, `403` Isolation, & Hybrid `200` Continuity

Here is the complete, side-by-side live enforcement run against `https://maas.apps.ai.lab.local/v1/chat/completions` — proving **both** noisy-neighbor containment and uninterrupted Gold-tier hybrid failover on the exact same `8 GB` bare-metal node:

![Live terminal proof showing Free tier hitting HTTP 429 after 106 tokens and HTTP 403 on external model while Gold tier succeeds with HTTP 200 on both local 3B and external NVIDIA Nemotron 120B](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/03-maas-429-vs-200-hybrid-proof.png?v=2)

_Figure 5: Real live terminal run of [`demo-maas-enforcement.sh`](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/manifests/lab-a2/demo-maas-enforcement.sh) — Free tier exhausts its `100 tok/1m` bucket on Call #1 (`106` tokens), trips **`HTTP 429`** on Call #2, and gets **`HTTP 403`** on the external model; 1 second later on the **same GPU**, Gold tier gets **`HTTP 200`** locally **and** bursts cleanly to `nvidia/nemotron-3.5-super-120b-a12b`._

| Test Case (Single Endpoint: `maas.apps.ai.lab.local`) | Key Tier | Target Model | Expected | Live Result | Enforcer |
| :--- | :--- | :--- | :---: | :---: | :--- |
| **1. Free Call #1 (within quota)** | `FREE` | Local `3B` (`RTX A1000`) | `200` | **`HTTP 200`** (`106` tok) | `Authorino` + `vLLM` |
| | | | | | |
| **2. Free Call #2 (`+1s`, over `100 tok/1m`)** | `FREE` | Local `3B` (`RTX A1000`) | `429` | **`HTTP 429`** (`Too Many Requests`) | **`Limitador`** |
| | | | | | |
| **3. Free -> Unauthorized Cloud Model** | `FREE` | External `120B` (NIM) | `403` | **`HTTP 403`** (model not in sub) | **`Authorino`** |
| | | | | | |
| **4. Forged / Invalid Key** | `BAD` | Any Model | `403` | **`HTTP 403`** | **`Authorino`** |
| | | | | | |
| **5. Gold -> Local `3B` (`+1s` after Free `429`)** | `GOLD` | Local `3B` (`RTX A1000`) | `200` | **`HTTP 200`** (`106` tok, uninterrupted!) | Isolated `20k/1m` bucket |
| | | | | | |
| **6. Gold -> External Cloud Burst (`120B`)** | `GOLD` | External `120B` (NIM) | `200` | **`HTTP 200`** (post-`410` hot-swap!) | **`IPP apikey-injection`** |

> 💡 **Key Takeaway:** Noisy-neighbor saturation and shadow-AI cloud spend are eliminated **at the Envoy edge** — Free callers get `429`/`403` before burning a single GPU cycle or external API cent.

---

## 8. Cheat Sheet & Next in the Series

### Copy-Paste Lab A2 Governance Cheat Sheet
All declarative, zero-`sed`, secret-free manifests live in **[`manifests/lab-a2/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a2)**:

```bash
# 1. Verify MaaS gateway, tenant config, subscriptions, & hybrid models:
oc get gateway maas-default-gateway -n openshift-ingress
oc get maastenantconfig,maassubscription -n models-as-a-service
oc get llminferenceservice,externalmodel,maasmodelref -n sr-a2-evalhub-maas

# 2. Label external provider Secret (REQUIRED by IPP apikey-injection):
NS=sr-a2-evalhub-maas; S=nvidia-nim-api-key
oc label secret "$S" -n "$NS" inference.llm-d.ai/ipp-managed=true

# 3. Verify scoped catalog per key (zero key echo):
set -a; source ~/homelab/ai/maas-keys.env; set +a
U=https://maas.apps.ai.lab.local/v1/models
curl -sk -H "Authorization: Bearer $FREE_KEY" "$U" | jq '.data[].id'
curl -sk -H "Authorization: Bearer $GOLD_KEY" "$U" | jq '.data[].id'
```

### Next in the Series: Lab A2 · Part 2 (Post #03)
Now that our hybrid MaaS gateway governs every token cleanly, **how do we prove our models are actually accurate _and_ fast enough for production before shipping them?**

In **[Post #03 (`Proving AI Readiness on an 8 GB GPU: EvalHub, Taiwan TMMLU+ (3B vs 120B), & Bare-Metal Concurrency SLAs`)](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel)**, we wire **`EvalHub v1`** + **`MLflow 3.14.0`** directly into this governed gateway, hit two surprise evaluation battle scars (bare-metal Two-CA `HTTP 502` and HuggingFace `datasets >= 4.0` banning `tmmluplus.py`), prove why **even a 40× larger `120B` US model jumps to `70%` yet still misses `30%` of hyper-local Taiwan Administrative Law (`zh-TW`)**, and push our `50W` RTX A1000 to **`520.5 tok/s` (`19.1×`)** to map the exact `C = 16` SLA knee and `1 -> 8 -> 16 GPU` enterprise scaling blueprint!

*Full modular manifests (`00`–`11`) and enforcement scripts for Lab A2 are open-sourced on GitHub: **[`showroom-to-bare-metal/manifests/lab-a2/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a2)**.*
