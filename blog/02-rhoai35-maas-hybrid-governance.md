---
title: "Where Token Limits Break: Governing Hybrid AI on OpenShift AI 3.5"
published: true
description: "Multi-tenant Model-as-a-Service (MaaS) on on-prem OpenShift AI 3.5.7: CVE-2026-13717 Gateway Selector, PostgreSQL 16 hostssl TLS, 10/10 early-disconnect gap + RateLimitPolicy test, and three-way latency isolation (Authorino 2,777m CPU)."
tags: openshift, ai, kubernetes, devops
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/02-cover.png?v=6
---

Serving one unauthenticated model on a local GPU is a fine demo, not an enterprise AI platform. The moment multiple teams share a cluster, platform engineers have to contain noisy-neighbor floods, close gateway route-hijacking exposures, and verify where streaming token limits hold — and where they break.

In this walkthrough, we hardened a multi-tenant **Model-as-a-Service (MaaS)** gateway on on-premises **Red Hat OpenShift AI (RHOAI) 3.5.7**, serving local 3B and external 120B models behind one endpoint. Completed streams hit our 100-token Free cap with HTTP 429 while Gold held 15/15 HTTP 200 under flood, then we tried to break it in Section 7. Clients that disconnected early bypassed the cap 10 times out of 10 until a 5-req/min request-count RateLimitPolicy cut that exposure to 5. The flood also added 17.8 ms to Gold's median response time, and pod CPU readings point to Authorino, the gateway's auth service, not the GPU.

*(Part 02 of our ["Showroom to Bare Metal"](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) series — written to stand completely on its own.)*

---

## 1. From Single-Model Demo to Multi-Tenant Hybrid Governance

Handing teams direct GPU URLs and raw cloud API keys fails fast: runaway scripts saturate GPUs, unmanaged keys drive surprise bills, and vendor retirements break apps across teams. Enterprises need one internal OpenAI-compatible URL combining zero-egress local GPUs with governed external frontier models so developers never hold raw provider keys.

Behind one RHOAI 3.5 MaaS Gateway, we paired local Llama-3.2-3B-Instruct — served via llm-d, the Kubernetes-native vLLM serving stack that MaaS requires even on one GPU — with an external 120B NVIDIA NIM model. The external route keeps its catalog alias `nvidia-llama-33-70b` while forwarding upstream to Nemotron 3.5 Super 120B, covered in Section 6:

- **Free Sandbox Tier:** Local 3B GPU only at 100 tokens per minute, returning HTTP 429 on bursts and HTTP 403 on external models.
- **Gold Production Tier:** 20,000 tokens per minute local plus 10,000 tokens per minute to our external 120B backend.

> **On-Premises Testbed at a Glance**
>
> - **Hardware & Minimum-Size Disclosure:** One Minisforum MS-01 running Single-Node OpenShift (SNO) 4.20.43 and RHOAI 3.5.7 on eus-3.5 inside Free ESXi 8: 8 vCPU, 52 GB RAM, one 8 GB / 50 W RTX A1000, and `platform: none` with no cloud load-balancer integration — well below Red Hat's 32 CPU / 128 GiB SNO minimum.
> - **Series Continuity:** Adapted from Red Hat's showroom repo `rhpds/redhat-ai-inference`, this post layers llm-d and MaaS governance onto [Post #01](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5); [Post #03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel) adds automated evaluation and concurrency SLAs.

Here is the finished RHOAI 3.5 Subscriptions view we build and stress-test below:

![Red Hat OpenShift AI 3.5 MaaS Subscriptions view showing Free tier at 100 tokens per minute on local llama-32-3b-instruct and Gold tier with 20,000 tokens per minute local plus 10,000 tokens per minute external](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/01-maas-governance-hero.png)

*Figure 1: RHOAI 3.5 Subscriptions separating Free (100 tok/1m local) from Gold (20,000 tok/1m local, 10,000 tok/1m external) behind one gateway.*

