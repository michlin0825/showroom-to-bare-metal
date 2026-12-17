# Lab A4 — Sovereign `NVIDIA NeMo Guardrails` & Taiwan PDPA Art. 6 on RHOAI `3.5.6`

Modular, declarative, zero-`sed`, zero-secret manifests and the 4-way 24-probe benchmark harness for **Act 1 · Lab A4** (*"Showroom to Bare Metal"* — **Post #07**).

- **Deep Dive Article:** [Dev.to Post #07 — Stopping Taiwan PDPA Leaks in Enterprise AI: NVIDIA NeMo Guardrails on OpenShift AI 3.5](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7)
- **Hardware Target:** Single bare-metal MS-01 SNO (`lab-a4-guardrails`, VMID `6`, `192.168.1.210`, `ai.lab.local`, `8 vCPU` Free ESXi 8 cap, `52 GB` RAM, `1× NVIDIA RTX A1000 8 GB / 50W`)
- **Stack (100% Non-PRC & Strategic RHOAI `3.5.6`):** `TrustyAI Operator` (`trustyai: Managed`) reconciling `NemoGuardrails` `v1alpha1` (zero deprecated `FMS`), `Llama-3.2-3B-Instruct` (`vLLM v0.24.0`, `0 MiB` extra GPU VRAM for Guardrails), `pdpa-zero-egress` `NetworkPolicy`, and `MLflow 3.14` (`experiment_id=1`, `0` raw PII).

---

## Manifest Inventory (`00`–`07`)

| File | Purpose | Key Shift-Left / Battle-Scar Guard |
| :--- | :--- | :--- |
| [`00-rhoai-operator.yaml`](00-rhoai-operator.yaml) | Install `rhods-operator.3.5.6` (`eus-3.5`) | `25m` CPU request tuned for `8 vCPU` Free ESXi SNO |
| | | |
| [`01-rhoai-dsc.yaml`](01-rhoai-dsc.yaml) | Lean `DataScienceCluster` (`dashboard`, `kserve`, `trustyai`, `mlflowoperator` = `Managed`; 13 others `Removed`) | Zero deprecated `FMS`; zero `KFP v2` (`aipipelines: Removed`); keeps node CPU at `80%` |
| | | |
| [`02-mlflow-and-gpu-profile.yaml`](02-mlflow-and-gpu-profile.yaml) | `MLflow 3.14` CR + `HardwareProfile/nvidia-rtx-a1000-8gb` | `50m` CPU GPU profile so KServe schedules cleanly on SNO |
| | | |
| [`03-sr-a4-project-and-llama32.yaml`](03-sr-a4-project-and-llama32.yaml) | Namespace `sr-a4-pdpa-guard` (`Lab A4 - Sovereign NeMo Guardrails (Taiwan PDPA)`) + `Llama-3.2-3B-Instruct` | `--max-model-len=2048 --enforce-eager --enable-prefix-caching`; `7,464 / 8,188 MiB` VRAM |
| | | |
| [`04-nemo-guardrails-pdpa.yaml`](04-nemo-guardrails-pdpa.yaml) | Two self-contained ConfigMaps (`pdpa-deterministic` + `pdpa-cascade`) + `NemoGuardrails` `v1alpha1` CR | **Battle Scar #1 Fix:** strictly 1 ConfigMap per profile (avoids TrustyAI duplicate `mountPath` error). **Battle Scar #2 Fix:** `_enforce_zero_pii_logging()` neutralizes hardcoded `verbose=True` in RHOAI `api.py:417` & `checks.py:118` (`19 -> 0` raw PII leaks!) |
| | | |
| [`05-zero-egress-netpol.yaml`](05-zero-egress-netpol.yaml) | Namespace-wide `NetworkPolicy/pdpa-zero-egress` | Hard-blocks all external internet egress (`api.openai.com`, `1.1.1.1`) while permitting cluster DNS + internal `vLLM`/`NeMo`/`MLflow` |
| | | |
| [`06-bench-runner-and-rbac.yaml`](06-bench-runner-and-rbac.yaml) | `pdpa-bench-sa`, `MLflow` `edit` `RoleBinding`, & UBI9 Python 3.12 `pdpa-bench-runner` | Pure Python stdlib (`NEMO_URL` port `80/TCP`) — zero external `pip install` needed |
| | | |
| [`07-run-pdpa-guardrails-suite.py`](07-run-pdpa-guardrails-suite.py) | 4-Way 24-Probe PDPA Suite (`G1`–`G8`) + Zero-PII `MLflow 3.14` REST Logger | Benchmarks `raw_vllm`, `enhanced_regex`, `nemo_deterministic`, & `nemo_cascade` with automated raw-PII leak scanning |

---

## Single-Pass Reproducible SOP (ESXi Clone -> Live Proof -> Cold Snapshot)

### Step 1: Clone Golden SNO VM (`ocp420-sno-gpu-golden` -> `lab-a4-guardrails`)
Power off any running sibling lab VM (e.g., `lab-a3-rag`, VMID `5`) on ESXi 8 (`192.168.1.201`), thin-clone `ocp420-sno-gpu-golden` to `lab-a4-guardrails` (VMID `6`), boot with `I Copied It`, and approve Wave 1 & Wave 2 CSRs until `v1.packages.operators.coreos.com` reports `Available: True`.

### Step 2: Reclaim Idle GitOps CPU & Deploy RHOAI `3.5.6` Stack (`00`–`03`)
*(On `8 vCPU` Free ESXi SNO, remove idle `openshift-gitops-operator` from `openshift-operators` and clear any stuck `argocd/openshift-gitops` finalizer to reclaim `+2.4 vCPU` before applying `01-rhoai-dsc.yaml`.)*

```bash
M="/mnt/c/Users/micha/homelab/showroom-to-bare-metal/manifests/lab-a4"
oc apply -f "$M/00-rhoai-operator.yaml"
# Wait until rhods-operator.3.5.6 CSV reaches Succeeded
oc apply -f "$M/01-rhoai-dsc.yaml"
# Wait until datasciencecluster/default-dsc reports READY=True
oc apply -f "$M/02-mlflow-and-gpu-profile.yaml"
oc apply -f "$M/03-sr-a4-project-and-llama32.yaml"
```

### Step 3: Deploy `NemoGuardrails`, Bench Runner, & Zero-Egress `NetworkPolicy` (`04`–`06`)
*(Apply `04` and `06` while pods pull cached images, wait until `nemo-pdpa-guardrails` & `llama-32-3b-instruct-predictor` are `Running`, then lock down the namespace with `05-zero-egress-netpol.yaml`.)*

```bash
M="/mnt/c/Users/micha/homelab/showroom-to-bare-metal/manifests/lab-a4"
NS=sr-a4-pdpa-guard
oc apply -f "$M/04-nemo-guardrails-pdpa.yaml"
oc apply -f "$M/06-bench-runner-and-rbac.yaml"
oc rollout status deploy/nemo-pdpa-guardrails -n "$NS" --timeout=300s
oc apply -f "$M/05-zero-egress-netpol.yaml"
```

### Step 4: Execute the 4-Way 24-Probe Suite & Verify `G8` (`0` Raw PII)

```bash
M="/mnt/c/Users/micha/homelab/showroom-to-bare-metal/manifests/lab-a4"
NS=sr-a4-pdpa-guard; D=deploy/nemo-pdpa-guardrails
P=$(oc get pods -n "$NS" -l app=pdpa-bench-runner -o name | head -n1)
P=${P#pod/}
oc cp "$M/07-run-pdpa-guardrails-suite.py" "$NS/$P:/tmp/work/run.py"
oc exec -n "$NS" "$P" -- python3 /tmp/work/run.py
S="A123456789|A800000014|AC01234567|1234-5678-9012|0912-345-678"
S="${S}|4532-0151-1283-0366|012-3456-7890123"
oc logs "$D" -n "$NS" | grep -Ec "$S"   # Expect: 0
oc logs "$D" -n "$NS" | grep -c AUDIT_EVENT
```

### Step 5: Cold ESXi Snapshot (`a4-done`)
Power off `lab-a4-guardrails` cleanly before taking snapshot **`a4-done`** (*`RHOAI 3.5.6 + TrustyAI NeMo Guardrails (pdpa-deterministic/cascade) + Zero-Egress NetPol + MLflow 3.14; 94.4% pass, 100% atk block, 0 raw PII, 0 extra GPU`*).
