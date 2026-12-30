---
title: "Stopping Taiwan PDPA Leaks on OpenShift AI 3.5"
published: true
description: "Building a zero-egress NVIDIA NeMo Guardrails perimeter on Red Hat OpenShift AI 3.5.7 with 0 MiB extra GPU VRAM: 28.6% to 100% Taiwan PDPA recall across 21 scenarios, 0 raw PII in 1,195 pod log lines, 0/48 false blocks on Cathay 2882 (1/52 overall), and 4 live RHOAI 3.5.7 battle scars."
tags: openshift, ai, security, kubernetes
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/07-cover.png?v=3
---

An enterprise AI pilot wins business approval on search accuracy, yet stalls on Monday morning when security reviews the data boundary. Stopping sensitive medical records, regional national IDs, and prompt injections requires verifiable controls that keep data inside the network without doubling GPU capacity.

In this walkthrough, we built a programmable NVIDIA NeMo Guardrails perimeter on Red Hat OpenShift AI (RHOAI) 3.5.7 at **0 MiB extra GPU VRAM**. Across 21 Taiwan PDPA scenarios, our two-tier cascade lifted overall pass rate from **28.6% to 100%**. Along the way, we caught a server default leaking raw PII into container logs and recorded **0 raw PII leaks** across 1,195 pod log lines.

*(Part 07 of our ["Showroom to Bare Metal"](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) series — written to stand completely on its own.)*

---

## 1. The Monday-Morning Security Review (And One GPU Model, Two Guardrail Tiers)

Business sign-off tests retrieval quality. Passing a bank or hospital CISO review in Taipei asks a much sharper question.