Before diving into manifests, here is what held and broke under live stress testing, with full evidence in Section 7:

| Stress Test | Result | Engineering Takeaway |
| :--- | :--- | :--- |
| **Completed Streams & Auth** | Held: HTTP 200 to 429; 403 on bad or external key | Gateway metering and tier isolation hold on normal requests. |
| **Early Client Disconnects** | Broke: 10/10 HTTP 200 past 100-tok cap | Aborted streams skip the usage chunk; a RateLimitPolicy cut exposure to 5/10. |
| **Free Flood vs. Gold SLA** | +17.8 ms Gold p50; 0 Free hits on GPU | Pod CPU points to Authorino at 2,777m, not GPU queuing. |
| **CVE-2026-13717 & PG TLS** | Held: rogue route rejected; DB TLS verify-full | Negative-control tests prove route and database locks hold on the wire. |

With the scorecard upfront, let's trace how Gateway API wires those enforcement points together.

---

## 2. Plain-English Architecture: Why Gateway API & How a Request Travels

Classic OpenShift Routes forward paths and TLS, whereas AI governance must inspect JSON bodies, count streaming Server-Sent Events (SSE) tokens, and inject external API keys on egress. OpenShift AI 3.5 therefore uses Kubernetes **Gateway API** backed by Envoy and Istio so platform teams own one maas-default-gateway in `openshift-ingress` while ML teams attach models via HTTPRoutes. Compared with [Post #01](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5)'s plain ClusterIP front door, this build deploys MaaS, llm-d, Kuadrant gateway policies — shipped as Red Hat Connectivity Link, or RHCL — and Service CA `hostssl` TLS to PostgreSQL 16.

![Hybrid MaaS Governance Architecture on On-Premises OpenShift 4.20 SNO and RHOAI 3.5.7 showing scoped keys, CVE-2026-13717 Gateway Selector, Kuadrant plus IPP stream-usage, pinned local 3B vLLM, external NIM 120B, and hostssl PostgreSQL 16](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/00-architecture-diagram.png?v=9)

*Figure 2: Hybrid MaaS pipeline on OpenShift 4.20 SNO pairing maas-default-gateway, CVE-2026-13717 Selector, Authorino, Limitador, IPP, local 3B vLLM, external NIM 120B, and hostssl PostgreSQL 16.*

Follow one request across Figure 2. A Bearer key enters maas-default-gateway over the reencrypt Route, which terminates edge TLS and re-encrypts to Envoy, covered in Section 4. Authorino checks the key and model allowlist for HTTP 403 enforcement, and Limitador checks remaining token budget for HTTP 429 enforcement. Inference Payload Processing, or IPP, then runs `stream-usage-enforcer` or injects cluster-owned external keys before forwarding to vLLM or NVIDIA NIM.

Two boundaries stay clear: TelemetryPolicy emits `cost_center`, `subscription`, `model`, and `user` Prometheus labels for showback, while PostgreSQL 16 stores only key hashes and expirations — never prompts or replies. A component-by-namespace map sits in the repository README linked at the end.

---

## 3. Cluster Schemas, Support Tiers, & Operator Pinning

Upstream workshops often track early-access builds like 3.6.0-ea.2, whereas enterprises standardize on Extended Update Support via eus-3.5. This cluster originally used Operator Lifecycle Manager Subscriptions on Automatic approval before pinning exact ClusterServiceVersion operator manifests manually in Post #01; cold-booting it triggered a silent upgrade from **3.5.6 to 3.5.7**. We locked exact CSVs — `rhods-operator.3.5.7`, `leader-worker-set.v1.1.1`, and `rhcl-operator.v1.4.3` — with `installPlanApproval: Manual` in `00-operators.yaml`.

Enterprise design reviews also separate **Generally Available (GA)** capabilities from **Technology Preview (TP)** features in RHOAI 3.5:

| Capability in RHOAI 3.5 | Support Tier | Architecture Implication |
| :--- | :--- | :--- |
| **Core MaaS (Gateway, Subscriptions, Quotas, API Keys)** | GA (since 3.4) | Production-supported multi-tenant governance and self-service key plane. |
| **KServe, Gateway API, LLMInferenceService, & RHCL** | GA | Production-supported serving and Kuadrant policy foundation. |
| **MaaS vLLM Runtime & Multi-Tenant Observability** | Technology Preview | Validate streaming metering and dashboards before broad rollout. |
| **External Models & Multi-Provider Passthrough** | Technology Preview | Not SLA-backed for production critical paths yet; confirm GA roadmap. |

A quick `oc explain` check against the cluster also exposed four schema shifts between early-access workshops and RHOAI 3.5:

| Governance Layer | Upstream Workshop (3.6-ea) | RHOAI 3.5 (eus-3.5) |
| :--- | :--- | :--- |
| **Enable MaaS in DataScienceCluster** | `kserve.modelsAsService` | Rejected; use `aigateway.modelsAsAService: Managed`. |
| **Local llm-d Serving CRD** | LLMInferenceService v1alpha1 | `serving.kserve.io/v1alpha2`; pass vLLM flags via `VLLM_ADDITIONAL_ARGS`. |
| **External Model CRD** | `maas.opendatahub.io/v1alpha1` | You author `maas.opendatahub.io/v1alpha1`, and the controller generates the `inference.opendatahub.io/v1alpha1` object that Envoy IPP reads. |
| **Catalog Binding (MaaSModelRef)** | Local KServe only | `spec.modelRef.kind` accepts both LLMInferenceService and ExternalModel. |

Checking support tiers and schemas before applying manifests prevents silent field drops and keeps Technology Preview features distinct from GA Core MaaS.

---

## 4. Hardening On-Premises Ingress, CVE-2026-13717, & PostgreSQL hostssl TLS

Running RHOAI, Kuadrant, MaaS, and PostgreSQL on 8 vCPUs with 7,500m allocatable pushes default requests past 95%. We keep reusable patterns — five DataScienceCluster modules and one shared gateway — while lowering lab CPU requests to 25m–50m to reclaim over 1.1 vCPU; production keeps HA defaults.

### On-Premises Ingress Without a Cloud Load Balancer

On cloud OpenShift, maas-default-gateway provisions an NLB that writes `status.loadBalancer.ingress`, which maas-api watches before marking the tenant ready. On `platform: none`, `svc/maas-default-gateway-data-science-gateway-class` stays `<pending>` even while Envoy is healthy. Production deploys MetalLB or F5/HAProxy declaratively; on our single-IP SNO lab, we added an HTTPS reencrypt Route at `maas.apps.ai.lab.local` and patched that hostname once into Service status — strictly a lab shim, since Kubernetes can clear manual status entries on recreate:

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

Hardening maas-default-gateway and RHCL closed two documented RHOAI 3.5 advisories:

1. **Closing Route Hijacking — CVE-2026-13717 / RHOAIENG-80360, CVSS 8.8 High:** Permissive `allowedRoutes.namespaces.from: All` lets any user with edit rights in an unrelated namespace attach a rogue HTTPRoute to maas-default-gateway and intercept API keys, prompts, and replies. Inspecting every active HTTPRoute `parentRef` confirmed only two namespaces legitimately attach: `redhat-ai-gateway-infra` for maas-api-route and `sr-a2-evalhub-maas` for our two model routes. Labeling strictly those two namespaces `maas-gateway-access=true` locks out every other project. To prove rejection live, we created an unlabeled namespace `rogue-route-test`, attached an HTTPRoute targeting `/v1/chat/completions`, and confirmed refusal alongside Kuadrant's `gateway-default-deny` policy; production also restricts in-namespace HTTPRoute RBAC to KServe and GitOps:

```text
reason: NotAllowedByListeners
status: "False"
message: hostnames matched parent hostname "", but namespace "rogue-route-test" ...
```

2. **Burst Auth Timeout — RHOAIENG-71638:** Envoy's Kuadrant WASM filter times out Authorino lookups after 200 ms and fails closed with HTTP 500/503 whenever uncached bursts slow auth down. We applied Red Hat's documented `AUTH_SERVICE_TIMEOUT: "2s"` workaround on rhcl-operator in `00-operators.yaml` and saw zero HTTP 5xx responses across our flood tests, without re-testing the 200 ms default under multi-key cache misses.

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

Because maas-api persists API key hashes across namespaces to PostgreSQL 16, leaving `sslmode=disable` contradicts a multi-tenant security build. Turning on `ssl = on` alone is not enough either: the stock image's default `pg_hba.conf` contains `host all all all md5`, so PostgreSQL still accepts unencrypted TCP clients.

We pinned PostgreSQL 16 to its exact live digest `registry.redhat.io/rhel9/postgresql-16@sha256:7ca67079...` and enforced certificate-verified TLS via OpenShift's Service CA. OpenShift's restricted-v2 random UID cannot read a root-owned 0600 Secret, so initContainer `copy-tls-cert` copies the key into `emptyDir` with `chmod 600`; because the copy runs at pod start, cert rotation requires a pod restart or reloader. Separate config mounts enforce `hostnossl` rejection on plaintext TCP while maas-db-config connects with `sslmode=verify-full` against `service-ca.crt` — the four-step YAML setup sits in the lab README at the end of this post.

Restarting maas-api succeeded cleanly, `pg_stat_ssl` returned `2|2` — two of two active sessions encrypted — and a live `PGSSLMODE=disable` TCP probe was rejected, shown in Figure 3.

> **Key Takeaway:** Negative-control testing for CVE-2026-13717 and PostgreSQL `hostnossl reject` turns config edits into verified proofs.

---

## 5. Streaming Token Metering, Subscriptions, & Scoped Tenant Keys

OpenShift AI connects four resources to govern access: OpenShift Groups separating `system:authenticated:oauth` for Free from `maas-gold-users` for Gold, MaaSModelRef catalog entries, MaaSSubscription quotas, and MaaSAuthPolicy allowlists. MaaSSubscription uses `priority` tie-breaking where Gold's 10 beats Free's 0 when a user sits in both groups, while MaaSAuthPolicy returns HTTP 403 on disallowed models.

### Two-Layer Streaming Enforcement: Gateway Plugin & vLLM Flag

In `sr-a2-evalhub-maas`, we pinned `llama-32-3b-instruct` on v1alpha2 to its immutable FP16 ModelCar OCI weight image digest `@sha256:86547525f5ec2f16...` and set `--enable-force-include-usage` in `VLLM_ADDITIONAL_ARGS`:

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

OpenAI streams omit token totals by default; `stream-usage-enforcer` injects `include_usage` so vLLM appends the final usage chunk. Inspecting `cm/payload-processing-plugins` in `openshift-ingress` showed Red Hat's **stream-usage-enforcer** plugin active on the gateway request path. Removing `--enable-force-include-usage` from vLLM and running two local 3B streaming calls without `stream_options` still returned HTTP 200 followed by **HTTP 429**. Gateway injection already enforces completed streaming accounting; `--enable-force-include-usage` stays as Layer 2 defense-in-depth for custom gateway profiles. We tested streaming caps on local 3B only, not external NIM streaming, and Section 7 exposes an early-disconnect bypass neither layer stops.

On a 1-GPU SNO host, LLMInferenceService v1alpha2 defaults to RollingUpdate with no Recreate knob, which deadlocks updates waiting for a second GPU — so we scaled the old ReplicaSet to 0 before updating.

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

Subscriptions bind to an OpenShift Group, **but Limitador meters tokens per `(subscription, userid)` — not as one shared group pool**. Every Free user gets an individual 100 tok/1m allowance, preventing one Free user from starving another while meaning 50 concurrent Free users can collectively draw up to 5,000 tok/1m unless capped at the gateway or cluster level.

Both subscriptions reconciled to Ready in the admin governance console — Free at priority 0 with one local model and Gold at priority 10 with two hybrid models — and we minted 30-day `tenant-free-key` and `tenant-gold-key` credentials in Gen AI studio. The UI caps keys at 90 days by default via `Tenant.spec.apiKeys.maxExpirationDays`, up to 365 days; in production, Entra ID or LDAP groups sync through OIDC so Authorino scopes discovery and inference strictly to each tenant's allowlist.

> **Key Takeaway:** RHOAI 3.5's stream-usage-enforcer covers completed streams at the gateway, `--enable-force-include-usage` backs it up on vLLM, and Limitador meters quotas per user inside each group.

---

## 6. Two External-Routing Surprises: Secret Filtering & Upstream EOL Swaps

### Surprise #1: Green Control Plane, HTTP 500 Data Plane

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

IPP picked up the key with no pod restarts — and routed our request straight into Surprise #2.

### Surprise #2: Stale Workshop Target & Reasoning-Model Budgets

NVIDIA's API rejected the workshop's original model immediately:

```text
HTTP 410 Gone: The model 'meta/llama-3.3-70b-instruct' has reached its end of life on 2026-08-26T09:00:00Z
```

This was not a sudden outage on a running fleet — it was a stale workshop default past its August 26, 2026 retirement date. Still, it exercised the exact Day-2 decoupling pattern: because clients call our internal alias `nvidia-llama-33-70b` — or capability aliases like `tier-gold-flagship` in production — swapping upstream backends only meant editing `spec.targetModel`.

Matching our lab's model-origin choice for non-PRC weights, we pointed `spec.targetModel` at `nvidia/nemotron-3.5-super-vl-120b-a12b`, a 120B total / 12B active MoE model. Applying the 1-line edit reconciled ExternalModel and MaaSModelRef to `GovernancePaired` — catalog entry linked to gateway policy — in roughly 4 seconds with no pod restarts or client changes:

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

Calling that updated model surfaced a reasoning-token budget trap. Even on a one-sentence prompt, Nemotron 3.5 Super spent **190 internal reasoning tokens** plus **41 visible text tokens** — 259 total including 28 prompt tokens with `finish_reason: "stop"`. With a tight cap like max_tokens = 60, internal reasoning exhausts the budget before visible text appears, returning `content: null` and `finish_reason: "length"`. In production, a 1-line alias swap stays strictly the deployment mechanism behind change-control approval, token-budget canaries, and [Post #03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel) accuracy evals. Developer keys for `integrate.api.nvidia.com` are for evaluation only; production attaches paid NVIDIA AI Enterprise, AWS Bedrock, Vertex AI, or Azure OpenAI contracts.

The verification output below confirms all three hardened control-plane seams at once: IPP Secret isolation and GovernancePaired status, the CVE-2026-13717 Gateway Selector, and PostgreSQL 16 verify-full TLS across 2 of 2 active sessions with plaintext TCP rejected:

![Monochrome terminal output showing IPP Secret label true, ExternalModel targetModel Nemotron 120B GovernancePaired, CVE-2026-13717 Gateway Selector true, live Secret verify-full TLS 2 of 2 sessions, and plaintext PGSSLMODE disable rejected true](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/04-ipp-label-and-410-hotswap-cli.png?v=6)

*Figure 3: Live verification of IPP Secret isolation, ExternalModel GovernancePaired status, CVE-2026-13717 Gateway Selector, and PostgreSQL 16 verify-full TLS across 2 of 2 sessions with plaintext TCP rejected.*

---

## 7. Real-Load Experiments: Early-Disconnect Gap & Three-Way Latency Test

Six `curl` checks prove wiring, not contention or adversarial streaming. Using `bench-noisy-neighbor.py` (`lab_a2_results.json`, verified TLS, 15 Gold calls, max_tokens = 40, temp = 0.0, 4 Free workers), we measured Time-to-First-Token, or TTFT, across three arms. Solo runs Gold alone; Edge-Only starts after Free's cap is exhausted so zero Free calls reach vLLM; Window-Reset starts on a fresh 1-minute bucket so four Free workers race onto the GPU together.

| Test Scenario | Tier & Target | Result | TTFT / Tokens |
| :--- | :--- | ---: | ---: |
| **Early Disconnect** (10×20 chunks) | FREE -> Local 3B | 10/10 HTTP 200 · 0 × 429 | 200 chunks + ~460 prompt tok |
| **Early Disconnect + RLP** (5/1m) | FREE -> Local 3B | 5 × 200 · 5 × 429 | Aborted tokens still uncounted |
| **Completed Stream #1 -> #2** | FREE -> Local 3B | HTTP 200 -> HTTP 429 | 107 tok -> 66.8 ms reject |
| **Unauthorized & Forged Key** | FREE -> 120B / BAD | HTTP 403 / 403 | Rejected at Authorino |
| **External Hybrid Route** (cap 1500) | GOLD -> NIM 120B | HTTP 200 (`stop`) | 259 tok: 190 think + 41 text |
| **Arm 1 — Gold Solo** | GOLD -> Local 3B | 15/15 HTTP 200 | 80.3 ms p50 · 106.5 ms max |
| **Arm 2 — Edge-Only** (0 OK, 649×429) | GOLD -> Local 3B | 15/15 HTTP 200 · 0 5xx | 98.1 ms p50 (+17.8 ms) · 121.5 ms max |
| **Arm 3 — Window-Reset** (4 OK, 605×429) | GOLD -> Local 3B | 15/15 HTTP 200 · 0 5xx | 101.2 ms p50 (+20.9 ms) · 165.8 ms max |

Three findings stand out:

1. **Early-Disconnect Gap — 10/10 HTTP 200; 5/10 With RateLimitPolicy:** Closing TCP after 20 SSE chunks — roughly 20 output tokens per call — bypassed Limitador 10 of 10 times, spending 200 chunks plus ~460 prompt tokens past our 100-token cap because no usage chunk arrived. A normal 107-token stream then returned HTTP 200, filled the bucket, and triggered HTTP 429 on the next call. Adding a live RateLimitPolicy (`07b-free-early-abort-rlp.yaml`, 5 req/1m, Enforced=True) capped the loop to `[200×5, 429×5]` per Free user via `selected_subscription_key` and `userid`, though aborted tokens remain uncounted.
2. **Isolating +17.8 ms — Authorino at 2,777m CPU, Not GPU:** In Arm 2, zero Free calls reached vLLM across 649 rejects at 78.2 ms p50, yet Gold TTFT rose **+17.8 ms** from 80.3 to 98.1 ms, ruling out GPU queuing. In a separate 33s flood with 4 admitted calls and 962 rejects (`lab_a2_evidence_extras.json`), `oc adm top pod` showed **Authorino surging 4m -> 2,777m** — 2.78 vCPUs, 37% of host — vs. Envoy 102m, Router 81m, and Limitador 6m. Every reject still runs Authorino auth and Common Expression Language policy checks; production puts HA Authorino and Envoy on infra nodes with auth caching.
3. **Window-Reset Race & Post-Response Overshoot:** In Arm 3, all four Free workers passed the empty bucket at t = 0.09 s before 605 HTTP 429s. Because Limitador debits tokens only after a response finishes, all four concurrent calls saw a zero counter; leave concurrency × max_tokens headroom for that post-response overshoot. Gold Call #1 spiked to **165.8 ms** during that 2–3 s overlap before returning to **96.5 ms** by Call #3; true isolation requires dedicated GPUs or MIG.

Figure 4 traces all three metering paths:

![Three-lane sequence diagram comparing normal SSE stream metering (HTTP 200 to 429), early client disconnect after 20 chunks bypassing Limitador 10 of 10 times, and 4 concurrent Free workers passing an empty 1-minute bucket before post-response debiting](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/06-streaming-disconnect-and-race.png?v=1)

*Figure 4: Normal SSE token billing vs. early-disconnect bypass (10/10 HTTP 200) and 4-worker post-response race — why request-count RateLimitPolicy and bucket headroom are mandatory.*

Figure 5 pairs Gold TTFT with separate-run pod CPU:

![Two-panel chart pairing Gold median TTFT rising from 80.3 ms solo to 98.1 ms edge-only and 101.2 ms window-reset alongside separate-run pod CPU (4 admitted, 962 rejected) showing Authorino surging to 2,777m while Envoy hits 102m and Limitador 6m](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/05-maas-flood-authorino-cpu-chart.png?v=5)

*Figure 5: Gold median TTFT under Free flood (left) beside separate-run pod CPU (4 admitted, 962 rejected) pointing to Authorino at 2,777m (right).*

> **Production Guardrails Beyond This Benchmark**
>
> - **Cloud Data Sovereignty:** External-authorized Gold users can still send confidential prompts off-cluster without egress DLP, covered with NeMo Guardrails in [Post #07](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7).
> - **GitOps & HA:** Package these YAMLs in OpenShift GitOps, replace the status shim with MetalLB or F5/HAProxy, run HA Kuadrant and PostgreSQL on infra nodes, and sync OIDC groups.

### Day-0 Production Checklist

1. **Pin versions & DB TLS:** Lock Manual `startingCSV` on RHOAI, LeaderWorkerSet, and RHCL, pin `@sha256` digests, and enforce `hostnossl` reject with verify-full TLS.
2. **Lock the gateway:** Enforce `allowedRoutes` Selector for CVE-2026-13717, verify NotAllowedByListeners, and set `AUTH_SERVICE_TIMEOUT=2s`.
3. **Layer request caps:** Size token buckets for post-response overshoot, add RateLimitPolicy for early disconnects, and gate External Models behind Post #03 evals.

---

## What's Next & Join the Conversation

With multi-tenant identity, CVE-2026-13717 isolation, PostgreSQL hostssl TLS, and streaming mechanics verified, one gate remains: how accurate is our local 3B model on regional language tasks, and where does our 8 GB GPU hit its concurrency SLA ceiling?

In **[Post #03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel)**, we wire GA EvalHub v1 and MLflow 3.14 into this gateway, compare local 3B against external 120B on Taiwan Traditional Chinese TMMLU+ law questions, and map the concurrency SLA curve before translating the method to multi-GPU clusters.

Have you tested early-disconnect streaming behavior or separated gateway CPU overhead from GPU queue latency on your own AI gateway? Share your field notes in the comments.

**Series Navigation:** **[<- Previous: Post #01 — OpenShift AI 3.5 on an 8 GB GPU](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5)** · *Part 02 (You are here)* · **[Next: Post #03 — Where AI Readiness Gates Fail on OpenShift AI 3.5 ->](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel)**

### Full Retina Edition & Declarative Manifests
- **Full Retina Edition (GitHub Pages):** [Where Token Limits Break: Governing Hybrid AI on OpenShift AI 3.5](https://michlin0825.github.io/showroom-to-bare-metal/track-a/02-maas-hybrid-governance/)
- **Reproducible Code & Manifests:** All zero-API-key YAML manifests (`00`–`07b`; throwaway local lab DB password only), `demo-maas-enforcement.sh`, `bench-noisy-neighbor.py`, `lab_a2_results.json`, and `lab_a2_evidence_extras.json` live in **[`manifests/lab-a2/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a2)**.
