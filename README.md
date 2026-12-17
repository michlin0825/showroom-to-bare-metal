# Showroom to Bare Metal: Enterprise AI & OpenShift Field Notes

**Hardening Red Hat OpenShift AI, NVIDIA Enterprise AI, OpenShift Virtualization, Air-Gap, Managed Cloud (`ROSA`/`ARO HCP`), & `AAP 2.6` — with real battle scars, exact GPU/capacity math, and declarative IaC.**

This repository is the companion code & manifest bank for **"Showroom to Bare Metal"** (Act 1 · OpenShift AI 3.5 on real hardware) and its broader **Bare Metal to Cloud** expansion (published on **[Dev.to](https://dev.to/michlin0825)** and **[GitHub Pages](https://michlin0825.github.io/showroom-to-bare-metal/)**). Every YAML manifest and script here is declarative, modular (zero `sed` patching, zero live pod hot-patching, zero committed secrets), and battle-tested on bare-metal Single Node OpenShift (`Minisforum MS-01` + `NVIDIA RTX A1000 8 GB`), Intel NUC SNO, and PAYG AWS/Azure cloud GPU & HCP clusters.

---

## 5-Act Series Roadmap & Live Labs

| # | Track / Lab | Focus | Status | Manifests & Articles |
| :-: | :--- | :--- | :---: | :--- |
| **01** | **Act 1 · Lab A1** | **RHOAI 3.5.6 on 8 GB GPU Bare-Metal SNO** (`Llama-3.2-3B`, `OGX` Playground, MCP, `llm-d` ClusterIP Gateway) | **✅ LIVE** | [manifests/lab-a1](manifests/lab-a1/) · [Dev.to Post #01](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) |
| | | | | |
| **02** | **Act 1 · Lab A2 (Pt 1)** | **Hybrid MaaS Governance on RHOAI 3.5.6** (Free `429` vs Gold `200`, Gateway API `platform: none`, Local `3B` + External NVIDIA NIM `120B`, IPP label fix & `410` EOL hot-swap) | **✅ LIVE** | [manifests/lab-a2](manifests/lab-a2/) · [Dev.to Post #02](https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i) |
| | | | | |
| **03** | **Act 1 · Lab A2 (Pt 2)** | **Proving AI Readiness on 8 GB GPU** (`EvalHub v1`, `MLflow 3.14.0`, Taiwan `TMMLU+` `3B` vs `120B`, `C=1..24` SLA knee `520.5 tok/s` & `1->8->16 GPU` Scaling Bridge) | **✅ LIVE** | [manifests/lab-a2](manifests/lab-a2/) · [Dev.to Post #03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel) |
| | | | | |
| **04** | **Act 1 · Lab A3 (Pt 1)** | **Sovereign `zh-TW` RAG Platform on RHOAI `3.5.6`** (AWS Bedrock Reality Check, 100% Non-PRC Stack, `Milvus 2.5.27`, S3 Role Split, `mariadb` `latin1` Byte Trace, & `1,800`-Firm Burst Math) | **✅ LIVE** | [manifests/lab-a3](manifests/lab-a3/) · [Dev.to Post #04](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k) |
| | | | | |
| **05** | **Act 1 · Lab A3 (Pt 2)** | **Taming Real Taiwan PDFs (`C1`–`C4`, `C7`)** (Zero Pre-Slicing Across 293 Pages: `Docling TableFormer`, `Tesseract 5` 0-Byte CPA OCR, & `bbox.l < 48%` NHIA Clause Superseding) | **✅ LIVE** | [manifests/lab-a3](manifests/lab-a3/) · [Dev.to Post #05](https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402) |
| | | | | |
| **06** | **Act 1 · Lab A3 (Pt 3)** | **Plane 2 Retrieval, `8 GB` GPU Physics, & `TMMLU+` Closure (`C5`–`C6`, `C8`–`C10`)** (`Milvus 2.5 ICU` `90%` Recall@3, `Naive 12/12 HTTP 400` vs `Hero 83.3%`, `4.80×` Prefix-Cache TTFT, & `MLflow 3.14`) | **✅ LIVE** | [manifests/lab-a3](manifests/lab-a3/) · [Dev.to Post #06](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4) |
| | | | | |
| **07** | **Act 1 · Lab A4** | **Sovereign `NVIDIA NeMo Guardrails` & Taiwan PDPA Art. 6** (`TrustyAI` Operator, `G1`–`G8` 24-probe showdown `16.7% -> 94.4%`, `100%` attack recall, `37.1%` lower `p50`, Battle Scars #1 `mountPath` & #2 `verbose=True` `19 -> 0` leaks, `0 MiB` extra GPU) | **✅ LIVE** | [manifests/lab-a4](manifests/lab-a4/) · [Dev.to Post #07](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7) |
| | | | | |
| **08** | **Act 1 · Lab A5** | **Debugging Silent HTTP 200 Failures in Enterprise AI Agents:** `MLflow 3.14` Span Tracing (GA), `LangGraph` `HITL`, bounded `MCP` tools (`FSC-06`, `58.66%` Python math, `TMMLU+ Q05`), & `EvalHub` | Planned | Track A (`RHOAI 3.5`) |
| | | | | |
| **09–13** | **Act 2 · Labs N1–N5** | **NVIDIA Enterprise AI in Production (AWS `g7e` Blackwell):** `TensorRT-LLM` (`BF16`/`FP8`/`NVFP4`) + `NIM` + `GenAI-Perf`, `NeMo Retriever`, `NeMo Agent Toolkit`, `NeMo Guardrails` + `Nemotron Safety 8B`, `Multi-LoRA NIM` Data Flywheel | Planned | Track N (`NVIDIA`) |
| | | | | |
| **14–18** | **Act 3 · Labs C1 & R1–R4** | **Enterprise OpenShift at Scale:** Single-Pass Air-Gapped OpenShift + RHOAI (`C1`), AWS `ROSA HCP` (`Terraform`, Zero-Egress/Shared VPC, Multi-Region DR) & Azure `ARO HCP` Contrast (`RHOAI`/Virt readiness) | Planned | Track C & D (`Air-Gap` + `HCP`) |
| | | | | |
| **19–24** | **Act 4 · Labs B1–B6** | **OpenShift Virtualization & Bare-Metal Networking:** MTV Migration Factory, **`SMB` L2 vs. `ENT` BGP/BFD + CUDN**, OADP DR, Break-Fix, & **Legacy SQL Server FCI (`SCSI-3 PR`) vs. AAG Capstone** | Planned | Track B (`Virt & Stateful DB`) |
| | | | | |
| **25–28** | **Act 5 · Labs E1–E4** | **Enterprise Automation (`AAP 2.6`):** Signed EE/PAH/OPA, Zero-Trust DMZ Mesh + EDA, **Spine/Leaf BGP EVPN + MTV Warm Cutover**, & Unified Linux/Windows Day-2 Capstone | Planned | Track E (`Automation & EVPN`) |

---

## Security & Credential Hygiene

- **Zero secrets committed:** All credentials (pull secrets, vCenter passwords, GitHub PATs, AWS/Azure account IDs) are kept out of manifests and loaded strictly from git-ignored `secrets.env` / `terraform.tfvars` files generated from committed `*.example` templates.
- **Private lab FQDNs:** Example routes (e.g., `apps.ai.lab.local`) use private non-routable lab domains — swap in your own cluster's `apps.<cluster-domain>` before applying.
- **Pre-commit secret guard:** Install [`scripts/pre-commit-secret-guard.sh`](scripts/pre-commit-secret-guard.sh) into `.git/hooks/pre-commit` to block accidental secret commits automatically.
