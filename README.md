# Showroom to Bare Metal

**Hardening Red Hat's Official OpenShift AI, Virtualization, Air-Gap, & Managed Cloud Labs on Real Constrained Hardware.**

This repository is the companion code & manifest bank for the **`Showroom to Bare Metal`** technical blog series on Dev.to. Every YAML manifest here is declarative, modular (zero `sed` patching, zero live pod hot-patching), and battle-tested on bare-metal Single Node OpenShift (`Minisforum MS-01` + `NVIDIA RTX A1000 8GB` + `ESXi 8.0 U3e Free`), Intel NUC SNO, and PAYG AWS/Azure managed OpenShift clusters.

---

## Series Roadmap & Live Labs

| # | Lab | Focus | Status | Manifests & Article |
| :-: | :--- | :--- | :---: | :--- |
| **01** | **Lab A1** | **RHOAI 3.5.6 on 8 GB GPU & Free ESXi 8** (`Llama-3.2-3B`, `OGX` Playground, MCP, `llm-d` ClusterIP Gateway) | **✅ LIVE** | [manifests/lab-a1](manifests/lab-a1/) · [Dev.to Post #01](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) |
| | | | | |
| **02** | **Lab A2 · Part 1** | **Hybrid MaaS Governance on RHOAI 3.5.6** (Free `429` vs Gold `200`, Gateway API `platform: none`, Local `3B` + External NVIDIA NIM `120B`, IPP label fix & `410` EOL hot-swap) | **✅ LIVE** | [manifests/lab-a2](manifests/lab-a2/) · [Dev.to Post #02](https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i) |
| | | | | |
| **03** | **Lab A2 · Part 2** | **Proving AI Readiness on 8 GB GPU** (`EvalHub v1`, `MLflow 3.14.0`, Taiwan `TMMLU+` `3B` vs `120B`, `C=1..24` SLA knee `520.5 tok/s` & `1->8->16 GPU` Scaling Bridge) | **✅ LIVE** | [manifests/lab-a2](manifests/lab-a2/) · [Dev.to Post #03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel) |
| | | | | |
| **04–06** | **Labs A3–A5** | Enterprise RAG (`zh-TW`), NeMo Guardrails & Safety, OpenTelemetry Tracing | Planned | Track A (RHOAI 3.5) |
| | | | | |
| **06–11** | **Labs B1–B6** | OpenShift Virtualization, MTV Migration Factory, **Bare-Metal Networking (`SMB` L2 vs. `ENT` BGP/BFD + UDN)**, OADP DR, Break-Fix, & **Legacy SQL Server FCI (SCSI-3 PR) vs. AAG Capstone** | Planned | Track B (Virt & Stateful DB) |
| | | | | |
| **12** | **Lab C1** | Single-Pass Disconnected / Air-Gapped OpenShift + RHOAI | Planned | Track C (Air-Gap Capstone) |
| | | | | |
| **13–16** | **Labs R1–R4** | AWS ROSA HCP (`Terraform`, Zero-Egress/Shared VPC, Multi-Region DR) & Azure ARO HCP Contrast | Planned | Track D (Managed Cloud) |
| | | | | |
| **17–20** | **Labs E1–E4** | **Enterprise Automation (`AAP 2.6`)**: Signed EE/PAH/OPA, Zero-Trust DMZ Mesh + EDA, Spine/Leaf EVPN + MTV Warm Cutover, & Unified Linux/Windows Day-2 Capstone | Planned | Track E (Automation) |

---

## Security & Credential Hygiene

- **Zero secrets committed:** All credentials (pull secrets, vCenter passwords, GitHub PATs, AWS/Azure account IDs) are kept out of manifests and loaded strictly from git-ignored `secrets.env` / `terraform.tfvars` files generated from committed `*.example` templates.
- **Private lab FQDNs:** Example routes (e.g., `apps.ai.lab.local`) use private non-routable lab domains — swap in your own cluster's `apps.<cluster-domain>` before applying.
- **Pre-commit secret guard:** Install [`scripts/pre-commit-secret-guard.sh`](scripts/pre-commit-secret-guard.sh) into `.git/hooks/pre-commit` to block accidental secret commits automatically.
