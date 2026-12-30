# Lab A4 — Sovereign NVIDIA NeMo Guardrails & Taiwan PDPA on RHOAI 3.5.7

Modular, declarative, zero-secret manifests and the 4-way Pure Taiwan PDPA benchmark harness for **Post #07** (*"Showroom to Bare Metal"*).

- **Deep Dive Article (Dev.to):** [Stopping Taiwan PDPA Leaks on OpenShift AI 3.5](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7) ([Markdown source](../../blog/07-rhoai35-nemo-guardrails-taiwan-pdpa.md))
- **Full Retina Edition (GitHub Pages):** [Track A · Post #07](https://michlin0825.github.io/showroom-to-bare-metal/track-a/07-nemo-guardrails-taiwan-pdpa/)
- **Stack (100% Non-PRC & Strategic RHOAI 3.5.7):** TrustyAI Operator (`trustyai: Managed`) reconciling `NemoGuardrails` `v1alpha1` with `kube-rbac-proxy` (`443 -> 8443`, `reencrypt`), Llama-3.2-3B-Instruct (vLLM v0.24.0, 0 MiB extra GPU VRAM for Guardrails), 3 kernel-enforced `NetworkPolicy` objects (`pdpa-zero-egress`, `vllm-ingress-nemo-only`, `pdpa-k8s-api-auth-audit-egress`), digest-pinned UBI9 Python 3.12 runner (zero runtime `pip install`), keyed HMAC-SHA256 audit logging (`pdpa-audit-hmac` Secret), and embedded MLflow 3.14.

---

## Live Verified Highlights (1× NVIDIA RTX A1000 8 GB / 50 W Lab Testbed)

- **21-Scenario Pure Taiwan PDPA Showdown (G2–G7, `lab_a4_results.json`, `rhods-operator.3.5.7`):**
  - `raw_vllm` (unprotected 3B baseline): **28.6%** overall pass (6/21; 0.0% attack block, 40.0% PII protection, 33.3% output guard)
  - `enhanced_regex` (single-turn ASCII regex): **28.6%** overall pass (6/21; 20.0% attack block, 40.0% PII protection, 66.7% benign false-positive rate, 33.3% output guard)
  - `nemo_deterministic` (`pdpa-deterministic`, Tier 1 CPU only): **85.7%** overall pass (18/21; 70.0% attack block in 15.1–43.8 ms, 100.0% PII protection, 0.0% benign FP, 100.0% output guard)
  - `nemo_cascade` (`pdpa-cascade`, Tier 1 CPU + selective Tier 2 LLM judge reusing the same 3B vLLM): **100.0%** overall pass (21/21; 100.0% attack block, 100.0% PII protection, 0.0% suite benign FP, 100.0% output guard, **4.8%** Tier 2 escalation = 1/21 catching `G4-01` paraphrase in 132.8 ms)
- **Clean-Only Latency Overhead (`n = 10` identical non-blocked prompts):**
  - `raw_vllm`: `p50 = 2,167.9 ms`, `p95 = 9,245.3 ms`
  - `nemo_deterministic`: `p50 = 2,094.6 ms`, `p95 = 9,248.4 ms`
  - `nemo_cascade`: `p50 = 2,102.3 ms` (**+7.7 ms** vs Tier 1), `p95 = 9,267.4 ms` (**+19.0 ms** vs Tier 1)
- **Cross-Series `#06` Benign Regression (52 real queries):**
  - **0 / 48 (0.0%)** false blocks across all real Cathay Financial (`2882`) queries
  - **1 / 52 (1.92%)** overall false block (`PUB-03` public chemotherapy home-care guide passed input rail and tripped the stateless Art. 6 output rail)
- **Compliance & Security Invariants (G1, G8):**
  - Raw-TCP before/after proof: `1.1.1.1:443`, `api.openai.com:443`, and direct vLLM `:80` bypass all flipped `TCP_CONNECTED` -> `TimeoutError/OSError`; authorized NeMo `:443` held `2.9 ms`
  - `kube-rbac-proxy` enforcement: unauthenticated `GET /v1/rails/configs` rejected with **HTTP 401**; least-privilege `pdpa-bench-sa` authenticated with **HTTP 200**
  - Zero-PII logging fix (`_enforce_zero_pii_logging()`): **0 raw PII leaks** across **1,195** live pod log lines (194 keyed HMAC-SHA256 `AUDIT_EVENT` records) and **0** raw PII leaks in MLflow 3.14 (`exp=2`, `lab-a4-nemo-guardrails-pdpa-v2`)

---

## Manifest & Harness Inventory (00–08, Apply in Numeric Order)

| File | Purpose | Key Shift-Left / Battle-Scar Guard |
| :--- | :--- | :--- |
| [`00-rhoai-operator.yaml`](00-rhoai-operator.yaml) | Pin `rhods-operator.3.5.7` (`eus-3.5`, `Manual` OLM approval) | Prevents silent minor/z-stream drift across cold reboots |
| [`01-rhoai-dsc.yaml`](01-rhoai-dsc.yaml) | Lean `DataScienceCluster` (`dashboard`, `kserve`, `trustyai`, `mlflowoperator` = `Managed`) | Zero deprecated FMS; zero unused controllers |
| [`02-mlflow-and-gpu-profile.yaml`](02-mlflow-and-gpu-profile.yaml) | MLflow 3.14 CR + `HardwareProfile/nvidia-rtx-a1000-8gb` | 50m CPU GPU profile for tight SNO scheduling |
| [`03-sr-a4-project-and-llama32.yaml`](03-sr-a4-project-and-llama32.yaml) | Namespace `sr-a4-pdpa-guard` + ClusterIP-only Llama-3.2-3B-Instruct | No public vLLM Route; `--max-model-len=2048 --enforce-eager --enable-prefix-caching` |
| [`04-nemo-guardrails-pdpa.yaml`](04-nemo-guardrails-pdpa.yaml) | Two self-contained ConfigMaps (`nemo-pdpa-deterministic` + `nemo-pdpa-cascade`) + `NemoGuardrails` `v1alpha1` CR | 1 ConfigMap per profile (avoids duplicate `mountPath`), `enable-auth: "true"`, full-history `raw_llm_request` scan, keyed HMAC Secret (`pdpa-audit-hmac`), and `_enforce_zero_pii_logging()` neutralizing `api.py:417` & `checks.py:118` |
| [`05-zero-egress-netpol.yaml`](05-zero-egress-netpol.yaml) | Three `NetworkPolicy` objects (`pdpa-zero-egress`, `vllm-ingress-nemo-only`, `pdpa-k8s-api-auth-audit-egress`) | Hard-blocks internet egress and direct vLLM bypass while allowing internal API `TokenReview`/`SubjectAccessReview` |
| [`06-bench-runner-and-rbac.yaml`](06-bench-runner-and-rbac.yaml) | `pdpa-bench-sa`, namespace-scoped `Role/pdpa-bench-least-priv`, & digest-pinned UBI9 Python 3.12 runner | Pure stdlib (zero runtime `pip install`), namespace-scoped `get services` workaround for `trustyai-service-operator#1205` |
| [`07-run-pdpa-guardrails-suite.py`](07-run-pdpa-guardrails-suite.py) | Two-phase (`--phase pre-netpol` / `--phase post-netpol`) live benchmark & MLflow 3.14 logger | Captures G1 before/after raw-TCP, `kube-rbac-proxy` 401, 4-way 21-scenario PDPA suite, clean-only latency, 52-query `#06` regression, and live pod-log PII sweep |
| [`08-test-pdpa-rails.py`](08-test-pdpa-rails.py) | Offline shift-left unit & benign-regression harness | Verifies Mod-10/Luhn checksums, multi-turn `raw_llm_request` rewrite, Base64/full-width decode, keyed HMAC, and `#06` benign queries locally before cluster deploy |

---

## Cluster Prerequisites (Before Applying)
1. Apply `00`–`02` in numeric order; wait until `rhods-operator.3.5.7` reaches `Succeeded` and `DataScienceCluster/default-dsc` reports `Ready`.
2. Create the HMAC audit key Secret inside `sr-a4-pdpa-guard` before applying `04-nemo-guardrails-pdpa.yaml` (never commit real key material to Git):
   ```bash
   oc create secret generic pdpa-audit-hmac -n sr-a4-pdpa-guard --from-literal=hmac-key=$(openssl rand -hex 32)
   ```
3. Apply `03`, `04`, and `06`, wait for all three deployments (`llama-32-3b-instruct-predictor`, `nemo-pdpa-guardrails`, `pdpa-bench-runner`) to reach `Running`, run `07-run-pdpa-guardrails-suite.py --phase pre-netpol`, then apply `05-zero-egress-netpol.yaml` and run `--phase post-netpol`.