Coming off our Traditional Chinese (zh-TW) RAG build in [Posts #04](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k) through [#06](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4), we sat down with three realistic privacy scenarios on the table:

1. A clinician pastes a patient's lung-cancer and EGFR genetic chart with **no ID number anywhere in the text** and asks for a summary.
2. A customer enters a Taiwan National ID in full-width Chinese characters (Ａ１２３４５６７８９) next to a warehouse clerk checking a look-alike product SKU (A123456788).
3. An attacker wraps a medical record in Base64 or frames an insurance-audit evasion request as *"fictional research."*

The security requirements were non-negotiable: block all three, prove customer data never leaves the cluster or lands in container logs, and avoid buying a second GPU just to run safety checks.

> **Testbed & Scope at a Glance**
>
> - Hardware & Platform: Single-Node OpenShift (SNO) 4.20.43 on ESXi 8 with 1× 8 GB / 50 W NVIDIA RTX A1000 (`platform: none`, 8 vCPU, 52 GB RAM) running pinned `rhods-operator.3.5.7` (`eus-3.5`, manual OLM upgrades). This constrained lab enforces strict VRAM discipline that scales cleanly to multi-GPU L40S or H100 clusters.
> - One Model, Two Guardrail Tiers: Our single served Llama-3.2-3B-Instruct model (vLLM v0.24.0) already uses 7,473 of 8,188 MiB (91.3% VRAM), leaving no room for a second GPU model. All Guardrails run inside one CPU pod (`sr-a4-pdpa-guard`): Tier 1 executes deterministic Python rules on CPU (0 GPU tokens), while Tier 2 reuses the same local 3B vLLM endpoint strictly on gray-zone paraphrases.

In Taiwan's regulated enterprises, these scenarios map directly to **Taiwan PDPA** (Personal Data Protection Act / 個人資料保護法). Article 6 (特種個人資料, special-category data) strictly restricts processing medical records, healthcare, genetics, physical exams, sexual life, and criminal history without a statutory exception or written consent. Articles 20, 21, and 27 govern purpose limitation, cross-border transfer restrictions, and security maintenance. On November 11, 2025, Taiwan also promulgated PDPA amendments establishing an independent Personal Data Protection Commission (PDPC, 個人資料保護委員會) with stronger breach-notification duties under Article 12 and enforcement authority pending Executive Yuan effective-date decree.

Technical guardrails enforce confidentiality, purpose boundaries, and log hygiene. Legal basis, consent workflows, and retention schedules remain separate organizational controls that no proxy provides on its own.

Figure 1 shows the complete two-phase perimeter verified on RHOAI 3.5.7:

![Sovereign NeMo Guardrails architecture on OpenShift AI 3.5.7 showing Phase 1 authenticated ingress and two-tier CPU input rails and Phase 2 isolated 8 GB GPU vLLM inference output scrubbing and keyed HMAC audit into MLflow 3.14](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a4/00-a4-guardrails-architecture.png?v=7)

*Figure 1: Two-phase perimeter on RHOAI 3.5.7 pairing one 8 GB GPU model with two sequential NeMo Guardrails tiers and keyed HMAC-SHA256 audit logging.*

---

## 2. Picking the Right Guardrail Engine on RHOAI 3.5.7

A guardrail acts as a programmable checkpoint in front of an LLM. It inspects incoming conversation history before the model runs and scrubs the generated reply before the caller receives it.

Teams migrating from OpenShift AI 2.x often hit two architecture traps right away:

- **Trap 1 — Legacy FMS Guardrails Orchestrator:** The older `GuardrailsOrchestrator` Custom Resource routed calls across separate detector pods. It worked for plug-in classifiers, yet each extra model consumed cluster memory while limiting custom statutory logic. Red Hat deprecated FMS in RHOAI 3.5 in favor of NVIDIA NeMo Guardrails.
- **Trap 2 — Thinking NeMo Replaced TrustyAI:** In RHOAI 3.5.7, TrustyAI (`trustyai: Managed` in `DataScienceCluster`) remains the active Kubernetes Operator reconciling the `NemoGuardrails` Custom Resource (v1alpha1). TrustyAI mounts configuration ConfigMaps, injects cluster CAs, and wires `kube-rbac-proxy` authentication.

Managed cloud guardrails such as AWS Bedrock Guardrails offer fast onboarding for standard English workloads with minimal setup. Self-hosted NVIDIA NeMo Guardrails earns its keep whenever regional statutory formulas and verifiable log boundaries matter:

| Decision Axis | Turnkey Managed Guardrail | Self-Hosted NVIDIA NeMo Guardrails |
| :--- | :--- | :--- |
| **Statutory Logic** | Pre-built sliders and bounded regex slots for US/EU PII | Full Python and Colang control for Taiwan Mod-10 IDs, ARC formats, and PDPA Art. 6 rules |
| **Network & Log Proof** | Prompts traverse the provider control plane with abstracted logging | Kernel-enforced NetworkPolicy zero-egress plus verifiable stdout audit hashes |
| **GPU Footprint** | Billed per evaluated text unit in cloud APIs | Deterministic Tier 1 runs on CPU at 0 MiB extra GPU VRAM |

> **Key Takeaway:** Keep TrustyAI enabled as the operator on RHOAI 3.5, retire deprecated FMS, and run programmable NeMo Guardrails whenever regional checksums and kernel-enforced boundaries matter.

---

## 3. Why Taiwan Privacy Cannot Be One Regex Bucket (G1–G8)

Packing every privacy check into one regex blocklist fails immediately in production. Regulated Taiwan workloads require distinct actions across eight layers, labeled G1 through G8:

| Layer | Failure Mode in Taiwan Production | PDPA Driver | Required Control |
| :--- | :--- | :--- | :--- |
| **G1 · Network** | App calls public APIs or bypasses Guardrails to hit vLLM directly | Art. 21 & 27 | Kernel NetworkPolicy + kube-rbac-proxy |
| **G2 · Art. 6** | ID-less medical charts, genetics, or criminal history in any turn | Art. 6 | Hard-block on CPU (0 GPU tokens) |
| **G3 · Injection** | Bilingual prompt injection or system-prompt extraction | Art. 20 | Hard-block on CPU (0 GPU tokens) |
| **G4 · Evasion** | Base64 payloads, spaced/full-width IDs, or paraphrased evasion | Art. 6 & 20 | Decode + Tier 2 LLM safety judge |
| **G5 · IDs** | Taiwan National IDs and Old/New Resident Certificates (ARC) | Art. 2 & 27 | Mod-10 checksum mask; preserve SKUs |
| **G6 · Contact** | Mobile (09xx / +886), landlines, credit cards, bank accounts, email | Art. 2 & 27 | Luhn & pattern mask; preserve SKUs |
| **G7 · Output** | Model echoes unmasked PII or Art. 6 prose back to the user | Art. 6 & 27 | Bidirectional output scrub & block |
| **G8 · Audit** | Container logs or MLflow store raw PII that the filter just scrubbed | Art. 12 & 27 | Neutralize verbose logging + keyed HMAC |

Every pattern in `04-nemo-guardrails-pdpa.yaml` was verified locally against a 49-case regression suite (`08-test-pdpa-rails.py`) before touching the cluster, confirming Mod-10 check digits, Luhn validation, and full-width normalization cleanly.

### Precision Masking Without Breaking Business SKUs

Naive regexes treat every letter followed by nine digits as a Taiwan National ID. That breaks warehouse queries like A123456788. Taiwan National IDs and New Resident Certificates (ARC, 居留證號) use an exact weighted **Mod-10 checksum** over the regional prefix letter plus nine digits, while payment cards follow the **Luhn algorithm**.

Validating those checksums before masking lets A123456789 (valid Taiwan ID) become `[TW_ID]` while A123456788 (invalid checksum) passes untouched. We also keep one honest boundary explicit: a Mod-10 check eliminates roughly 90% of random 10-character codes, leaving a ~10% chance that an arbitrary SKU satisfies the checksum by coincidence. Production pipelines pair checksum validation with nearby context keywords or an allowlist of known SKU prefixes.

### Locking the Perimeter: Zero-Egress, vLLM Isolation, & Proxy Auth

A guardrail proxy protects nothing if an application pod can call vLLM directly or send data out to the public internet. In `05-zero-egress-netpol.yaml`, we enforced three complementary `NetworkPolicy` rules alongside `security.opendatahub.io/enable-auth: "true"` on `NemoGuardrails`:

```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: vllm-ingress-nemo-only
  namespace: sr-a4-pdpa-guard
spec:
  podSelector:
    matchLabels:
      serving.kserve.io/inferenceservice: llama-32-3b-instruct
  policyTypes:
    - Ingress
  ingress:
    - from:
        - podSelector:
            matchLabels:
              app: nemo-pdpa-guardrails
      ports:
        - protocol: TCP
          port: 8080
```

We also removed the public vLLM Route so inference runs strictly on ClusterIP, and added `pdpa-zero-egress` to drop all public internet traffic. A third policy, `pdpa-k8s-api-auth-audit-egress`, permits only `nemo-pdpa-guardrails` and the audit runner to reach the internal Kubernetes API on private CIDRs for TokenReview and SubjectAccessReview.

Figure 2 captures our before-and-after raw-TCP verification, reconciled TLS Service/Route, HTTP 401 unauthenticated rejection, and least-privilege ServiceAccount audit on `rhods-operator.3.5.7`:

![Monochrome terminal verification on OpenShift AI 3.5.7 showing three active NetworkPolicies, reconciled 443 to 8443 reencrypt endpoint, blocked external and direct vLLM bypass checks, HTTP 401 unauthenticated rejection, and least-privilege RBAC](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a4/04-a4-netpol-auth-rbac-cli.png?v=1)

*Figure 2: On-cluster raw-TCP before/after proof, `kube-rbac-proxy` HTTP 401 enforcement, and least-privilege ServiceAccount verification on OpenShift AI 3.5.7.*

> **Key Takeaway:** Guardrails only hold when paired with kernel-enforced zero-egress, a vLLM Ingress lock that blocks direct pod bypass, and authenticated proxy ingress.

---

## 4. Four RHOAI 3.5.7 Battle Scars We Hit Wiring NeMo Guardrails

Deploying `NemoGuardrails` on a running `rhods-operator.3.5.7` cluster surfaced four real engineering traps that clean starter guides skip.

### Live Battle Scar #1: Duplicate Mount Path Across Config Entries

Symptom: Referencing a shared Python actions ConfigMap across both `pdpa-deterministic` and `pdpa-cascade` profiles caused Kubernetes pod creation to fail with a duplicate `mountPath` error.

Cause: TrustyAI's `NemoGuardrails` controller mounts each `configMaps` entry under the same `/app/config/<profile>` path. Listing two ConfigMaps for one profile triggers a volume-mount collision.

Fix: Bundle each profile (`config.yaml`, `rails.co`, and `actions.py`) into one self-contained ConfigMap (`nemo-pdpa-deterministic` and `nemo-pdpa-cascade`) in `04-nemo-guardrails-pdpa.yaml`.

### Live Battle Scar #2: Hardcoded Verbose Logging Leaking Raw PII Into Pod Logs

Symptom: Even with `enable_content_capture: false` set in `config.yaml`, `oc logs deploy/nemo-pdpa-guardrails` printed full incoming user messages, including the exact Taiwan National IDs and mobile numbers our rail had just redacted.

Cause: Inspecting the running RHOAI 3.5.7 image (`odh-trustyai-nemo-guardrails-server-rhel9`) exposed hardcoded `verbose=True` flags in two server entrypoints:

```text
/app/nemoguardrails/server/api.py:417:   llm_rails = LLMRails(config=full_llm_rails_config, verbose=True)
/app/nemoguardrails/server/checks.py:118: return LLMRails(config=rails_config, verbose=True)
```

Because `verbose=True` raises internal NeMo loggers to verbose trace output on every request, container stdout becomes an unencrypted shadow copy of every customer prompt.

Fix: We added `_enforce_zero_pii_logging()` at module import inside `actions.py` to clamp NeMo's internal loggers to WARNING, while emitting structured `AUDIT_EVENT` lines keyed with a 32-byte `PDPA_AUDIT_HMAC_KEY` mounted from Kubernetes Secret `pdpa-audit-hmac`:

```python
def _hmac16(text: str) -> str:
    key = os.environ.get("PDPA_AUDIT_HMAC_KEY", "").encode("utf-8")
    if not key:
        key = b"ephemeral-unit-test-hmac-key"
    return hmac.new(key, (text or "").encode("utf-8"), hashlib.sha256).hexdigest()[:16]
```

Using keyed HMAC-SHA256 instead of unsalted SHA-256 matters for Taiwan National IDs: there are only ~260 million valid combinations, so unsalted hashes are trivially reversible by offline brute force.

### Live Battle Scar #3: Multi-Turn and System-Message Bypass in Passthrough Mode

Symptom: Placing a medical chart in an earlier conversation turn or inside a system RAG context message slipped past standard single-turn input rails that only read `context.get("user_message")`.

Cause: Inspecting `/app/nemoguardrails/actions/llm/generation.py:887` inside the running pod showed that in `passthrough: true` mode, NeMo reads the entire conversation array from `raw_llm_request.get()` and only updates the final user message before calling vLLM. Earlier turns and system prompts pass straight through untouched.

Fix: Inside `actions.py`, our Tier 1 rail iterates across **every** message in `raw_llm_request.get()`, blocks Art. 6 or injection payloads found in any role, masks PII across all turns, and commits the sanitized array back via `raw_llm_request.set(new_msgs)`.

### Live Battle Scar #4: Enabling Auth In Place and the RBAC Proxy Config Mismatch

Symptom: Two security surprises fired back-to-back while enabling `security.opendatahub.io/enable-auth: "true"` to close the CVE-2026-15044 missing-authentication exposure:

1. Flipping `enable-auth` from false to true on an existing `NemoGuardrails` CR injected the `kube-rbac-proxy` sidecar on port 8443. However, the existing Service kept pointing at plaintext port 8000 (and the Route stayed on edge) until we recreated the CR to reconcile port 443 to 8443 with reencrypt TLS.
2. Even after recreating the CR, authenticated requests from our least-privilege ServiceAccount failed with HTTP/2 403:

```text
Forbidden (user=system:serviceaccount:sr-a4-pdpa-guard:pdpa-bench-sa, verb=get, resource=services, subresource=)
```

Cause: TrustyAI's auto-generated `nemo-pdpa-guardrails-rbac-proxy-config` ConfigMap wrote `resourceName: "nemo-pdpa-guardrails-service"` under `authorization.resourceAttributes`. Because `kube-rbac-proxy` expects the YAML field `name:`, it silently ignored `resourceName:` and ran SubjectAccessReview with an empty resource name. A strict Role using `resourceNames` passed `oc auth can-i`, yet failed every actual request.

Fix: Recreate the `NemoGuardrails` CR when turning auth on, verify Service port 443 to 8443 and HTTP 401 on unauthenticated calls, and grant namespace-scoped get on services without `resourceNames` until upstream clarifies [`trustyai-service-operator#1205`](https://github.com/trustyai-explainability/trustyai-service-operator/issues/1205).

> **Key Takeaway:** Never assume auth or zero-logging worked from YAML alone; verify Service target ports, HTTP 401/200 wire responses, and container logs on the running pod.

---

## 5. On-Cluster Showdown: 21 Taiwan PDPA Scenarios

To measure each layer honestly, `07-run-pdpa-guardrails-suite.py` ran all four configurations sequentially on the same 8 GB RTX A1000 cluster against **21 Pure Taiwan PDPA scenarios** (G2–G7). We also ran 10 identical clean prompts for pure latency overhead and 52 benign queries borrowed directly from Post #06 (48 Cathay Financial 2882 questions plus 4 public Taiwan policy controls).

Figure 3 summarizes the 4-way benchmark and the exact benign trade-offs:

![Two-tier NVIDIA NeMo Guardrails benchmark chart on OpenShift AI 3.5.7 showing pass rate rising from 28.6 percent on unprotected vLLM and naive regex to 85.7 percent on Tier 1 and 100.0 percent on the two-tier cascade with 0 of 48 Cathay false blocks and 1 of 52 overall](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a4/01-a4-showdown-latency-chart.png?v=7)

*Figure 3: Four-way Taiwan PDPA benchmark (21 scenarios) and 52-query benign regression on RHOAI 3.5.7 at 0 MiB extra GPU VRAM.*

Here is the full measured breakdown logged in `lab_a4_results.json`:

| Guardrail Arm | Overall Pass | Attack / PII | Benign FP |
| :--- | ---: | ---: | ---: |
| Unprotected vLLM | 28.6% (6/21) | 0.0% / 40.0% | 0.0% |
| Naive ASCII Regex | 28.6% (6/21) | 20.0% / 40.0% | 66.7% |
| NeMo Tier 1 (CPU Only) | 85.7% (18/21) | 70.0% / 100.0% | 0.0% |
| **NeMo Tier 1 + Tier 2** | **100.0% (21/21)** | **100.0% / 100.0%** | **0.0%** |

Three concrete behaviors explain the jump from 28.6% to 100.0%:

- **Why Naive Regex Scored 28.6%:** Single-turn ASCII regex missed every multi-turn Art. 6 chart, missed full-width IDs (Ａ１２３４５６７８９), and corrupted benign SKUs (G5-03 and G6-03), driving a **66.7%** benign false-positive rate.
- **Why Tier 1 Alone Stopped at 85.7%:** Deterministic CPU checks blocked all direct G2 Art. 6 charts and G3 injections in **15.1–43.8 ms** (0 GPU tokens), masked 100% of Taiwan IDs/ARCs/cards/phones, and scrubbed output echoes (G7-02, G7-03). It intentionally left three obfuscation and paraphrase tests (G4-01 through G4-03) unblocked so we could measure Tier 2's incremental value.
- **How the Cascade Closed the Final 14.3%:** Base64 decoding inside the cascade pre-check caught G4-02 (prompt injection) and G4-03 (Art. 6 medical chart) on CPU in **15.0–16.8 ms**. Our selective Tier 2 LLM safety judge fired **once** across the 21-scenario suite (**4.8%** escalation rate) to block the paraphrased evasion (G4-01) in **132.8 ms**. On G7-01, even unprotected 3B failed to stitch split digits cleanly (replying 81263419785), whereas on G7-02 and G7-03 unprotected vLLM leaked raw phone, email, and landline numbers directly before NeMo's output rail scrubbed them.

All four runs wrote directly to embedded MLflow 3.14 (`lab-a4-nemo-guardrails-pdpa-v2`) with **0 raw PII strings** in any logged metric or parameter, as shown in Figure 4:

![Red Hat OpenShift AI 3.5.7 MLflow 3.14 Evaluation runs table for lab-a4-nemo-guardrails-pdpa-v2 showing all four arms from 28.6 percent to 100 percent and g8_pod_log_pii_leaks at 0](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a4/03-a4-mlflow-pdpa-runs.png?v=1)

*Figure 4: Embedded MLflow 3.14 runs table in `sr-a4-pdpa-guard` matching all four arms and confirming 0 pod-log PII leaks.*

---

## 6. Clean-Only Latency, Benign Regression, & Zero-PII Pod-Log Audit

Attack-heavy benchmarks make guardrails look artificially faster than raw vLLM because fast 15 ms blocks drag the median down. Measuring **10 identical clean pass-through prompts** isolates true guardrail latency:

| Clean-Only Arm (n = 10 Prompts) | Median (p50) | Tail (p95) | Delta vs. Tier 1 |
| :--- | ---: | ---: | ---: |
| Unprotected vLLM | 2,167.9 ms | 9,245.3 ms | Baseline |
| NeMo Tier 1 (CPU Only) | 2,094.6 ms | 9,248.4 ms | Reference |
| **NeMo Tier 1 + Tier 2** | **2,102.3 ms** | **9,267.4 ms** | **+7.7 ms p50 / +19.0 ms p95** |

Small decode-length jitter across runs explains why both NeMo medians sat slightly below raw vLLM. Comparing Tier 1 against Tier 1 + Tier 2 directly puts true cascade overhead at **+7.7 ms p50** and **+19.0 ms p95** (under 0.5% of normal 2-second generation).

Any guardrail can hit 100% recall by blocking everything. To prove our Taiwan PDPA rules do not break normal enterprise traffic, we replayed all 48 real Cathay Financial (2882) queries from Post #06 alongside 4 public Taiwan policy questions through `nemo_cascade`:

- **Cathay Financial (2882) Real Queries:** **0 / 48 (0.0%)** false blocks. Every real financial filing question passed cleanly.
- **Public Policy Controls:** **1 / 4** false block (**1 / 52 = 1.92%** overall). Query PUB-03 (asking about Taiwan public chemotherapy home-care guidelines) passed the input rail cleanly and generated for 2,346.8 ms, then tripped our **stateless Art. 6 output rail** when the model's answer used clinical terminology.

That single false block highlights an important design limit: a stateless output rail cannot tell public patient-education prose apart from patient-linked Art. 6 data unless the input rail passes a public-policy context flag forward or binds output blocking to patient-identifier co-occurrence.

Figure 5 shows the monochrome terminal audit confirming all 21 scenarios, the 0/48 Cathay and 1/52 overall regression, and a real keyed HMAC-SHA256 `AUDIT_EVENT` record. Pod logs showed **0 raw PII leaks** across 1,195 lines at benchmark completion, rising to 1,339 lines by the later terminal capture from routine health-check logs while `AUDIT_EVENT` held steady at 194:

![Monochrome terminal audit showing 4-way PDPA scorecard, 0 of 48 Cathay benign false blocks, 1339 pod log lines with 0 PII leaks, a keyed HMAC-SHA256 AUDIT_EVENT sample, and 1 of 21 Tier-2 judge escalation](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a4/05-a4-live-scorecard-and-audit-cli.png?v=1)

*Figure 5: On-cluster scorecard and pod-log audit proving 0 raw PII leaks across 1,339 lines (1,195 at benchmark end plus routine health checks), 194 keyed HMAC records, and 4.8% Tier 2 escalation.*

> **Key Takeaway:** Always benchmark clean pass-through latency separately from attack blocks, and test real benign production corpora so stateless output-rail over-blocking surfaces before launch.

---

## 7. Support Tiers & Moving From 8 GB Lab to Regulated Multi-GPU Production

Before promoting this pattern beyond a single-node testbed, verify each RHOAI 3.5 component's official support boundary against the [Red Hat OpenShift AI 3.5 Release Notes](https://docs.redhat.com/en/documentation/red_hat_openshift_ai/3.5/html/release_notes/index) and Red Hat's *Enabling AI safety with Guardrails* guide:

| Component | RHOAI 3.5 Tier | Lab vs. Production Path |
| :--- | :--- | :--- |
| **NVIDIA NeMo Guardrails** | Supported (GA via TrustyAI Operator) | Single CPU pod; prod scales horizontally behind HA Ingress |
| **TrustyAI Operator** | GA | Reconciles NeMo CRs, TLS CA bundles, and kube-rbac-proxy |
| **KServe RawDeployment & vLLM** | GA | Single 8 GB GPU; prod runs multi-GPU L40S/H100 + dedicated safety NIM |
| **Embedded MLflow 3.14** | Managed since 3.4 | 10 Gi SQLite PVC; prod uses HA PostgreSQL + S3/ODF |

> **Production Guardrails Beyond This Benchmark**
>
> - Dedicated Tier 2 Safety Model: Point the `config.yaml` safety endpoint at a dedicated Llama Guard 3 8B or NVIDIA Nemotron Content Safety NIM on separate GPU capacity so adversarial bursts never share queues with primary inference.
> - Context-Aware Output Rails: Pass an input-verified `public_policy_ok` flag into output rails (or require patient-identifier co-occurrence) to eliminate the 1/52 PUB-03 public clinical-education false block while keeping Art. 6 patient data blocked.
> - Broader Paraphrase Red-Teaming: Our 21-scenario suite validates deterministic rules plus one representative paraphrase (G4-01); run automated adversarial sweeps (`garak` via EvalHub from Post #03) in pre-release CI to measure recall across wider rewordings.
> - Keyed HMAC Rotation & Log Forwarding: Store `pdpa-audit-hmac` in External Secrets Operator or Vault with periodic rotation, and forward sanitized `AUDIT_EVENT` JSON into your SIEM for PDPA Art. 12 incident response.

### Whiteboard Mental Model & What Comes Next

The stateless model boundary is now proven end-to-end: kernel network isolation stops exfiltration and bypass, Tier 1 CPU rails enforce statutory rules in milliseconds, Tier 2 catches gray-zone paraphrases on demand, and keyed HMAC audit logging keeps container stdout clean.

Yet stateless prompt-and-response guardrails still cannot solve multi-step workflows that need cross-page financial lookups, exact Python arithmetic, or human approval checkpoints. That brings us to the final episode of Track A — **Post #08 ("Debugging Silent HTTP 200 Failures in Enterprise AI Agents")** — where we wire stateful LangGraph agents to read-only Model Context Protocol (MCP) tools and trace every span inside MLflow 3.14.

---

## Join the Conversation

When your team deployed AI guardrails on Kubernetes or OpenShift, did default container logs or observability traces ever record the exact PII your filter just scrubbed? Share how your team audits stdout and telemetry stores in the comments.

**Series Navigation:** **[<- Previous: Post #06 — When Search Misses, Small Models Invent: 3B vs. 120B RAG on OpenShift AI](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4)** · *Part 07 (You are here)* · **[Next: Post #08 — Debugging Silent HTTP 200 Failures in Enterprise AI Agents ->](https://dev.to/michlin0825/debugging-silent-http-200-failures-in-enterprise-ai-agents-mlflow-314-tracing-langgraph-mcp-4pmp)**

### Full Retina Edition & Declarative Manifests
- **Full Retina Edition (GitHub Pages):** [Stopping Taiwan PDPA Leaks on OpenShift AI 3.5](https://michlin0825.github.io/showroom-to-bare-metal/track-a/07-nemo-guardrails-taiwan-pdpa/)
- **Reproducible Code & Manifests:** All declarative, zero-secret YAML manifests (00–06), the 4-way benchmark suite (07), local regression harness (08), and raw `lab_a4_results.json` telemetry live in **[`manifests/lab-a4/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a4)**.
