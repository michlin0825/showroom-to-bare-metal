---
title: "Governing Hybrid AI on OpenShift AI 3.5: MaaS Token Limits, Gateway API, & Hybrid Routing"
published: true
description: "Multi-tenant Model-as-a-Service (MaaS) on on-prem OpenShift AI 3.5.7: CVE-2026-13717 Gateway Selector, PostgreSQL 16 hostssl TLS, streaming caps plus 10/10 early-disconnect gap, and 3-arm TTFT isolation under concurrent flood."
tags: openshift, ai, kubernetes, devops
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/02-cover.png?v=4
---

Serving one unauthenticated model on a local GPU is a fine demo, not an enterprise AI platform. The moment multiple teams share a cluster, platform engineers have to contain noisy-neighbor floods, close gateway route-hijacking exposures, and verify where streaming token limits hold — and where they break.

In this walkthrough, we hardened a multi-tenant **Model-as-a-Service (MaaS)** gateway on an on-premises **Red Hat OpenShift AI (RHOAI) 3.5.7** testbed serving a local 3B model and an external 120B cloud model behind one endpoint. Completed streaming calls enforced our 100-token Free cap with HTTP 429 while Gold stayed 15/15 HTTP 200 under flood — and controlled experiments exposed both an open early-disconnect bypass (10/10 HTTP 200) and the exact split between gateway edge-CPU contention (+17.8 ms median TTFT) and GPU queue overlap (+85.5 ms spike on overlapping calls).

*(Part 02 of our ["Showroom to Bare Metal"](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) series — written to stand completely on its own.)*

---

## 1. From Single-Model Demo to Multi-Tenant Hybrid Governance

Handing application teams direct GPU URLs and raw cloud API keys fails quickly: runaway scripts saturate shared capacity, unmanaged keys trigger surprise bills, and vendor model retirements break dozens of apps at once. Enterprises also mix tiers — zero-egress local GPUs for routine traffic alongside hybrid routing to external frontier models — behind one internal OpenAI-compatible URL so developers never hold raw provider keys.

We placed local Llama-3.2-3B-Instruct (via llm-d LLMInferenceService) and an external 120B NVIDIA NIM *(NVIDIA Inference Microservices)* model behind one RHOAI 3.5 MaaS Gateway. The external model keeps its original catalog alias `nvidia-llama-33-70b` while routing upstream to Nemotron 3.5 Super 120B (Section 6):

- **Free Sandbox Tier:** Local 3B GPU only at 100 tokens per minute (HTTP 429 on bursts; HTTP 403 on unauthorized external models).
- **Gold Production Tier:** 20,000 tokens per minute local plus 10,000 tokens per minute routing to our external 120B backend.

