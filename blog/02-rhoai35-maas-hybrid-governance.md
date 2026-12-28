---
title: "Governing Hybrid AI on OpenShift AI 3.5: MaaS Token Limits, Gateway API, & Hybrid Routing"
published: true
description: "Multi-tenant Model-as-a-Service (MaaS) on on-prem OpenShift AI 3.5.7: streaming token caps (HTTP 429), 776/780 Free flood shed vs. Gold 200 continuity, Gateway Selector (RHOAIENG-80360), Service CA PostgreSQL TLS, and local 3B + external 120B routing."
tags: openshift, ai, kubernetes, devops
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/02-cover.png?v=3
---

Serving one unauthenticated model on a local GPU is a fine demo, not an enterprise AI platform. The moment multiple teams share a cluster, platform engineers have to stop noisy-neighbor saturation, meter streaming tokens accurately, and keep vendor model retirements from breaking internal apps.

In this walkthrough, we hardened a multi-tenant **Model-as-a-Service (MaaS)** gateway on an on-premises **Red Hat OpenShift AI (RHOAI) 3.5.7** testbed, serving a local 3B model and an external 120B cloud model behind one governed endpoint. Across streaming and concurrent flood tests, vLLM forced streaming token accounting to block Free-tier bursts with HTTP 429, Envoy shed 776 of 780 noisy-neighbor requests while Gold kept 10/10 HTTP 200 (+21.8 ms median TTFT), and maas-api persisted keys to PostgreSQL 16 over OpenShift Service CA verify-full TLS.

*(Part 02 of our ["Showroom to Bare Metal"](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) series — written to stand completely on its own.)*

---

## 1. From Single-Model Demo to Multi-Tenant Hybrid Governance

Handing application teams direct GPU URLs and raw cloud API keys fails in the first week of enterprise rollout: one runaway script saturates shared GPU queues, unmanaged keys trigger surprise bills, and an upstream model retirement breaks dozens of apps at once. Enterprises also mix tiers — fast, zero-egress local GPUs for routine queries alongside selective hybrid routing to external frontier models — all behind one internal OpenAI-compatible URL so developers never hold raw provider credentials.

To test that control plane on-premises, we placed a local Llama-3.2-3B-Instruct model (via llm-d LLMInferenceService) and an external 120B NVIDIA NIM *(NVIDIA Inference Microservices)* model behind one shared RHOAI 3.5 MaaS Gateway with two contrasting tiers:

- **Free Sandbox Tier:** Local 3B GPU only at 100 tokens per minute — tripping HTTP 429 on bursts (including streaming) and HTTP 403 on unauthorized external models.
- **Gold Production Tier:** 20,000 tokens per minute local plus 10,000 tokens per minute routing to our external 120B backend.

> **On-Premises Testbed at a Glance**
>
> - **Hardware & Minimum-Size Disclosure:** One Minisforum MS-01 running Single-Node OpenShift (SNO) 4.20.43 and RHOAI 3.5.7 (eus-3.5) inside Free ESXi 8 (8 vCPU, 52 GB RAM, 1× 8 GB / 50 W NVIDIA RTX A1000 via PCIe passthrough, `platform: none`). This sits well below Red Hat's documented 32 CPU / 128 GiB SNO minimum — lab only, not a supported production footprint.
> - **Series Continuity:** Adapted from Red Hat's AI inference workshop (`rhpds/redhat-ai-inference`), this post adds llm-d and MaaS governance atop [Post #01](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5). [Post #03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel) layers automated evaluation and concurrency SLA testing onto this exact gateway.

Here is the finished subscription view inside the RHOAI 3.5 console that we build and stress-test below:

![Red Hat OpenShift AI 3.5 MaaS Subscriptions view showing Free tier at 100 tokens per minute on local llama-32-3b-instruct and Gold tier with 20,000 tokens per minute local plus 10,000 tokens per minute external](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/01-maas-governance-hero.png)

*Figure 1: Target end-state in RHOAI 3.5 Subscriptions separating Free (100 tok/1m local) from Gold (20,000 tok/1m local plus 10,000 tok/1m external) behind one gateway.*

> **Key Takeaway:** Enterprise MaaS decouples internal applications from both local GPUs and external vendors, centralizing identity, token budgets, and model lifecycle updates behind one gateway.

---

