---
title: "Governing Hybrid AI on OpenShift AI 3.5: MaaS Token Limits, Gateway API, & Cloud-Burst Routing"
published: true
description: "Multi-tenant Model-as-a-Service (MaaS) on on-prem OpenShift AI 3.5.6: Free 429/403 containment vs. isolated Gold 200 tiers, Local 3B + External NVIDIA NIM 120B behind one Gateway, IPP secret label fix, & 4-second EOL control-plane swap."
tags: openshift, ai, kubernetes, devops
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/02-cover.png?v=2
---

Serving one unauthenticated model on a local GPU is a fine demo, not an enterprise AI platform. The moment multiple teams share a cluster, platform engineers have to stop noisy-neighbor saturation, cap token spend per tier, and prevent vendor model retirements from breaking internal apps.

In this walkthrough, we built a multi-tenant, hybrid **Model-as-a-Service (MaaS)** gateway on bare-metal **Red Hat OpenShift AI (RHOAI) 3.5.6** serving a local 3B model and an external 120B cloud model behind one governed endpoint. Across live adversarial tests, we enforced a 100 token-per-minute Free cap (HTTP 429/403) alongside uninterrupted Gold routing, and turned a live cloud model retirement into a **4-second** declarative control-plane swap with zero pod restarts or client URL/credential changes.

*(Part 02 of our ["Showroom to Bare Metal"](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) series — written to stand completely on its own.)*

---

## 1. From Single-Model Demo to Multi-Tenant Hybrid Governance

Handing every application team direct GPU URLs and cloud-provider API keys works in a hackathon and collapses during the first week of enterprise rollout. One runaway script saturates shared GPU capacity for every other department, unmanaged external keys turn into surprise cloud bills, and a vendor retiring a model ID forces dozens of internal apps to redeploy at once.

Real enterprise AI estates rarely run on a single model size either. Teams want fast, zero-egress local GPUs for routine queries and sensitive internal data, paired with selective bursts to frontier cloud models when complex reasoning justifies the external spend — all behind **one** internal OpenAI-compatible API so developers never hardcode vendor URLs or hold raw provider credentials.

To validate that hybrid control plane end-to-end on bare metal, we placed a local **Llama-3.2-3B-Instruct** model and an external **120B NVIDIA NIM** *(NVIDIA Inference Microservices)* cloud model behind the **exact same** RHOAI 3.5.6 MaaS Gateway, governed by two contrasting tenant tiers:

- **Free Sandbox Tier:** Restricted strictly to our local 3B GPU at **100 tokens per minute** — tripping HTTP 429 on bursts and HTTP 403 on unauthorized external cloud models.
- **Gold Production Tier:** Granted **20,000 tokens per minute** on the local GPU **plus 10,000 tokens per minute** bursting cleanly to our external 120B cloud backend.