> **On-Premises Testbed at a Glance**
>
> - **Hardware & Minimum-Size Disclosure:** One Minisforum MS-01 running Single-Node OpenShift (SNO) 4.20.43 and RHOAI 3.5.7 (eus-3.5) inside Free ESXi 8 (8 vCPU, 52 GB RAM, 1× 8 GB / 50 W NVIDIA RTX A1000 via PCIe passthrough, `platform: none`) — well below Red Hat's 32 CPU / 128 GiB SNO minimum (lab only).
> - **Series Continuity:** Adapted from rhpds/redhat-ai-inference, this post adds llm-d and MaaS governance atop [Post #01](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5); [Post #03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel) layers automated evaluation and concurrency SLAs onto this gateway.

Here is the finished subscription view inside the RHOAI 3.5 console that we build and stress-test below:

![Red Hat OpenShift AI 3.5 MaaS Subscriptions view showing Free tier at 100 tokens per minute on local llama-32-3b-instruct and Gold tier with 20,000 tokens per minute local plus 10,000 tokens per minute external](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/01-maas-governance-hero.png)

*Figure 1: Target end-state in RHOAI 3.5 Subscriptions separating Free (100 tok/1m local) from Gold (20,000 tok/1m local plus 10,000 tok/1m external) behind one gateway.*

> **Key Takeaway:** Enterprise MaaS decouples internal applications from both local GPUs and external vendors, centralizing identity, token budgets, and model lifecycle updates behind one gateway.

---

## 2. Plain-English Architecture: Why Gateway API & How a Request Travels

Classic OpenShift Routes handle TLS and path forwarding, whereas AI governance must inspect JSON request bodies (`{"model": "..."}`), count streaming Server-Sent Events (SSE) tokens, and inject cluster-owned external keys on egress. OpenShift AI 3.5 therefore uses Kubernetes **Gateway API** (Gateway plus HTTPRoute) backed by Envoy and Istio: platform teams own one Gateway in `openshift-ingress`, while ML teams onboard models via HTTPRoutes without touching cluster ingress. Unlike [Post #01](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5)'s plain ClusterIP Gateway API front door, this build deploys the full MaaS gateway (`maas-default-gateway`), llm-d LLMInferenceService, Kuadrant policies, and Service CA `hostssl` TLS to PostgreSQL 16.

![Hybrid MaaS Governance Architecture on On-Premises OpenShift 4.20 SNO and RHOAI 3.5.7 showing scoped keys, CVE-2026-13717 Gateway Selector, Kuadrant plus IPP stream-usage, pinned local 3B vLLM, external NIM 120B, and hostssl PostgreSQL 16](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/00-architecture-diagram.png?v=7)

*Figure 2: End-to-end hybrid MaaS pipeline on OpenShift 4.20 SNO pairing maas-default-gateway (CVE-2026-13717 Selector), Authorino, Limitador, IPP, pinned local 3B vLLM, external NIM 120B, and hostssl TLS PostgreSQL 16.*

Follow one Free-tier call across Figure 2: a Bearer key hits the reencrypt Route into maas-default-gateway, Authorino checks the key and allowlist (HTTP 403), Limitador checks remaining token budget (HTTP 429), and Inference Payload Processing (IPP) enforces streaming usage or injects provider keys before forwarding to vLLM or NVIDIA NIM.

| Component | Plain-English Role | Namespace |
| :--- | :--- | :--- |
| **MaaS Gateway** (`maas-default-gateway`) | Shared Envoy front door at `https://maas.apps.ai.lab.local` for local and external models. | `openshift-ingress` |
| **Authorino** *(RHCL / Kuadrant)* | Validates Bearer keys (`sk-oai-...`), resolves tiers, and rejects forged keys or disallowed models with HTTP 403. | `kuadrant-system` |
| **Limitador** *(Kuadrant)* | Reads prompt and completion token totals and rejects over-quota traffic at Envoy with HTTP 429. | `kuadrant-system` |
| **Inference Payload Processing (IPP)** | Runs `stream-usage-enforcer`, resolves ExternalModel CRDs, and injects cluster-owned provider API keys on egress. | `openshift-ingress` |
| **TelemetryPolicy** | Attaches `cost_center`, `subscription`, `model`, and `user` labels to Prometheus metrics for showback. | `openshift-ingress` |
| **PostgreSQL 16** *(LVMS PVC, hostssl TLS)* | Persists maas-api key hashes and expirations in the maas DB (plus the separate evalhub DB for Post #03). | `redhat-ods-applications` |

Two boundaries stay clear here: TelemetryPolicy emits Prometheus labels for showback (dashboards sit outside this build), and PostgreSQL 16 stores strictly control-plane metadata — never user prompts or replies.

> **Key Takeaway:** Keeping auth, token accounting, and outbound key injection inside one linear Envoy pipeline lets internal apps target one URL and one Bearer token across local and external models.

---

## 3. Cluster Schemas, Support Tiers, & Operator Pinning

Upstream AI workshops often track early-access builds (3.6.0-ea.2), whereas enterprises standardize on Extended Update Support (eus-3.5). This lab cluster was originally built with OLM Subscriptions on Automatic approval before we standardized Manual CSV pinning in Post #01; cold-booting it during hardening triggered a silent OLM upgrade from **3.5.6 to 3.5.7**. We locked exact installed CSVs (`rhods-operator.3.5.7`, `leader-worker-set.v1.1.1`, `rhcl-operator.v1.4.3`) with `installPlanApproval: Manual` in `00-operators.yaml`.

Enterprise design reviews also require separating **Generally Available (GA)** capabilities from **Technology Preview (TP)** features in RHOAI 3.5:

| Capability in RHOAI 3.5 | Support Tier | Architecture Implication |
| :--- | :--- | :--- |
| **Core MaaS (Gateway, Subscriptions, Quotas, API Keys)** | GA (since 3.4) | Production-supported multi-tenant governance and self-service key plane. |
| **KServe, Gateway API, LLMInferenceService, & RHCL** | GA | Production-supported serving and Kuadrant policy enforcement foundation. |
| **MaaS vLLM Runtime & Multi-Tenant Observability** | Technology Preview | Validate streaming metering and dashboards before broad rollout. |
| **External Models & Multi-Provider Passthrough** | Technology Preview | Not SLA-backed for production critical paths yet; confirm GA roadmap first. |

A 10-second `oc explain` check against the cluster also surfaced four schema differences between early-access workshops and RHOAI 3.5:

| Governance Layer | Upstream Workshop (3.6-ea) | RHOAI 3.5 (eus-3.5) |
| :--- | :--- | :--- |
| **Enable MaaS in DataScienceCluster** | `kserve.modelsAsService` | Rejected; use `aigateway.modelsAsAService: Managed`. |
| **Local llm-d Serving CRD** | LLMInferenceService v1alpha1 | `serving.kserve.io/v1alpha2`; pass vLLM flags via `VLLM_ADDITIONAL_ARGS`. |
| **External Model CRD** | `maas.opendatahub.io/v1alpha1` | Author `maas.opendatahub.io/v1alpha1`; reconciled into `inference.opendatahub.io/v1alpha1`. |
| **Catalog Binding (MaaSModelRef)** | Local KServe only | `spec.modelRef.kind` accepts both LLMInferenceService and ExternalModel. |

Checking support tiers and CRD schemas before `oc apply` eliminates silent field drops and keeps Technology Preview features distinct from GA Core MaaS.

> **Key Takeaway:** Pinning OLM startingCSV with Manual approval, inspecting CRD schemas via `oc explain`, and separating GA Core MaaS from Technology Preview External Models prevents silent upgrades and scope drift.

---

## 4. Hardening On-Premises Ingress, CVE-2026-13717, & PostgreSQL hostssl TLS

Deploying RHOAI, Kuadrant, MaaS, and PostgreSQL onto an 8 vCPU host (7,500m allocatable CPU) pushes default requests past 95%. We keep reusable practices everywhere (enabling only the 5 needed DataScienceCluster modules and sharing one gateway) while lowering operator, PostgreSQL, MLflow, and vLLM (LLMInferenceService) CPU requests to 25m–50m strictly on this 8 vCPU box (reclaiming > 1.1 vCPU; production keeps Red Hat's HA requests intact).

### On-Premises Ingress Without a Cloud Load Balancer

On cloud OpenShift, maas-default-gateway provisions an NLB that writes `status.loadBalancer.ingress`, which maas-api watches before marking the default tenant ready. On `platform: none` OpenShift, `svc/maas-default-gateway-data-science-gateway-class` stays `<pending>` even while Envoy is healthy. Production clusters deploy MetalLB (L2/BGP) or F5/HAProxy declaratively; on our single-IP SNO lab, we fronted the gateway with an HTTPS reencrypt Route (`maas.apps.ai.lab.local`) and patched that hostname once into the Service status subresource (strictly a single-IP SNO shim, as Kubernetes can clear manual status entries on recreate):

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

### Closing CVE-2026-13717 (CVSS 8.8) & RHOAIENG-71638

Hardening maas-default-gateway and RHCL closed two documented RHOAI 3.5 advisories rather than shipping workshop defaults:

1. **Closing Route Hijacking (CVE-2026-13717 / RHOAIENG-80360, CVSS 8.8 High):** Permissive `allowedRoutes.namespaces.from: All` lets any user with edit rights in an unrelated sandbox namespace attach a rogue HTTPRoute to maas-default-gateway and intercept API keys, prompts, and replies. Inspecting every active HTTPRoute parentRef confirmed only two namespaces legitimately attach to maas-default-gateway: `redhat-ai-gateway-infra` (maas-api-route) and `sr-a2-evalhub-maas` (our two model routes). Labeling strictly those two namespaces `maas-gateway-access=true` locks out all other projects. To prove rejection live, we created an unlabeled namespace `rogue-route-test`, attached an HTTPRoute targeting `/v1/chat/completions`, and confirmed the gateway refused it (backed by Kuadrant's `gateway-default-deny` policy; production also limits in-namespace HTTPRoute RBAC to KServe/GitOps):

```text
reason: NotAllowedByListeners
status: "False"
message: hostnames matched parent hostname "", but namespace "rogue-route-test" ...
```

2. **Burst Auth Timeout (RHOAIENG-71638):** RHCL's Kuadrant WASM plugin defaults to a 200 ms `AUTH_SERVICE_TIMEOUT` (deny on failure), which can return HTTP 500/503 under heavy Authorino cache-miss concurrency. We applied Red Hat's documented `AUTH_SERVICE_TIMEOUT: "2s"` workaround on rhcl-operator in `00-operators.yaml` and saw 0 HTTP 5xx responses in our flood tests (without testing the 200 ms default under high-cardinality multi-key cache misses).

```yaml
# 03-kuadrant-and-gateways.yaml (CVE-2026-13717 listener excerpt)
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

### Pinned PostgreSQL 16 With Service CA TLS & hostssl Enforcement

Because maas-api persists API key hashes across namespaces to PostgreSQL 16, leaving `sslmode=disable` contradicts a multi-tenant security build. Turning on `ssl = on` alone is not enough either: the stock image's default `pg_hba.conf` contains `host all all all md5`, so PostgreSQL still silently accepts unencrypted TCP clients.

We pinned PostgreSQL 16 to its exact live digest (`registry.redhat.io/rhel9/postgresql-16@sha256:7ca67079...` — zero `:latest` anywhere) and enforced mandatory certificate-verified TLS without external PKI:

1. Annotated Service/postgres with `service.beta.openshift.io/serving-cert-secret-name: postgres-tls` so OpenShift's Service CA signs a cert for `postgres.redhat-ods-applications.svc`.
2. Added a restricted-v2-safe initContainer (`copy-tls-cert`) copying tls.crt/tls.key into an emptyDir with `chmod 600` plus `strategy: Recreate` for ReadWriteOnce PVC rollouts (because copying happens at pod start, picking up rotated certs requires a pod restart or reloader).
3. Mounted `tls.conf` (`ssl = on`, `hba_file = '/etc/pg-hba/pg_hba.conf'`) at `/opt/app-root/src/postgresql-cfg` and mounted `pg_hba.conf` separately at `/etc/pg-hba` (since `rhel9/postgresql-16` parses every `*.conf` in `postgresql-cfg` as `postgresql.conf`) with `hostnossl all all 0.0.0.0/0 reject` and `hostssl all all 0.0.0.0/0 md5`, keeping `local` Unix sockets for readiness probes.
4. Pointed maas-db-config at `postgres.redhat-ods-applications.svc` with `?sslmode=verify-full&sslrootcert=/var/run/secrets/kubernetes.io/serviceaccount/service-ca.crt`.

Restarting maas-api succeeded cleanly, `pg_stat_ssl` confirmed `2|2` TLS sessions, and a live `PGSSLMODE=disable` TCP probe was actively rejected (Figure 5).

> **Key Takeaway:** Testing CVE-2026-13717 rejection with an unlabeled namespace and enforcing `hostnossl reject` alongside Service CA `verify-full` TLS turns config edits into verified negative-control proofs.

---

## 5. Streaming Token Metering, Subscriptions, & Scoped Tenant Keys

OpenShift AI connects four resources to govern access: OpenShift Groups (`system:authenticated:oauth` for Free vs. `maas-gold-users` for Gold), MaaSModelRef catalog entries, MaaSSubscription quotas plus `priority` tie-breaking (10 Gold beats 0 Free), and MaaSAuthPolicy allowlists (HTTP 403 on disallowed models).

### Two-Layer Streaming Enforcement (stream-usage-enforcer + vLLM Flag)

In `sr-a2-evalhub-maas`, we pinned `llama-32-3b-instruct` (v1alpha2) to its immutable FP16 ModelCar digest (`@sha256:86547525f5ec2f16...`) and set `--enable-force-include-usage` in `VLLM_ADDITIONAL_ARGS`:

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

Inspecting `cm/payload-processing-plugins` in `openshift-ingress` showed Red Hat's **stream-usage-enforcer** plugin active on the gateway request path. Removing `--enable-force-include-usage` from vLLM and running two local 3B streaming calls without `stream_options` still returned HTTP 200 -> **HTTP 429 (Too Many Requests)**. Stream-usage-enforcer already enforces completed streaming accounting at the gateway; `--enable-force-include-usage` stays as Layer 2 defense-in-depth for custom gateway profiles. (Streaming caps were tested on local 3B only, not external NIM streaming — and Section 7 exposes an early-disconnect bypass neither layer stops.)

*(1-GPU SNO note: LLMInferenceService v1alpha2 generated a RollingUpdate Deployment without a Recreate schema knob, so we scaled the prior ReplicaSet to 0 during 1-GPU updates.)*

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

Inspecting the generated Kuadrant `TokenRateLimitPolicy` exposed a key capacity detail:

```text
counters:
- expression: auth.identity.selected_subscription_key
- expression: auth.identity.userid
- limit: 100
  window: 1m
```

Subscriptions bind to an OpenShift Group, **but Limitador meters tokens per `(subscription, userid)` — not as one shared group pool**. Every Free user gets their own 100 tok/1m allowance, preventing one Free user from starving another while meaning 50 concurrent Free users can collectively draw up to 5,000 tok/1m unless capped at the gateway or cluster level.

Opening the admin MaaS governance dashboard confirmed both subscriptions reconciled to Ready (Free at priority 0 with 1 local model; Gold at priority 10 with 2 hybrid models):

![Red Hat OpenShift AI 3.5 MaaS Governance admin dashboard showing maas-free-subscription Ready at priority 0 with 1 model and maas-gold-subscription Ready at priority 10 with 2 models](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/01b-maas-governance-admin.png)

*Figure 3: Admin MaaS governance dashboard confirming `maas-free-subscription` (priority 0, 1 model) and `maas-gold-subscription` (priority 10, 2 models) reconciled to Ready.*

We then minted two 30-day test keys in Gen AI studio -> API keys (`tenant-free-key` and `tenant-gold-key`). The UI defaults to a 90-day ceiling because `Tenant.spec.apiKeys.maxExpirationDays` defaults to 90 when unset (configurable up to 365 days for newly minted keys). In our single-admin lab, admin sat in both groups to mint both keys; production syncs Microsoft Entra ID or LDAP groups via OIDC, with Authorino scoping both model discovery and inference strictly to that allowlist.

![Red Hat OpenShift AI 3.5 API keys dashboard listing active tenant-gold-key and tenant-free-key with 30-day expiration](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/02-maas-api-keys-tiers.png)

*Figure 4: Gen AI studio API keys view listing active 30-day `tenant-gold-key` and `tenant-free-key` credentials scoped to their respective subscriptions.*

> **Key Takeaway:** RHOAI 3.5's stream-usage-enforcer enforces completed streaming accounting at the gateway while `--enable-force-include-usage` backs it up on vLLM, and Limitador meters quotas per user inside each group subscription.

---

## 6. Two External-Routing Surprises (Secret Filtering & Upstream EOL Swaps)

### Surprise #1: Green Control Plane, HTTP 500 Data Plane (The IPP Secret Label)

Our first Gold request to the external model cleared Authorino and Limitador while ExternalProvider reported Ready — yet Envoy returned:

```text
inference error: Internal - authType 'apikey' credentials not found
HTTP=500
```

`Secret/nvidia-nim-api-key` held `api-key` and `payload-processing` had Secret RBAC, but reading `opendatahub-io/ai-gateway-payload-processing` explained the split: `apikey-injection` filters Secrets by one explicit label so it never caches unrelated cluster Secrets in RAM:

```bash
NS=sr-a2-evalhub-maas; S=nvidia-nim-api-key
oc label secret "$S" -n "$NS" inference.llm-d.ai/ipp-managed=true
```

IPP picked up the key with zero pod restarts — and routed our request straight into Surprise #2.

### Surprise #2: Stale Workshop Target (HTTP 410 Gone) & Reasoning-Model Budgets

NVIDIA's API rejected the workshop's original model immediately:

```text
HTTP 410 Gone: The model 'meta/llama-3.3-70b-instruct' has reached its end of life on 2026-08-26T09:00:00Z
```

This was not a sudden outage on a running fleet — it was a stale workshop default past its August 26, 2026 retirement date. Still, it exercised the exact Day-2 decoupling pattern: because clients call our internal alias (`nvidia-llama-33-70b`; in production, use capability aliases like `tier-gold-flagship`), swapping upstream backends only meant editing `spec.targetModel`.

Matching our lab's model-origin choice for non-PRC weights, we pointed `spec.targetModel` at `nvidia/nemotron-3.5-super-vl-120b-a12b` (120B total / 12B active MoE). Applying the 1-line edit reconciled ExternalModel and MaaSModelRef (GovernancePaired) in ~4 seconds with zero pod restarts or client changes:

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

1. **Request Alias vs. Upstream Echo:** Our ExternalModel targets `nvidia/nemotron-3.5-super-vl-120b-a12b`, whereas NVIDIA's backend strips `-vl-` and prepends `private/`, returning `"model": "private/nvidia/nemotron-3.5-super-120b-a12b"` in the response JSON. Parsers or audit logs matching echoed model strings should expect provider-side normalization.
2. **Reasoning Tokens & Change Control:** Even on a one-sentence prompt, Nemotron 3.5 Super spent **190 internal reasoning tokens** plus **41 visible text tokens** (259 total tokens including 28 prompt tokens, `finish_reason: "stop"`). With a tight cap like max_tokens = 60, reasoning exhausts the budget before any visible text appears (`content: null`, `finish_reason: "length"`). In production, a 1-line alias swap is strictly the deployment mechanism — gated behind change-control approval, token-budget canaries, and automated accuracy evals ([Post #03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel)). Note also that `integrate.api.nvidia.com` developer keys are for evaluation only; production attaches paid NVIDIA AI Enterprise, AWS Bedrock, Vertex AI, or Azure OpenAI contracts.

The cluster verification output below confirms all three hardened control-plane seams simultaneously — IPP label plus GovernancePaired, CVE-2026-13717 Gateway Selector, and PostgreSQL 16 live Secret `verify-full` (`2|2` sessions) with plaintext TCP rejection verified:

![Monochrome terminal output showing IPP Secret label true, ExternalModel targetModel Nemotron 120B GovernancePaired, CVE-2026-13717 Gateway Selector true, live Secret verify-full TLS 2 of 2 sessions, and plaintext PGSSLMODE disable rejected true](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/04-ipp-label-and-410-hotswap-cli.png?v=6)

*Figure 5: Live verification of IPP Secret isolation, ExternalModel GovernancePaired status, CVE-2026-13717 Gateway Selector, and PostgreSQL 16 verify-full TLS (2|2 sessions, plaintext TCP rejected).*

> **Key Takeaway:** Decoupling client aliases from vendor model IDs makes upstream retirements a declarative gateway edit, provided production teams gate every swap behind token-budget canaries and automated accuracy evals.

---

## 7. Real-Load Experiments: Early-Disconnect Gap & 3-Arm TTFT Isolation

Six sequential `curl` calls prove wiring, not contention resilience or adversarial streaming behavior. We ran `bench-noisy-neighbor.py` (logging timestamped per-request telemetry to `lab_a2_results.json`) across three controlled tests: (1) **Early Client Disconnect** (10× Free streams closed after 20 SSE chunks); (2) **Completed Streaming Cap, Authz (403), & External 120B** (max_tokens = 1500, verifying `finish_reason: "stop"` and visible text); and (3) **3-Arm TTFT Isolation** (n = 15 Gold calls, max_tokens = 40, persistent TLS keep-alive, 4-worker Free flood in a separate OS subprocess to remove Python GIL bias) comparing Solo vs. Pre-Exhausted Edge-Only Flood (0 Free 200s) vs. Window-Reset Flood.

Here is the monochrome scorecard printed directly from `lab_a2_results.json`:

![Monochrome terminal scorecard showing completed streaming 200 to 429, early abort 10 of 10 HTTP 200 gap, 403 denials, External 120B 259 tokens, and 3-arm TTFT isolation 80.3 ms solo vs 98.1 ms edge-only vs 101.2 ms window reset](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/03-maas-429-vs-200-hybrid-proof.png?v=7)

*Figure 6: Verified-TLS governance scorecard from `lab_a2_results.json` proving the 10/10 early-disconnect bypass, non-empty 120B output, and 3-arm TTFT isolation across solo, edge-only, and window-reset floods.*

The table below summarizes all measured outcomes (n = 15 Gold requests at max_tokens = 40, temperature = 0.0, persistent verified Ingress CA TLS, 4 separate-process Free flood workers):

| Test Scenario | Tier & Target | Result | Latency / Tokens |
| :--- | :--- | ---: | ---: |
| **Early Disconnect** *(10× closed at 20 chunks)* | FREE -> Local 3B | 10/10 HTTP 200 · 0 × 429 | 200 chunks + ~460 prompt tok |
| **Completed Stream #1 -> #2** *(no `stream_options`)* | FREE -> Local 3B | HTTP 200 -> HTTP 429 | 107 tok -> 66.8 ms edge reject |
| **Unauthorized External & Forged Key** | FREE -> 120B / BAD | HTTP 403 / 403 | Rejected at Authorino |
| **External Hybrid Route** *(max_tokens=1500)* | GOLD -> NIM 120B | HTTP 200 (`stop`) | 259 tok (190 think + 41 text) |
| **Arm 1 — Gold Solo Baseline** *(0 Free load)* | GOLD -> Local 3B | 15/15 HTTP 200 | 80.3 ms p50 · 106.5 ms max |
| **Arm 2 — Edge-Only Flood** *(0 Free 200 · 649 × 429)* | GOLD -> Local 3B | 15/15 HTTP 200 · 0 5xx | 98.1 ms p50 (+17.8 ms) · 121.5 ms max |
| **Arm 3 — Window-Reset Flood** *(4 Free 200 · 605 × 429)* | GOLD -> Local 3B | 15/15 HTTP 200 · 0 5xx | 101.2 ms p50 (+20.9 ms) · 165.8 ms max |

Three empirical findings stand out immediately from those raw timestamps:

1. **Early-Disconnect Streaming Gap (10/10 HTTP 200):** Closing the TCP socket after 20 SSE chunks bypassed Limitador all 10 times — burning 200 chunks plus ~460 prompt tokens against a 100-token Free bucket — because the final `usage` chunk never arrived before disconnect. The next completed stream (107 tokens) hit HTTP 429 immediately. Close this gap by pairing `TokenRateLimitPolicy` with a **request-rate cap (`RateLimitPolicy`, requests/minute)** ahead of token accounting.
2. **Isolating the +17.8 ms Median Lift (Gateway Edge CPU, Not GPU):** In Arm 2, zero Free calls reached vLLM (0 × 200, 649 × 429 at 78.2 ms p50), yet Gold median TTFT still rose **+17.8 ms** (80.3 -> 98.1 ms). That isolates the steady-state tax to **Envoy, Authorino, and Limitador edge-CPU contention** on our shared 8 vCPU host (~30 req/s of TLS, auth, and rate-limit checks). In production, pin gateway and Kuadrant HA replicas onto dedicated infra nodes with Authorino caching.
3. **Why Four Requests Slipped Through (And Exact GPU Overlap):** In Arm 3, timestamps recorded all 4 Free workers slipping past the empty window at `t = 0.09 s`, followed by 605 consecutive HTTP 429s (size buckets with `concurrency × max_tokens` headroom for post-response debiting). During that 2–3 second GPU overlap, Gold Call #1 (`t = 0.60 s`) spiked to **165.8 ms** and Call #2 (`t = 2.21 s`) to **148.7 ms**, then Call #3 (`t = 3.76 s`) returned to **96.5 ms** (matching Arm 2's 98.1 ms edge-only baseline; overall p50 101.2 ms, only +3.1 ms above Arm 2). Hardware isolation for admitted bursts requires dedicated GPU pools or MIG slices.

> **Production Guardrails Beyond This Benchmark**
>
> - **Gold-to-Cloud Data Sovereignty:** Gold users authorized for external models can still send confidential prompts off-cluster unless DLP fronts external routes — covered with NVIDIA NeMo Guardrails in [Post #07](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7).
> - **Declarative GitOps & High Availability:** Flat numbered YAMLs (00–07) keep CRDs readable here; production packages them as Kustomize overlays under OpenShift GitOps (Argo CD), swaps the status shim for MetalLB or F5/HAProxy, runs HA Kuadrant/PostgreSQL on dedicated infra nodes, and attaches corporate OIDC groups.

### Day-0 Production Checklist

1. **Pin operators and images:** Lock startingCSV with Manual approval on RHOAI/LWS/RHCL and pin both ModelCar and PostgreSQL images to immutable `@sha256` digests.
2. **Close gateway route hijacking and auth timeouts:** Enforce allowedRoutes Selector (CVE-2026-13717 / RHOAIENG-80360), verify an unlabeled namespace fails with NotAllowedByListeners, and set AUTH_SERVICE_TIMEOUT=2s (RHOAIENG-71638).
3. **Require verified PostgreSQL TLS:** Enable ssl = on, hostnossl reject, and OpenShift Service CA verify-full TLS (plus a pod-restart or reloader workflow for cert rotation).
4. **Layer request-rate caps over token quotas:** Pair TokenRateLimitPolicy (sizing for per-user buckets and trailing-edge overshoot) with a RateLimitPolicy to close early-disconnect streaming abuse, keeping `--enable-force-include-usage` behind stream-usage-enforcer.
5. **Respect support boundaries and change control:** Treat Core MaaS as GA while gating External Models (Technology Preview) behind change-control approval, token-budget canaries, and Post #03 accuracy evaluations.

> **Key Takeaway:** Controlled 3-arm testing separated gateway edge-CPU contention (+17.8 ms p50) from brief window-reset GPU overlap (165.8 ms peak) while proving that closing the early-disconnect streaming gap requires layering request-rate caps alongside token limits.

---

## What's Next & Join the Conversation

With multi-tenant identity, CVE-2026-13717 isolation, PostgreSQL hostssl TLS, and streaming/noisy-neighbor mechanics verified empirically, one gate remains before trusting either model in production: how accurate is our local 3B model on regional language tasks, and where does our 8 GB GPU hit its concurrency SLA ceiling?

In **[Post #03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel)**, we wire GA EvalHub v1 and MLflow 3.14 into this gateway, compare local 3B against external 120B on Taiwan Traditional Chinese TMMLU+ law questions, and map the concurrency SLA curve before translating the method to multi-GPU clusters.

Have you tested early-disconnect streaming behavior or separated gateway CPU overhead from GPU queue latency on your own AI gateway? Share your field notes in the comments.

**Series Navigation:** **[<- Previous: Post #01 — OpenShift AI 3.5 on an 8 GB GPU](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5)** · *Part 02 (You are here)* · **[Next: Post #03 — EvalHub, Taiwan TMMLU+, & Concurrency SLAs ->](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel)**

### Full Retina Edition & Declarative Manifests
- **Full Retina Edition (GitHub Pages):** [Governing Hybrid AI on OpenShift AI 3.5: MaaS Token Limits, Gateway API, & Hybrid Routing](https://michlin0825.github.io/showroom-to-bare-metal/track-a/02-maas-hybrid-governance/)
- **Reproducible Code & Manifests:** All modular, zero-API-key YAML manifests (00–07; throwaway local lab DB password only), `demo-maas-enforcement.sh`, `bench-noisy-neighbor.py`, and raw timestamped `lab_a2_results.json` telemetry live in **[`manifests/lab-a2/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a2)**.
