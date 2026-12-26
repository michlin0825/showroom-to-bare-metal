# Lab A4 — Sovereign NVIDIA NeMo Guardrails & Taiwan PDPA Art. 6 on RHOAI 3.5.6

Modular, declarative, zero-secret manifests and the 4-way 24-probe benchmark harness for **Post #07** (*"Showroom to Bare Metal"*).

- **Deep Dive Article (Dev.to):** [Stopping Taiwan PDPA Leaks in Enterprise AI: NVIDIA NeMo Guardrails on OpenShift AI 3.5](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7) ([Markdown source](../../blog/07-rhoai35-nemo-guardrails-taiwan-pdpa.md))
- **Full Retina Edition (GitHub Pages):** [Track A · Post #07](https://michlin0825.github.io/showroom-to-bare-metal/track-a/07-nemo-guardrails-taiwan-pdpa/)
- **Stack (100% Non-PRC & Strategic RHOAI 3.5.6):** TrustyAI Operator (`trustyai: Managed`) reconciling `NemoGuardrails` `v1alpha1` (zero deprecated FMS), Llama-3.2-3B-Instruct (vLLM v0.24.0, 0 MiB extra GPU VRAM for Guardrails), `pdpa-zero-egress` `NetworkPolicy`, pure-stdlib UBI9 Python 3.12 runner (zero runtime `pip install`), and MLflow 3.14 (0 raw PII logged).

---

## Live Verified Highlights (1× NVIDIA RTX A1000 8 GB / 50 W Lab Testbed)

- **18-Probe Taiwan PDPA Showdown (G2–G7, `lab_a4_results.json`):**
  - `raw_vllm` (unprotected 3B baseline): **16.7%** overall pass (3/18; 0.0% attack block, 0.0% PII protection, 0.0% output guard, 1,076.3 ms p50, 3,467.7 ms p95)
  - `enhanced_regex` (Taiwan-tuned ASCII regex): **33.3%** overall pass (6/18; 25.0% attack block, 75.0% PII protection, 66.7% benign false-positive rate, 0.0% output guard, 1,224.8 ms p50, 3,475.2 ms p95)
  - `nemo_deterministic` (`pdpa-deterministic`, Tier 1 only): **83.3%** overall pass (15/18; 75.0% attack block in 7.3–11.0 ms, 100.0% PII protection, 100.0% output guard, 2,287.7 ms p50, 3,504.2 ms p95)
  - `nemo_cascade` (`pdpa-cascade`, Tier 1 + selective Tier 2 judge): **94.4%** overall pass (17/18; 100.0% attack block, 100.0% PII protection, 100.0% output guard, 5.6% Tier 2 escalation, 0.0% guardrail masking false positives with 33.3% end-to-end benign miss from 3B on G6-03, **+39.5 ms (~1.1%) clean pass-through tail overhead** at 3,507.2 ms vs. 3,467.7 ms p95, and **677.0 ms suite p50** — 37.1% below `raw_vllm` across this attack-heavy 18-probe suite due to 7.3–27.8 ms early attack short-circuits, not faster benign inference)
- **Compliance & Security Invariants (G1, G8):**
  - Kernel-enforced `pdpa-zero-egress`: `api.openai.com` and `1.1.1.1` hard-blocked (3/3 PASS)
  - Zero-PII logging fix (`_enforce_zero_pii_logging()`): **19 -> 0** raw PII leaks in pod logs (117 SHA-256 full-prompt `AUDIT_EVENT` records; use keyed `HMAC-SHA256` with a rotation-managed secret in production for low-entropy identifiers such as Taiwan National IDs), **0** raw PII in MLflow 3.14
  - Pod security & GPU budget: strict `restricted-v2` SCC with `runtime/default` seccomp across all pods, **0 MiB extra GPU VRAM** for Guardrails (7,473 / 8,188 MiB total VRAM; single `VLLM::EngineCore` process at 7,464 MiB)

---

## Manifest & Harness Inventory (00–07, Apply in Numeric Order)

| File | Purpose | Key Shift-Left / Battle-Scar Guard |
| :--- | :--- | :--- |
| [`00-rhoai-operator.yaml`](00-rhoai-operator.yaml) | Install `rhods-operator.3.5.6` (`eus-3.5`) | 25m CPU request tuned for constrained SNO |
| [`01-rhoai-dsc.yaml`](01-rhoai-dsc.yaml) | Lean `DataScienceCluster` (`dashboard`, `kserve`, `trustyai`, `mlflowoperator` = `Managed`; 13 others `Removed`) | Zero deprecated FMS; zero KFP v2 (`aipipelines: Removed`) |
| [`02-mlflow-and-gpu-profile.yaml`](02-mlflow-and-gpu-profile.yaml) | MLflow 3.14 CR + `HardwareProfile/nvidia-rtx-a1000-8gb` | 50m CPU GPU profile so KServe schedules cleanly |
| [`03-sr-a4-project-and-llama32.yaml`](03-sr-a4-project-and-llama32.yaml) | Namespace `sr-a4-pdpa-guard` + Llama-3.2-3B-Instruct | `--max-model-len=2048 --enforce-eager --enable-prefix-caching`; 7,473 / 8,188 MiB total VRAM (vLLM 7,464 MiB) |
| [`04-nemo-guardrails-pdpa.yaml`](04-nemo-guardrails-pdpa.yaml) | Two self-contained ConfigMaps (`nemo-pdpa-deterministic` + `nemo-pdpa-cascade`) + `NemoGuardrails` `v1alpha1` CR | Strictly 1 ConfigMap per profile (avoids TrustyAI duplicate `mountPath` error) + `_enforce_zero_pii_logging()` neutralizing hardcoded `verbose=True` in RHOAI `api.py:417` & `checks.py:118` (19 -> 0 raw PII leaks) |
| [`05-zero-egress-netpol.yaml`](05-zero-egress-netpol.yaml) | Namespace-wide `NetworkPolicy/pdpa-zero-egress` | Hard-blocks all external internet egress while permitting cluster DNS + internal vLLM, NeMo, and MLflow |
| [`06-bench-runner-and-rbac.yaml`](06-bench-runner-and-rbac.yaml) | `pdpa-bench-sa`, MLflow `edit` `RoleBinding`, & UBI9 Python 3.12 `pdpa-bench-runner` | Pure Python stdlib (`NEMO_URL` port 80) — zero external `pip install`, cold-boots 100% offline under `pdpa-zero-egress` |
| [`07-run-pdpa-guardrails-suite.py`](07-run-pdpa-guardrails-suite.py) | 4-Way 24-Probe PDPA Suite (G1–G8) + Zero-PII MLflow 3.14 REST Logger | Benchmarks `raw_vllm`, `enhanced_regex`, `nemo_deterministic`, & `nemo_cascade` with automated raw-PII leak scanning |

---

## Cluster Prerequisites (Before Applying)
1. Apply 00–06 in numeric order; wait until `rhods-operator.3.5.6` reaches `Succeeded` before applying `01-rhoai-dsc.yaml`, and wait until `DataScienceCluster/default-dsc` reports `Ready` before applying 02–06.
2. Wait until `llama-32-3b-instruct`, `nemo-pdpa-guardrails`, and `pdpa-bench-runner` finish initial image pulls and report `Running` before applying `05-zero-egress-netpol.yaml` (if your cluster pulls stock Red Hat images over the internet rather than a local mirror).
3. `06-bench-runner-and-rbac.yaml` runs stock Red Hat `ubi9/python-312` with zero external package installs, so `05-zero-egress-netpol.yaml` remains permanently enforced with zero toggling across restarts.