> **Bare-Metal Testbed at a Glance**
> - **Hardware & Platform:** A single ~$3K **Minisforum MS-01** running Single-Node OpenShift (SNO) 4.20.43 and supported **RHOAI 3.5.6** on the Extended Update Support (`eus-3.5`) channel inside Free ESXi 8 (8 vCPU cap, 52 GB RAM, 1× 8 GB / 50 W NVIDIA RTX A1000 via PCIe passthrough, `platform: none` bare-metal install with no cloud load-balancer integration).
> - **Lab vs. Production Scope:** Adapted from Red Hat's AI inference operations workshop (`rhpds/redhat-ai-inference`), this single-node host serves strictly as a compact testbed to prove MaaS governance and finite-VRAM discipline; enterprise deployments drop the exact same gateway manifests in front of multi-node L40S, H100, H200, or B200 GPU pools.
> - **Series Scope:** This post focuses on multi-tenant MaaS governance and hybrid cloud-burst routing; [Post #03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel) layers automated model evaluation and concurrency SLA benchmarking on top of this exact gateway.

Here is the finished governance state inside the RHOAI 3.5.6 console that we are about to assemble and stress-test:

![Red Hat OpenShift AI 3.5.6 MaaS Subscriptions view showing Free tier limited to 100 tokens per minute on local llama-32-3b-instruct and Gold tier with 20,000 tokens per minute local plus 10,000 tokens per minute external cloud burst](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/01-maas-governance-hero.png)

_Figure 1: Target end-state in Red Hat OpenShift AI 3.5.6 **Subscriptions** — isolating the Free Sandbox tier (100 tok/1m local only) from the Gold Production tier (20,000 tok/1m local + 10,000 tok/1m external NVIDIA NIM cloud burst) behind one governed gateway._

> **Key Takeaway:** Enterprise MaaS decouples internal applications from both local GPU hardware and external cloud vendors, giving platform teams one control plane for tenant isolation, token budgets, and upstream model lifecycle changes.

Enforcing token accounting and mid-flight cloud-key injection at a single choke point asks far more than traditional HTTP ingress was designed to handle — which is why OpenShift AI 3.5 shifts its inference edge to Kubernetes Gateway API.

---

## 2. Plain-English Architecture: Why Gateway API & How a Request Travels

Classic OpenShift `Route` objects excel at TLS termination and host/path forwarding. AI governance, however, has to inspect JSON request bodies (`{"model": "..."}`), count **streaming LLM tokens** inside response payloads, and inject cluster-owned external API keys on egress — tasks classic L7 routes were never built to perform.

That is why RHOAI 3.5 adopts the Kubernetes **Gateway API** (`Gateway` + `HTTPRoute`) backed by Envoy and Istio. That split solves an organizational headache as well as a technical one: platform and security teams own **one** shared `Gateway` in `openshift-ingress` where authentication, rate limits, and telemetry live, while ML teams onboard or retire individual models via `HTTPRoute`s without touching cluster-wide ingress rules.

On bare metal without a cloud load balancer, a standard OpenShift `Route` simply serves as the cluster front door forwarding traffic into Envoy (we unpack the exact bare-metal ingress wiring in Section 4).

![Hybrid MaaS Governance, EvalHub, and Bare-Metal Inference Architecture on OpenShift 4.20 SNO and RHOAI 3.5.6](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/00-architecture-diagram.png?v=5)

_Figure 2: End-to-end hybrid MaaS architecture on bare-metal OpenShift 4.20.43 SNO — one governed `maas-default-gateway` fronted by an OpenShift `reencrypt` Route enforces Authorino, Limitador, and Inference Payload Processing (IPP) policies across both local RTX A1000 (3B) and external NVIDIA NIM (120B)._

Before looking at individual Kubernetes objects, it helps to trace **one single API request** straight through the pipeline from left to right:

**Client App -> OpenShift Route (cluster front door) -> Envoy Gateway (`maas-default-gateway`) -> Authorino (identity & model-access bouncer) -> Limitador (per-tier token meter) -> IPP (cloud-burst translator & key injector) -> Local vLLM or External Cloud API.**

With that journey in mind, every moving part in the control plane maps cleanly to one job:

| Control-Plane Component | Plain-English Role in the Pipeline | Namespace |
| :--- | :--- | :--- |
| **`maas-default-gateway`** | Shared Envoy/Istio front door at `https://maas.apps.ai.lab.local`. Every tenant calls this single URL for both local GPUs and cloud-burst models. | `openshift-ingress` |
| **Authorino** *(Kuadrant / Red Hat Connectivity Link)* | **The Bouncer.** Validates every Bearer API key (`sk-oai-...`), resolves the caller's subscription tier (Free vs. Gold), and rejects invalid keys or unauthorized models with **HTTP 403**. | `kuadrant-system` |
| **Limitador** *(Kuadrant)* | **The Token Meter.** Reads actual prompt and completion token totals from every inference call and blocks over-quota bursts with **HTTP 429**. | `kuadrant-system` |
| **Inference Payload Processing (IPP, `payload-processing`)** | **The Cloud-Burst Translator.** Inspects `"model"` in the JSON body, resolves external model registrations (`ExternalModel` CRDs), and injects the cluster-side NVIDIA NIM API key on outbound requests. | `openshift-ingress` |
| **`TelemetryPolicy`** | **The FinOps Meter.** Attaches `cost_center`, `subscription`, `model`, and `user` labels to Prometheus gateway metrics so finance teams can wire downstream chargeback dashboards *(configured alongside the gateway; dashboarding sits outside this enforcement sweep)*. | `openshift-ingress` |
| **PostgreSQL 16** *(on OpenShift Logical Volume Manager Storage, LVMS)* | **Shared Control-Plane DB.** One lightweight 5 Gi NVMe-backed database stores MaaS API key hashes and subscription state (and later hosts Post #03's evaluation job metadata). | `redhat-ods-applications` |

> **Key Takeaway:** Keeping every policy in one linear Envoy pipeline means internal apps only ever learn one URL and one Bearer token — regardless of whether their prompt runs on a local GPU or bursts to an external cloud model.

With the architecture clear, we were ready to translate it into YAML — and immediately hit a trap every enterprise platform team encounters when adapting fast-moving upstream AI examples onto a supported release.

---

## 3. Inspecting Live Schemas First: Avoiding Upstream vs. EUS Drift

In fast-moving Kubernetes AI ecosystems — OpenShift AI, KServe, and Gateway API — vendor workshops and GitHub quickstarts frequently track early-access builds (3.6.0-ea.2), while regulated enterprises standardize on supported Extended Update Support channels (**RHOAI 3.5.6 `eus-3.5`**). Blindly running `oc apply` against upstream manifests produces silent field drops or cryptic admission rejections.

Running a 10-second `oc explain` pass against the live cluster before authoring a single manifest surfaced **four genuine schema differences** up front:

| Governance Layer | Upstream Workshop (3.6.0-ea.2) | Live RHOAI 3.5.6 (`eus-3.5`) Reality | Why It Matters |
| :--- | :--- | :--- | :--- |
| **Enable MaaS in `DataScienceCluster`** | `kserve.modelsAsService` (legacy field) | **Deprecated.** Kubernetes admission validation blocks enabling it; use **`spec.components.aigateway.modelsAsAService.managementState: Managed`**. | Prevents immediate admission failure when activating the MaaS control plane. |
| **Local Model Serving CRD** | `LLMInferenceService` `v1alpha1` | **`serving.kserve.io/v1alpha2`**; custom vLLM tuning flags pass via env **`VLLM_ADDITIONAL_ARGS`**. | Ensures local GPU flags (`--max-model-len`, `--enforce-eager`) actually reach vLLM instead of being ignored. |
| **External Cloud Model Registration** | `maas.opendatahub.io/v1alpha1` | Accepted and auto-reconciled into **`inference.opendatahub.io/v1alpha1`** (`ExternalModel` + `ExternalProvider`) read by `payload-processing`. | Explains why debugging cloud-burst routing requires inspecting `ExternalProvider` status alongside `ExternalModel`. |
| **Catalog Binding (`MaaSModelRef`)** | Local KServe only in basic labs | `spec.modelRef.kind` natively accepts both **`LLMInferenceService`** (local) and **`ExternalModel`** (cloud). | Proves one unified catalog can govern local and external models under identical token policies. |

A single schema probe confirms the active `aigateway` block and valid `MaaSModelRef` kinds directly from the cluster's OpenAPI definitions:

```bash
oc explain datasciencecluster.spec.components.aigateway | head -n 18
oc explain maasmodelref.spec.modelRef | grep -E "enum:|kind|name"
```

That quick check showed `modelsAsAService` sitting cleanly under `aigateway` (not `kserve`) and confirmed `ExternalModel` as a first-class `MaaSModelRef` enum target.

> **Key Takeaway:** Treating `oc explain` on the target cluster as Step 0 eliminates hours of guesswork whenever upstream quickstarts outpace enterprise EUS channels.

With the live 3.5.6 schemas confirmed, we applied the control plane — and immediately ran into the two realities that separate a cloud sandbox from bare-metal infrastructure: tight single-node CPU budgets and missing cloud load balancers.

---

## 4. Surviving Bare-Metal Physics: Right-Sizing the Control Plane & Bare-Metal Ingress

Deploying OpenShift AI, Kuadrant, MaaS, and PostgreSQL onto our 8 vCPU Free ESXi lab host (7,500m allocatable CPU) immediately pushed cluster CPU requests past 95% and left new pods stuck Pending. Resolving that taught us to keep a strict boundary between **real production practices** and **single-node lab survival tweaks**:

- **Production Practices (Any Cluster):** We keep the `DataScienceCluster` lean — enabling **only** the 5 modules required for our Lab A2 stack (`aigateway.modelsAsAService`, `dashboard`, `kserve`, plus `mlflowoperator` and `trustyai` for Post #03's evaluation layer) while leaving unused components Removed — and consolidate onto **one shared `maas-default-gateway`** rather than spinning up redundant gateways per team. Both shrink attack surface and control-plane overhead cleanly.
- **8 vCPU Lab-Only Survival Tweaks (Not for Production):** On this constrained 8 vCPU single-node box only, we lowered idle operator controller requests (`Subscription.spec.config.resources`) and PostgreSQL/MLflow requests to 25m and patched Limitador's CPU request down to 50m so all pods could schedule cleanly alongside vLLM — reclaiming over **1.1 vCPU** total. In multi-node production, we keep Red Hat's default HA resource requests intact so Authorino and Limitador never throttle under peak inference traffic.

Next came the bare-metal ingress hurdle — a classic gap between public cloud and on-premises OpenShift. On AWS, creating `Gateway/maas-default-gateway` triggers a cloud controller that provisions a Network Load Balancer (NLB) and writes the NLB's DNS address back into the gateway Service (`status.loadBalancer.ingress`). OpenShift AI's MaaS control plane (`maas-api`) watches that field as its readiness signal and waits until an external address appears before bringing the default tenant online.

On bare-metal OpenShift (`platform: none`), there is no cloud load balancer controller to populate that address. Unlike [Post #01](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5)'s standalone `ClusterIP` llm-d Gateway fronted by a `passthrough` Route, `maas-default-gateway` (declared with `opendatahub.io/managed: "false"` in `03-kuadrant-and-gateways.yaml`) intentionally keeps `type: LoadBalancer` so `status.loadBalancer.ingress` can propagate the external `maas.apps.ai.lab.local` hostname into `gateway.status.addresses` — the readiness address `maas-api` expects.

In multi-node on-premises production, teams deploy **MetalLB** (L2/BGP) or an external **F5 / HAProxy** load balancer to allocate a VIP and fill in `status.loadBalancer.ingress` automatically. Without one, the Envoy gateway Service (`maas-default-gateway-data-science-gateway-class`, auto-named from the Gateway and its GatewayClass) sits at `<pending>` indefinitely even though the gateway pod itself is healthy.

Because our single-node lab runs on one host IP rather than a separate MetalLB VIP pool, we bridged that gap cleanly in two steps. First, we fronted the gateway with an HTTPS **`reencrypt` `Route`** (`maas.apps.ai.lab.local`, chosen over `passthrough` so OpenShift's router terminates external TLS and re-encrypts upstream to Envoy's internal `maas-gw-service-tls` listener). Second, we patched that exact Route hostname into the Service's `status` subresource — prompting the Gateway API controller (`data-science-gateway-class`) to populate `gateway.status.addresses` and flip `maas-default-gateway` to **`PROGRAMMED = True`**, after which `maas-api` immediately reports `{"status":"healthy"}`:

```bash
INS=openshift-ingress; H=maas.apps.ai.lab.local
SVC=svc/maas-default-gateway-data-science-gateway-class
P="{\"status\":{\"loadBalancer\":{\"ingress\":[{\"hostname\":\"$H\"}]}}}"
oc patch "$SVC" -n "$INS" --subresource=status --type=merge -p "$P"
oc get gateway maas-default-gateway -n "$INS"
curl -sk https://maas.apps.ai.lab.local/maas-api/health; echo
```

*(Lab-vs.-production disclosure: manually patching a Service's `status` subresource is strictly a single-IP SNO lab shim — Kubernetes can clear synthetic status entries if the Service is recreated. In production on-premises clusters, MetalLB or an external F5/HAProxy controller owns `status.loadBalancer.ingress` declaratively.)*

> **Key Takeaway:** On bare-metal OpenShift (`platform: none`), Gateway API pods can be completely healthy while `maas-api` waits indefinitely for `status.loadBalancer.ingress` — production clusters resolve this declaratively with MetalLB or F5/HAProxy, while a single-IP lab pairs a `reencrypt` Route with the status shim.

With `maas-default-gateway` green and returning `{"status":"healthy"}`, we were ready to register both our local and cloud models and wire up multi-tenant governance tiers.

---

## 5. Wiring Hybrid Subscriptions & Scoped Tenant API Keys

Before touching subscription YAML, it helps to see how OpenShift AI connects four clean building blocks to enforce multi-tenant governance:

1. **Identity (`Group`):** OpenShift `Group` memberships define who belongs to which tier (`system:authenticated:oauth` for OAuth Free Sandbox users vs. `maas-gold-users` for Gold Production).
2. **Catalog Registration (`MaaSModelRef`):** Registers each backend — whether a local `LLMInferenceService` or a cloud `ExternalModel` — as a governable model inside the shared MaaS catalog.
3. **Token Quotas & Tie-Breaking (`MaaSSubscription`):** Binds a group to its allowed models, sets per-minute token buckets, attaches a FinOps `costCenter`, and assigns a numeric **`priority`** so when a user belongs to multiple groups, the highest-priority subscription wins for default selection (`priority: 10` Gold beats `priority: 0` Free).
4. **Access Allowlist (`MaaSAuthPolicy`):** Pairs alongside each `MaaSSubscription` in `models-as-a-service` to authorize which groups may call which models (enforcing HTTP 403 on unauthorized targets).

In our tenant namespace `sr-a2-evalhub-maas`, we deployed local `v1alpha2` Llama-3.2-3B-Instruct right-sized for the 8 GB lab GPU (`--dtype=half --max-model-len=2048 --gpu-memory-utilization=0.88 --enforce-eager`, with `HF_HOME=/tmp/hf_home` under OpenShift's strict non-root `restricted-v2` Security Context Constraint) alongside our external NVIDIA NIM `ExternalModel`. We then bound both backends under declarative `MaaSSubscription` and `MaaSAuthPolicy` resources in `models-as-a-service`:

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

*(Notice we initially named the external alias `nvidia-llama-33-70b` after the workshop's original target model — an alias choice that paid off unexpectedly during our Day-2 incident in Section 6. In enterprise production, we recommend capability-based aliases like `tier-gold-flagship` so the catalog name stays timeless across vendor upgrades.)*

Opening the admin **MaaS governance** dashboard confirmed both subscriptions and authorization policies reconciled to Ready, with Free at priority 0 (1 local model) and Gold at priority 10 (2 hybrid models):

![Red Hat OpenShift AI 3.5.6 MaaS Governance admin dashboard showing maas-free-subscription Ready at priority 0 with 1 model and maas-gold-subscription Ready at priority 10 with 2 models](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/01b-maas-governance-admin.png)

_Figure 3: Admin **MaaS governance** console confirming both `MaaSSubscription` CRs reconciled (Ready), with `maas-free-subscription` at priority 0 (1 model) and `maas-gold-subscription` at priority 10 (2 models)._

Next, we minted two scoped tenant API keys inside **Gen AI studio -> API keys** (while upstream docs mention 1–365 day expirations, live RHOAI 3.5.6 enforces **1–90 days**, so we issued 30-day keys). When creating a key in the UI, a user chooses from the subscriptions their OpenShift group memberships entitle them to, while `priority` governs default resolution.

In this single-admin lab, `admin` belonged to both groups so we could mint separate Free and Gold test keys (`tenant-free-key` and `tenant-gold-key`) side by side; in enterprise production, corporate OIDC/SSO groups (Microsoft Entra ID or LDAP) isolate each team strictly to its assigned tier. Once minted, Authorino scopes both `GET /v1/models` catalog discovery and `/v1/chat/completions` inference strictly to that key's subscription allowlist — a Free-tier caller does not even see the external cloud model in its catalog.

![Red Hat OpenShift AI 3.5.6 API keys dashboard listing active tenant-gold-key and tenant-free-key with 30-day expiration](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/02-maas-api-keys-tiers.png)

_Figure 4: **Gen AI studio -> API keys** listing both active 30-day tenant keys (`tenant-gold-key` and `tenant-free-key`) scoped strictly to their subscriptions._

> **Key Takeaway:** Binding API keys to OpenShift `Group` subscriptions scopes both model discovery and token enforcement automatically — no per-application allowlists or shared provider credentials required.

In the console, every subscription, key, and provider showed green Ready. Then we sent our very first Gold-tier request toward the cloud — and immediately ran into two production surprises that never show up in slide decks.

---

## 6. Two Real-World Cloud-Burst Surprises (Secret Filtering & Live Model Retirement)

### Surprise #1: Green Control Plane, HTTP 500 Data Plane (The IPP Secret Label)

The moment we sent our first Gold-tier request to the external NVIDIA NIM model, Authorino approved the key, Limitador passed the quota check, and `ExternalProvider` reported Ready — yet the gateway immediately returned:

```text
inference error: Internal - authType 'apikey' credentials not found
HTTP=500
```

Our Secret (`nvidia-nim-api-key`) contained the exact `api-key` field, and `payload-processing` held cluster-wide RBAC to read Secrets. Inspecting the upstream `opendatahub-io/ai-gateway-payload-processing` source explained why the control plane looked green while the data plane failed: `ExternalProvider` validation only checked that the Secret existed, whereas the data-plane `apikey-injection` controller watcher deliberately filters Secrets by one explicit label so it never caches every unrelated Secret in the cluster in RAM:

```bash
NS=sr-a2-evalhub-maas; S=nvidia-nim-api-key
oc label secret "$S" -n "$NS" inference.llm-d.ai/ipp-managed=true
```

The instant that label landed, `payload-processing` picked up the credential with zero pod restarts — and three seconds later, our live request punched straight out to NVIDIA's cloud API and collided with a **genuine Day-2 production incident**.

### Surprise #2: Live Cloud End-of-Life (HTTP 410 Gone) Turned Into a 4-Second Hot-Swap

NVIDIA's API rejected the workshop's original target model on the spot:

```json
{"status":410,"title":"Gone","detail":"The model 'meta/llama-3.3-70b-instruct' has reached its end of life on 2026-08-26T09:00:00Z and is no longer available."}
```

If 30 internal apps had hardcoded NVIDIA's URL and model ID directly, every one of them would have stayed broken until 30 teams pushed emergency redeployments. Because our clients talked strictly to `maas.apps.ai.lab.local` using our internal alias, we could swap the upstream model invisibly at the gateway.

To satisfy Taiwan and regulated enterprise model-origin policies prohibiting PRC-origin *(People's Republic of China)* weights, we queried NVIDIA NIM's live catalog for a US-hosted flagship and chose **`nvidia/nemotron-3.5-super-vl-120b-a12b`** — a Mixture-of-Experts model with 120B total parameters and 12B active per token. Keeping the internal alias (`metadata.name`) untouched, we updated **one single line** (`spec.targetModel`) on our `ExternalModel` and ran `oc apply`:

```yaml
apiVersion: maas.opendatahub.io/v1alpha1
kind: ExternalModel
metadata:
  name: nvidia-llama-33-70b                  # Stable internal alias (zero client changes)
  namespace: sr-a2-evalhub-maas
spec:
  provider: openai
  endpoint: integrate.api.nvidia.com
  targetModel: nvidia/nemotron-3.5-super-vl-120b-a12b  # 1-line upstream swap
  credentialRef:
    name: nvidia-nim-api-key
```

Within **four seconds**, the controller reconciled the route and IPP refreshed its upstream mapping with zero pod restarts — our next test request immediately returned **HTTP 200 OK**, and `MaaSModelRef` reported `GovernancePaired` *(confirming the external model is actively bound to its MaaS subscription policies)*.

> **Day-2 Swap Caveat (Scope & Reasoning-Model Budgets):** Our 4-second timing measured control-plane reconciliation with zero pod restarts or client URL/credential edits (not continuous in-flight production traffic during the apply). Equally important, API compatibility does not guarantee behavioral drop-in compatibility: as we caught live in [Post #03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel), swapping a non-reasoning model for a reasoning model like `nemotron-3.5-super-vl-120b-a12b` can return `content: null` when callers send tight caps like `max_tokens=750` because internal chain-of-thought consumes the budget. Production swaps across model classes still call for canary token-budget validation before cutover.

![Live terminal verification showing Secret nvidia-nim-api-key with inference.llm-d.ai/ipp-managed=true label, ExternalModel targetModel hot-swapped to nvidia/nemotron-3.5-super-vl-120b-a12b, and MaaSModelRef GovernancePaired](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/04-ipp-label-and-410-hotswap-cli.png?v=2)

_Figure 5: Live cluster proof of both cloud-burst fixes — `Secret/nvidia-nim-api-key` carrying `inference.llm-d.ai/ipp-managed=true` (zero secret echo), `ExternalModel/nvidia-llama-33-70b` (reconciled `inference.opendatahub.io/v1alpha1` view) updated cleanly to `nvidia/nemotron-3.5-super-vl-120b-a12b`, and `MaaSModelRef` reporting `GovernancePaired`._

> **Key Takeaway:** Decoupling internal client model aliases from upstream provider IDs via `ExternalModel` (`metadata.name` vs. `spec.targetModel`) turned an unexpected cloud End-of-Life HTTP 410 into a 4-second declarative route update with zero pod restarts or client URL/credential rewrites — while reminding us to canary-test token budgets whenever swapping from a non-reasoning model to a reasoning model.

With both local and external models live behind one gateway, only one proof remained: proving our governance policies actually hold when noisy-neighbor traffic, unauthorized cloud probes, and forged credentials hit the cluster at the same time.

---

## 7. Live Enforcement Proof: 429 Containment, 403 Isolation, & Hybrid 200 Continuity

A governance diagram means nothing until we try to break it. To prove our policies protect both shared local GPU capacity and external cloud spend under realistic enterprise conditions, we ran a **6-probe adversarial test sequence** straight against `https://maas.apps.ai.lab.local/v1/chat/completions`:

1. **Simulate a noisy-neighbor Free tenant (Probes 1–2):** Fire back-to-back calls on the Free key (100 tok/1m budget) to verify that once a sandbox script burns through its allowance, Envoy slams the door immediately.
2. **Test access-control boundaries (Probes 3–4):** Attempt to call our expensive 120B cloud model using the Free key, and then send a forged invalid Bearer token — proving neither unauthorized tenants nor leaked garbage tokens can reach any backend.
3. **Prove Gold-tier isolation and hybrid cloud burst (Probes 5–6):** Moments after the Free tenant trips HTTP 429, fire Gold-tier requests to **both** the exact same local 3B GPU and the hot-swapped 120B NVIDIA NIM cloud model — proving Free-tier throttling never spills over onto production teams.

![Live terminal proof showing Free tier hitting HTTP 429 after 106 tokens and HTTP 403 on external model while Gold tier succeeds with HTTP 200 on both local 3B and external NVIDIA Nemotron 120B](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/03-maas-429-vs-200-hybrid-proof.png?v=3)

_Figure 6: Live 6-probe enforcement run — Free tier exhausts its 100 tok/1m bucket on Call #1 with 106 tokens, trips **HTTP 429** on Call #2, and gets **HTTP 403** on both the external model and a forged key. Moments later on the exact same GPU, Gold tier gets **HTTP 200** locally (106 tokens) **and** bursts cleanly to `nvidia/nemotron-3.5-super-vl-120b-a12b` (39 tokens)._

Here is the full 6-probe enforcement matrix at a glance (200 -> 429 -> 403 -> 403 -> 200 -> 200):

| Probe (`maas.apps.ai.lab.local`) | Key Tier | Target Model | Expected | Live Result | Enforcer |
| :--- | :--- | :--- | :---: | :---: | :--- |
| **1. Free Call #1 (within quota)** | FREE | Local 3B (RTX A1000) | 200 | **HTTP 200** (106 tok) | Authorino + vLLM |
| **2. Free Call #2 (+1s, over 100 tok/1m)** | FREE | Local 3B (RTX A1000) | 429 | **HTTP 429** (Too Many Requests) | **Limitador** |
| **3. Free -> Unauthorized Cloud Model** | FREE | External 120B (NIM) | 403 | **HTTP 403** (model not in sub) | **Authorino** |
| **4. Forged / Invalid Key** | BAD | Any Model | 403 | **HTTP 403** (authz rejected) | **Authorino** |
| **5. Gold -> Local 3B (after Free 429)** | GOLD | Local 3B (RTX A1000) | 200 | **HTTP 200** (106 tok, uninterrupted) | Isolated 20k/1m bucket |
| **6. Gold -> External Cloud Burst (120B)** | GOLD | External 120B (NIM) | 200 | **HTTP 200** (39 tok, post-410 hot-swap) | **IPP apikey-injection** |

Two subtle production behaviors explain why that matrix looks the way it does:

- **Trailing-Edge Token Debiting (Why Probe #1 Passed With 106 Tokens):** Unlike classic HTTP request-rate limiting, exact LLM completion token totals are unknown until generation finishes, so Limitador debits actual tokens **post-response**. Probe #1's 106 tokens exhausted the 100-token bucket so Probe #2 tripped HTTP 429 immediately — in production, we size per-minute buckets with single-request overshoot headroom rather than expecting a mid-stream cutoff.
- **Unified Authz Denials & True GPU Isolation:** Authorino rejects both unauthorized model access (Probe #3) and forged keys (Probe #4) with **HTTP 403** through its unified authorization policy path, while Probe #5 succeeding moments after Probe #2's 429 proves true per-subscription bucket isolation on the exact same GPU.

### From Lab Testbed to Enterprise Production Blueprint

Every governance policy above transfers unchanged to multi-node OpenShift clusters — only five infrastructure seams swap cleanly when moving from a single-node lab to enterprise production:

| Architectural Seam | Single-Node Bare-Metal Lab | Multi-Node Enterprise Production |
| :--- | :--- | :--- |
| **Bare-Metal Ingress** | OpenShift `reencrypt` `Route` + Service `status` shim | **MetalLB** (L2/BGP) or external **F5 / HAProxy** populating `status.loadBalancer.ingress` declaratively |
| **Tenant Identity & Keys** | Local OpenShift `Group`s + 30-day UI API keys | Corporate **OIDC / SSO** (Microsoft Entra ID / LDAP) syncing tier groups automatically |
| **Model Naming Contract** | `nvidia-llama-33-70b` alias preserved across swap | Capability-based aliases (e.g., `tier-gold-flagship`) decoupled from vendor model versions |
| **Token Bucket Sizing** | Tight 100 tok/1m Free test cap | Burst-aware per-tenant quotas sized for post-response (trailing-edge) token debiting |
| **Control-Plane & GPU Sizing** | 25m/50m lab-only operator requests + 1× 8 GB testbed GPU | Default HA Kuadrant/Authorino/Limitador sizing fronting multi-node L40S / H100 / H200 / B200 pools |

> **Key Takeaway:** Enforcing identity, per-tier token budgets, and upstream cloud-key injection at the Envoy edge contained noisy neighbors and blocked unauthorized cloud spend before a single extra GPU cycle or cloud dollar was burned.

---

## What's Next & Join the Conversation

Our hybrid MaaS gateway now governs every token cleanly — which raises the next critical gate before promoting any model to production: **how do we prove our models are actually accurate on regional languages and fast enough under concurrent load?**

In **[Post #03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel)**, we plug GA EvalHub v1 and embedded MLflow 3.14 directly into this governed gateway, pitting our local 3B model against the 40× larger 120B cloud model on an illustrative N = 10 Taiwan Traditional Chinese TMMLU+ law smoke probe. We then run a live concurrency sweep on our 50 W testbed GPU (**372.2 tok/s at C = 16** under our 500 ms p95 TTFT SLA, before **520.5 tok/s** peak breached SLA at C = 24) to pinpoint the interactive SLA knee before translating that sizing methodology to 8-GPU and 16+-GPU enterprise clusters.

How is your team enforcing model-level token budgets and handling upstream model retirements today — via application-layer proxies like LiteLLM, Kubernetes Gateway API / Envoy policies, or separate vendor workspaces? We'd love to compare field notes in the comments.

**Series Navigation:** **[<- Previous: Post #01 — OpenShift AI 3.5 on an 8 GB GPU](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5)** · *Part 02 (You are here)* · **[Next: Post #03 — EvalHub, Taiwan TMMLU+, & Concurrency SLAs ->](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel)**

### Full Retina Edition & Declarative Manifests
- **Full Retina Edition (GitHub Pages):** [Governing Hybrid AI on OpenShift AI 3.5: MaaS Token Limits, Gateway API, & Cloud-Burst Routing](https://michlin0825.github.io/showroom-to-bare-metal/track-a/02-maas-hybrid-governance/)
- **Reproducible Code & Manifests:** All modular, secret-free YAML manifests (00–07) and the live enforcement script for this hybrid MaaS build live in **[`manifests/lab-a2/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a2)**.