## 2. Plain-English Architecture: Why Gateway API & How a Request Travels

Classic OpenShift Routes handle TLS termination and host/path forwarding, but AI governance has to inspect JSON request bodies (`{"model": "..."}`), count streaming Server-Sent Events (SSE) tokens, and inject cluster-owned external API keys on outbound calls. OpenShift AI 3.5 therefore adopts the Kubernetes **Gateway API** (Gateway plus HTTPRoute) backed by Envoy and Istio: platform teams own one shared Gateway in `openshift-ingress` for auth, rate limits, and telemetry, while ML teams onboard models via HTTPRoutes without touching cluster ingress.

Unlike [Post #01](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5)'s plain ClusterIP Gateway API front door (which carried no auth or token metering), this episode deploys the full MaaS gateway (`maas-default-gateway`), llm-d LLMInferenceService, Kuadrant policy enforcement, and OpenShift Service CA TLS down to PostgreSQL 16.

![Hybrid MaaS Governance Architecture on On-Premises OpenShift 4.20 SNO and RHOAI 3.5.7 showing scoped keys, Gateway Selector, Kuadrant plus IPP, local pinned 3B vLLM, external NIM 120B, and TLS PostgreSQL 16](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/00-architecture-diagram.png?v=6)

*Figure 2: End-to-end hybrid MaaS pipeline on OpenShift 4.20 SNO pairing maas-default-gateway (Selector), Authorino, Limitador, IPP, pinned local 3B vLLM, external NIM 120B, and verify-full TLS PostgreSQL 16.*

Every request traverses one linear Envoy pipeline from left to right:

**Client App -> OpenShift reencrypt Route -> Envoy Gateway (maas-default-gateway) -> Authorino (identity & authz) -> Limitador (per-user token meter) -> IPP (external-model key injector) -> Local llm-d vLLM or External Cloud API.**

Each control-plane component owns one clear boundary:

| Component | Plain-English Role | Namespace |
| :--- | :--- | :--- |
| **MaaS Gateway** (`maas-default-gateway`) | Shared Envoy front door at `https://maas.apps.ai.lab.local` for both local and external models. | `openshift-ingress` |
| **Authorino** *(Red Hat Connectivity Link / Kuadrant)* | Validates Bearer API keys (`sk-oai-...`), resolves tiers, and rejects forged keys or unauthorized models with HTTP 403. | `kuadrant-system` |
| **Limitador** *(Kuadrant)* | Reads actual prompt and completion token totals and sheds over-quota traffic at Envoy with HTTP 429. | `kuadrant-system` |
| **Inference Payload Processing (IPP)** | Inspects `"model"` in JSON payloads, resolves ExternalModel CRDs, and injects cluster-owned provider API keys on egress. | `openshift-ingress` |
| **TelemetryPolicy** | Attaches `cost_center`, `subscription`, `model`, and `user` labels to Prometheus metrics for FinOps showback. | `openshift-ingress` |
| **PostgreSQL 16** *(LVMS PVC, Service CA TLS)* | Persists maas-api API key hashes and expirations in the maas DB (plus the separate evalhub DB for Post #03). | `redhat-ods-applications` |

Note two boundaries here: TelemetryPolicy emits the Prometheus labels needed for showback (dashboards sit outside this build), and PostgreSQL 16 holds strictly control-plane metadata — never user prompts or model responses.

> **Key Takeaway:** Keeping auth, token accounting, and outbound key injection inside one linear Envoy pipeline lets internal apps target one URL and one Bearer token across local and external models.

---

## 3. Cluster Schemas, Support Tiers, & Operator Pinning

Upstream AI workshops often track early-access builds (3.6.0-ea.2), whereas enterprise teams standardize on Extended Update Support (eus-3.5). Leaving OLM Subscriptions on Automatic approval carries real drift risk: when we cold-booted our lab VM during hardening, OLM silently upgraded rhods-operator from **3.5.6 to 3.5.7**. Matching Post #01's baseline, we pinned exact installed CSVs (`rhods-operator.3.5.7`, `leader-worker-set.v1.1.1`, `rhcl-operator.v1.4.3`) with `installPlanApproval: Manual` in `00-operators.yaml`.

Enterprise design reviews also require separating **Generally Available (GA)** primitives from **Technology Preview (TP)** features in RHOAI 3.5:

| Capability in RHOAI 3.5 | Support Tier | Architecture Implication |
| :--- | :--- | :--- |
| **KServe, Gateway API, LLMInferenceService, & RHCL** | **GA** | Production-supported serving and policy enforcement foundation. |
| **MaaS vLLM Runtime & Multi-Tenant Observability** | **Technology Preview** | Validate quota accounting and dashboards carefully before broad rollout. |
| **External Models & Multi-Provider Passthrough** | **Technology Preview** | Not SLA-backed for production critical paths yet; confirm GA roadmap first. |

A 10-second `oc explain` check against the cluster also surfaced four schema differences between early-access workshops and RHOAI 3.5:

| Governance Layer | Upstream Workshop (3.6-ea) | RHOAI 3.5 (eus-3.5) |
| :--- | :--- | :--- |
| **Enable MaaS in DataScienceCluster** | `kserve.modelsAsService` | Rejected; use `aigateway.modelsAsAService: Managed`. |
| **Local llm-d Serving CRD** | LLMInferenceService v1alpha1 | `serving.kserve.io/v1alpha2`; pass vLLM flags via `VLLM_ADDITIONAL_ARGS`. |
| **External Model CRD** | `maas.opendatahub.io/v1alpha1` | Author `maas.opendatahub.io/v1alpha1`; reconciled into `inference.opendatahub.io/v1alpha1` (ExternalModel plus ExternalProvider). |
| **Catalog Binding (MaaSModelRef)** | Local KServe only | `spec.modelRef.kind` natively accepts both LLMInferenceService and ExternalModel. |

Checking support tiers and CRD schemas before running `oc apply` eliminates silent field drops and keeps Technology Preview features from sneaking into production SLA commitments unflagged.

> **Key Takeaway:** Pinning OLM startingCSV with Manual approval, inspecting CRD schemas via `oc explain`, and separating GA from Technology Preview features upfront prevents silent upgrades and scope surprises.

---

## 4. Hardening On-Premises Ingress, Gateway Security, & PostgreSQL TLS

Deploying RHOAI, Kuadrant, MaaS, and PostgreSQL onto an 8 vCPU host (7,500m allocatable CPU) pushes default requests past 95%. Separating reusable practices from lab survival tweaks keeps shortcuts out of production: we enable only the 5 DataScienceCluster modules needed (aigateway.modelsAsAService, dashboard, kserve, mlflowoperator, trustyai) and share one gateway everywhere, while lowering operator, PostgreSQL, MLflow, and vLLM (LLMInferenceService) CPU requests to 25m–50m strictly on this 8 vCPU box (reclaiming > 1.1 vCPU; multi-node clusters keep Red Hat's HA requests intact).

### On-Premises Ingress Without a Cloud Load Balancer

On cloud OpenShift, creating maas-default-gateway provisions an NLB that populates `status.loadBalancer.ingress`, which maas-api watches before marking the default tenant ready. On `platform: none` OpenShift with no cloud LB controller, `svc/maas-default-gateway-data-science-gateway-class` stays `<pending>` indefinitely even while Envoy is healthy.

Production on-premises clusters deploy MetalLB (L2/BGP) or external F5/HAProxy to populate `status.loadBalancer.ingress` declaratively. On our single-IP SNO lab, we fronted the gateway with an HTTPS reencrypt Route (`maas.apps.ai.lab.local`) and patched that hostname once into the Service status subresource — flipping maas-default-gateway to PROGRAMMED = True so maas-api reports healthy over verified Ingress CA TLS:

```bash
INS=openshift-ingress; H=maas.apps.ai.lab.local
SVC=svc/maas-default-gateway-data-science-gateway-class
P="{\"status\":{\"loadBalancer\":{\"ingress\":[{\"hostname\":\"$H\"}]}}}"
oc patch "$SVC" -n "$INS" --subresource=status --type=merge -p "$P"
CA=/tmp/ocp-a2-ingress-ca.crt
oc get cm default-ingress-cert -n openshift-config-managed -o json \
  | jq -r '.data["ca-bundle.crt"]' > "$CA"
curl -sf --cacert "$CA" "https://$H/maas-api/health"; echo
```

```text
{"status":"healthy"}
```

*(Lab-vs.-production disclosure: patching a Service status subresource is strictly a single-IP SNO shim because Kubernetes can clear manual status entries on recreate; production clusters use MetalLB or F5/HAProxy.)*

### Closing Two Gateway Advisories (RHOAIENG-80360 & RHOAIENG-71638)

Hardening maas-default-gateway and RHCL closed two documented RHOAI 3.5 advisories rather than shipping workshop defaults:

1. **Closing Route Hijacking (RHOAIENG-80360):** Default templates use `allowedRoutes.namespaces.from: All`, letting any developer with edit rights in any sandbox namespace attach a rogue HTTPRoute to maas-default-gateway and intercept traffic or Bearer keys. Inspecting every active HTTPRoute parentRef confirmed only two namespaces legitimately attach to maas-default-gateway: `redhat-ai-gateway-infra` (maas-api-route) and `sr-a2-evalhub-maas` (our two model routes). Labeling strictly those two namespaces `maas-gateway-access=true` locks out all other projects. Production clusters add in-namespace RBAC so only the KServe operator or OpenShift GitOps (Argo CD) can reconcile HTTPRoutes, backed by Kuadrant's gateway-default-deny (limit 0) policy.
2. **Preventing Burst Auth 500s (RHOAIENG-71638):** RHCL's Kuadrant WASM plugin defaults to a 200 ms `AUTH_SERVICE_TIMEOUT` (deny on failure), causing Authorino cache misses under burst load to return HTTP 500/503 even when vLLM is healthy. Setting `AUTH_SERVICE_TIMEOUT: "2s"` on rhcl-operator in `00-operators.yaml` held at **0 HTTP 5xx errors across 780 concurrent flood requests** in Section 7.

```yaml
# 03-kuadrant-and-gateways.yaml (RHOAIENG-80360 listener excerpt)
  listeners:
    - name: https
      port: 443
      protocol: HTTPS
      allowedRoutes:
        namespaces:
          from: Selector
          selector:
            matchLabels:
              maas-gateway-access: "true"
```

### Zero-PKI OpenShift Service CA TLS for PostgreSQL 16

Because maas-api (redhat-ai-gateway-infra) reads and writes API key hashes across namespaces to PostgreSQL 16 (redhat-ods-applications), leaving `sslmode=disable` contradicts a multi-tenant security build. Simply switching the URL to sslmode=require crashes maas-api because stock rhel9/postgresql-16 starts without TLS.

We enabled full certificate-verified encryption with zero external PKI:

1. Annotated Service/postgres with `service.beta.openshift.io/serving-cert-secret-name: postgres-tls` so OpenShift's Service CA automatically mints and rotates a signed cert for `postgres.redhat-ods-applications.svc`.
2. Added a restricted-v2-safe initContainer (`copy-tls-cert`) copying tls.crt and tls.key into an emptyDir with `chmod 600` (satisfying PostgreSQL's key-permission check under arbitrary OpenShift UIDs without loosening SCCs), paired with `strategy: Recreate` for safe ReadWriteOnce PVC rollouts.
3. Mounted `tls.conf` (ssl = on) at `/opt/app-root/src/postgresql-cfg` and pointed maas-db-config at `postgres.redhat-ods-applications.svc` with `?sslmode=verify-full&sslrootcert=/var/run/secrets/kubernetes.io/serviceaccount/service-ca.crt` (auto-mounted in every OpenShift pod).

Restarting maas-api succeeded on the first rollout, and `pg_stat_ssl` confirmed active maas sessions running with ssl = t (1|1 TLS sessions, Figure 5).

> **Key Takeaway:** Locking from: Selector (RHOAIENG-80360), raising AUTH_SERVICE_TIMEOUT=2s (RHOAIENG-71638), and enabling OpenShift Service CA verify-full TLS on PostgreSQL closes three real enterprise audit findings declaratively.

---

## 5. Streaming Token Metering, Subscriptions, & Scoped Tenant Keys

OpenShift AI connects four resources to govern access: OpenShift **Groups** (`system:authenticated:oauth` for Free vs. `maas-gold-users` for Gold), **MaaSModelRef** catalog entries (local LLMInferenceService or cloud ExternalModel), **MaaSSubscription** quotas plus `priority` tie-breaking (10 Gold beats 0 Free), and **MaaSAuthPolicy** allowlists (enforcing HTTP 403 on unauthorized models).

### Closing the Streaming Token-Cap Bypass

In `sr-a2-evalhub-maas`, we pinned `llama-32-3b-instruct` (v1alpha2) to its immutable FP16 ModelCar digest (`@sha256:86547525f5ec2f16...`) so neither cluster restarts nor reader reproductions drift onto a mutated tag, and added one critical MaaS flag to `VLLM_ADDITIONAL_ARGS`:

```yaml
# 06-sr-a2-project-and-llama32.yaml (local vLLM excerpt)
  model:
    name: llama-32-3b-instruct
    uri: oci://quay.io/redhat-ai-services/modelcar-catalog@sha256:86547525f5ec2f1641215b7ee4bb1a591952ff7098b75461dfaae0477c46fbc4
  template:
    containers:
      - name: main
        env:
          - name: HF_HOME
            value: /tmp/hf_home
          - name: VLLM_ADDITIONAL_ARGS
            value: "--dtype=half --max-model-len=2048 --gpu-memory-utilization=0.88 --enforce-eager --enable-force-include-usage"
```

Why is `--enable-force-include-usage` non-negotiable? In OpenAI-compatible SSE streaming (stream = true), vLLM omits the final `usage` object unless the client asks for it via `stream_options: {"include_usage": true}`. Without `--enable-force-include-usage` enforced server-side, any streaming client omitting `stream_options` reports zero countable tokens to Limitador and **bypasses the 100-token Free cap completely**.

*(1-GPU SNO note: unlike KServe InferenceService, LLMInferenceService v1alpha2 did not expose `deploymentStrategy: Recreate` in our cluster's CRD schema and generated a RollingUpdate Deployment. On a 1-GPU host, we scaled the prior ReplicaSet to 0 so the updated pod claimed the GPU immediately; multi-GPU clusters roll cleanly.)*

### Declarative Subscriptions & Per-User Quota Granularity

We bound both local and external models under MaaSSubscription and MaaSAuthPolicy CRs in `models-as-a-service`:

```yaml
# 07-external-nim-and-maas-tiers.yaml (Gold subscription excerpt)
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

Inspecting the generated Kuadrant `TokenRateLimitPolicy` exposed a crucial capacity detail:

```text
counters:
- expression: auth.identity.selected_subscription_key
- expression: auth.identity.userid
- limit: 100
  window: 1m
```

Subscriptions bind to an OpenShift Group, **but Limitador meters tokens per `(subscription, userid)` — not as one shared group pool**. Every Free user gets their own 100 tok/1m allowance, preventing one Free user from starving another while meaning 50 concurrent Free users can collectively draw up to 5,000 tok/1m unless capped at the cluster or gateway level.

Opening the admin MaaS governance dashboard confirmed both subscriptions reconciled to Ready (Free at priority 0 with 1 local model; Gold at priority 10 with 2 hybrid models):

![Red Hat OpenShift AI 3.5 MaaS Governance admin dashboard showing maas-free-subscription Ready at priority 0 with 1 model and maas-gold-subscription Ready at priority 10 with 2 models](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/01b-maas-governance-admin.png)

*Figure 3: Admin MaaS governance dashboard confirming `maas-free-subscription` (priority 0, 1 model) and `maas-gold-subscription` (priority 10, 2 models) reconciled to Ready.*

We then minted two 30-day test keys in Gen AI studio -> API keys (`tenant-free-key` and `tenant-gold-key`). The UI defaults to a 90-day ceiling because `Tenant.spec.apiKeys.maxExpirationDays` defaults to 90 when unset (configurable up to 365 days for newly minted keys). In our single-admin lab, `admin` sat in both groups to mint both keys; production deployments sync Microsoft Entra ID or LDAP groups via OIDC so every team stays confined to its tier, with Authorino scoping both `GET /v1/models` and inference strictly to that allowlist.

![Red Hat OpenShift AI 3.5 API keys dashboard listing active tenant-gold-key and tenant-free-key with 30-day expiration](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/02-maas-api-keys-tiers.png)

*Figure 4: Gen AI studio API keys view listing active 30-day `tenant-gold-key` and `tenant-free-key` credentials scoped to their respective subscriptions.*

> **Key Takeaway:** Pairing server-side `--enable-force-include-usage` with per-user Limitador counters closes the streaming quota bypass while clarifying how group subscriptions scale across concurrent users.

---

## 6. Two External-Routing Surprises (Secret Filtering & Upstream EOL Swaps)

### Surprise #1: Green Control Plane, HTTP 500 Data Plane (The IPP Secret Label)

Our first Gold request to the external model cleared Authorino and Limitador while ExternalProvider reported Ready — yet Envoy returned:

```text
inference error: Internal - authType 'apikey' credentials not found
HTTP=500
```

`Secret/nvidia-nim-api-key` contained the `api-key` field and `payload-processing` had RBAC to read Secrets, but reading `opendatahub-io/ai-gateway-payload-processing` showed why the control plane looked green while the data plane failed: the `apikey-injection` controller filters Secrets by one explicit label so it never caches unrelated cluster Secrets in RAM:

```bash
NS=sr-a2-evalhub-maas; S=nvidia-nim-api-key
oc label secret "$S" -n "$NS" inference.llm-d.ai/ipp-managed=true
```

IPP picked up the key immediately with zero pod restarts — and routed our request straight into Surprise #2.

### Surprise #2: Stale Workshop Target (HTTP 410 Gone) & Reasoning-Model Budgets

NVIDIA's API rejected the workshop's original model immediately:

```text
HTTP 410 Gone: The model 'meta/llama-3.3-70b-instruct' has reached its end of life on 2026-08-26T09:00:00Z
```

To be upfront, this was not a sudden outage on a running fleet — it was a stale workshop default whose August 26, 2026 retirement date had already passed before we built the lab. Still, it exercised the exact Day-2 decoupling pattern enterprises rely on: because clients call our internal alias (`nvidia-llama-33-70b`; in production, use capability aliases like `tier-gold-flagship`), swapping the upstream backend only required editing `spec.targetModel` on ExternalModel.

To align with Taiwan and regulated-enterprise policies requiring non-PRC weights, we pointed `spec.targetModel` at `nvidia/nemotron-3.5-super-vl-120b-a12b` (120B total / 12B active MoE). Applying the 1-line change reconciled ExternalModel and MaaSModelRef (`GovernancePaired`) in ~4 seconds with zero pod restarts or client changes:

```yaml
# 07-external-nim-and-maas-tiers.yaml (ExternalModel excerpt)
apiVersion: maas.opendatahub.io/v1alpha1
kind: ExternalModel
metadata:
  name: nvidia-llama-33-70b
  namespace: sr-a2-evalhub-maas
spec:
  provider: openai
  endpoint: integrate.api.nvidia.com
  targetModel: nvidia/nemotron-3.5-super-vl-120b-a12b
  credentialRef:
    name: nvidia-nim-api-key
```

Calling that updated model surfaced two practical nuances:

1. **Request Alias vs. Upstream Echo:** Our ExternalModel targets `nvidia/nemotron-3.5-super-vl-120b-a12b`, whereas NVIDIA's backend strips `-vl-` and prepends `private/`, returning `"model": "private/nvidia/nemotron-3.5-super-120b-a12b"` in the response JSON (its internal serving ID). Audit logs or client parsers matching echoed model strings should expect provider-side normalization.
2. **Reasoning Tokens & Change Control:** Even on a one-sentence prompt, Nemotron 3.5 Super spent **126 internal reasoning tokens** plus **33 visible text tokens** (187 total tokens including prompt, `finish_reason: "stop"`). With a tight cap like max_tokens = 60, reasoning exhausts the budget before any visible text appears (`content: null`, `finish_reason: "length"`). In production, a 1-line alias swap is strictly the deployment mechanism — gated behind change-control approval, token-budget canaries, and automated accuracy evals ([Post #03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel)). Note also that `integrate.api.nvidia.com` developer keys are for evaluation only; production workloads attach paid NVIDIA AI Enterprise, AWS Bedrock, Vertex AI, or Azure OpenAI contracts.

The verification output below confirms all three hardened control-plane seams on the cluster at once — IPP label plus `GovernancePaired`, RHOAIENG-80360 Gateway Selector, and PostgreSQL 16 `verify-full` TLS (`1|1` active `maas` sessions):

![Monochrome terminal output showing IPP Secret label true, ExternalModel targetModel Nemotron 120B GovernancePaired, Gateway allowedRoutes Selector maas-gateway-access true, and PostgreSQL 16 live Secret verify-full TLS with 1 of 1 active session](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/04-ipp-label-and-410-hotswap-cli.png?v=5)

*Figure 5: Cluster verification of IPP Secret isolation, ExternalModel GovernancePaired status, RHOAIENG-80360 Gateway Selector, and PostgreSQL 16 verify-full TLS (pg_stat_ssl = 1|1).*

> **Key Takeaway:** Decoupling client aliases from vendor model IDs makes upstream retirements a declarative gateway edit, provided production teams gate every swap behind token-budget canaries and automated accuracy evals.

---

## 7. Real-Load Enforcement Proof: Streaming Caps & Concurrent Noisy-Neighbor Flood

Six sequential `curl` calls prove policy wiring, not resilience under contention. To test whether Free-tier bursts stay contained while Gold runs concurrently on the same 8 GB RTX A1000 GPU, we ran `bench-noisy-neighbor.py` (saving raw output to `lab_a2_results.json`) across three stages:

- **Stage 1 — Streaming Cap (stream = true, zero client `stream_options`):** Two consecutive streaming calls on Free (100 tok/1m) proving `--enable-force-include-usage` closes the streaming bypass.
- **Stage 2 — Authz & External 120B Content:** Free -> Cloud 120B (expect 403), forged key (expect 403), and Gold -> Cloud 120B (max_tokens = 1500) verifying `finish_reason: "stop"` and non-empty visible content.
- **Stage 3 — Concurrent Noisy-Neighbor Flood:** After 2 warm-ups, we measured a Gold Solo baseline (n = 10, max_tokens = 80, temperature = 0.0, verified `--cacert` TLS), then launched **4 concurrent Free flood workers** hammering local 3B while Gold ran 10 identical requests on the same GPU.

Here is the terminal scorecard printed directly from `lab_a2_results.json`:

![Monochrome terminal scorecard showing streaming HTTP 200 with 107 forced tokens then HTTP 429 in 57.3 ms, HTTP 403 denials, External 120B finish stop with 126 reasoning plus 33 text tokens, and 776 of 780 Free flood requests shed while Gold stayed 10 of 10 HTTP 200](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/03-maas-429-vs-200-hybrid-proof.png?v=6)

*Figure 6: Verified-TLS governance scorecard from `lab_a2_results.json` proving streaming HTTP 429 enforcement, non-empty 120B reasoning output, and 776/780 concurrent Free flood containment.*

The table below summarizes all measured outcomes (C = 4 Free flood workers vs. n = 10 Gold requests at max_tokens = 80, temperature = 0.0, verified Ingress CA TLS):

| Test Scenario | Tier & Target | Result | Latency / Tokens |
| :--- | :--- | ---: | ---: |
| **Streaming Call #1** *(no `stream_options`)* | FREE -> Local 3B | HTTP 200 | 107 forced tok (`length`) |
| **Streaming Call #2** *(+1 s)* | FREE -> Local 3B | HTTP 429 | 57.3 ms Envoy edge reject |
| **Unauthorized External & Forged Key** | FREE -> 120B / BAD | HTTP 403 / 403 | Rejected at Authorino |
| **External Hybrid Route** *(max_tokens=1500)* | GOLD -> NIM 120B | HTTP 200 (`stop`) | 187 tok (126 think + 33 text) |
| **Concurrent Free Flood** *(4 workers, 780 req)* | FREE -> Local 3B | 4 × 200 · 776 × 429 | 77.2 ms p50 edge reject · 0 5xx |
| **Gold Solo vs. Under Flood** *(same GPU)* | GOLD -> Local 3B | 10/10 vs. 10/10 200 | 105.9 ms -> 127.7 ms p50 TTFT |

Two empirical findings in that table expose the real mechanics of Kuadrant/Limitador token governance:

1. **Empirical Proof of Post-Reply Concurrency Overshoot (4 × HTTP 200 on Window Reset):** Because Stage 1 through Stage 3 spanned ~60 seconds, Free's 1-minute window reset right as all 4 Free workers launched. Limitador debits exact completion tokens post-response (trailing-edge), so all 4 simultaneously in-flight requests passed the empty bucket before the first stream debited ~107 tokens. Once posted, the remaining **776 consecutive requests (99.5%) slammed into HTTP 429** at Envoy (77.2 ms median, zero HTTP 5xx). Production teams size tight per-minute token buckets with `concurrency × max_tokens` overshoot headroom rather than expecting a mid-stream cutoff.
2. **Quota Isolation vs. Shared GPU Queue (+21.8 ms Gold TTFT Delta):** Limitador isolates token buckets and sheds rejected Free traffic before vLLM — it does **not** partition GPU execution queues for already-admitted calls. Those 4 admitted Free streams briefly shared the RTX A1000's vLLM queue with Gold, explaining the honest **+21.8 ms** median TTFT bump (105.9 ms solo -> 127.7 ms under flood; max 133.7 ms -> 151.3 ms across n = 10, with 2nd-slowest 126.9 ms -> 149.3 ms) while Gold stayed 10/10 HTTP 200 with flat end-to-end latency (2,924.8 ms -> 2,951.3 ms). True hardware isolation requires dedicated GPU pools or MIG slices behind separate backend deployments.

> **Production Guardrails Beyond This Benchmark**
>
> - **Gold-to-Cloud Data Sovereignty:** Authorizing Gold users for external cloud models means they can still send confidential prompts off-cluster unless DLP sits in front of external routes — we close that gap with NVIDIA NeMo Guardrails in [Post #07](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7).
> - **Declarative GitOps & High Availability:** Flat numbered YAMLs (00–07) keep CRDs readable here; production estates package them as Kustomize overlays reconciled by OpenShift GitOps (Argo CD), replace the single-IP status shim with MetalLB or F5/HAProxy, restore HA Kuadrant/PostgreSQL replicas, and attach corporate OIDC groups.
> - **Go-Live Checklist:** Pin startingCSV with Manual approval on RHOAI/LWS/RHCL; lock allowedRoutes to Selector (RHOAIENG-80360) and set AUTH_SERVICE_TIMEOUT=2s (RHOAIENG-71638); enable `--enable-force-include-usage` on MaaS vLLM backends and digest-pin ModelCars; enforce verify-full TLS via OpenShift Service CA on PostgreSQL; size per-user quotas for trailing-edge overshoot and confirm RHOAI 3.5 Technology Preview boundaries before committing production SLAs on External Models.

Across every stage, edge-level Envoy and Limitador enforcement held under real contention while making trailing-edge overshoot and shared-queue dynamics measurable upfront.

> **Key Takeaway:** Envoy and Limitador shed 99.5% of a 780-request noisy-neighbor flood with zero 5xx errors while keeping Gold at 10/10 HTTP 200 — and real flood telemetry makes trailing-edge overshoot and shared-queue behavior concrete before production sizing.

---

## What's Next & Join the Conversation

With multi-tenant identity, streaming token caps, and hybrid routing verified under concurrent load, one gate remains before trusting either model in production: **how accurate is our local 3B model on regional language tasks, and where does our 8 GB GPU hit its concurrent latency SLA ceiling?**

In **[Post #03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel)**, we wire GA EvalHub v1 and MLflow 3.14 into this governed gateway, benchmark local 3B against external 120B on Taiwan Traditional Chinese TMMLU+ law questions, and map the streaming concurrency SLA curve before translating the methodology to multi-GPU clusters.

How is your team closing the streaming token-accounting gap and preventing shared-gateway route hijacking today — via Kubernetes Gateway API plus Kuadrant, application proxies like LiteLLM, or dedicated per-team endpoints? Share your field notes in the comments.

**Series Navigation:** **[<- Previous: Post #01 — OpenShift AI 3.5 on an 8 GB GPU](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5)** · *Part 02 (You are here)* · **[Next: Post #03 — EvalHub, Taiwan TMMLU+, & Concurrency SLAs ->](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel)**

### Full Retina Edition & Declarative Manifests
- **Full Retina Edition (GitHub Pages):** [Governing Hybrid AI on OpenShift AI 3.5: MaaS Token Limits, Gateway API, & Hybrid Routing](https://michlin0825.github.io/showroom-to-bare-metal/track-a/02-maas-hybrid-governance/)
- **Reproducible Code & Manifests:** All modular, zero-API-key YAML manifests (00–07; throwaway local lab DB password only), `demo-maas-enforcement.sh`, `bench-noisy-neighbor.py`, and raw `lab_a2_results.json` telemetry live in **[`manifests/lab-a2/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a2)**.
