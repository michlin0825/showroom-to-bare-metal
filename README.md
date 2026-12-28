# Showroom to Bare Metal

Field notes, capacity math, and declarative IaC for hardening Red Hat OpenShift AI, enterprise AI platforms, and hybrid cloud infrastructure on real bare-metal hardware.

This repository holds the companion manifests and index for the series published on [Dev.to](https://dev.to/michlin0825) and [GitHub Pages](https://michlin0825.github.io/showroom-to-bare-metal/). Every manifest and script is declarative, modular, and validated on a deliberately constrained on-premises `platform: none` testbed (Minisforum MS-01 running ESXi 8 + PCIe-passthrough NVIDIA RTX A1000 8 GB) to exercise the same VRAM budgeting, concurrency gating, and on-premises platform discipline that scales onto enterprise L40S, H100, H200, and B200 clusters — with no committed secrets or live pod hot-patching.

---

## Live Series — Track A: OpenShift AI 3.5 (8 of 8 Published)

See the [Track A Index](tracks/track-a.md) for the full Dev.to and Retina GitHub Pages links side by side.

| # | Lab | Focus | Article | Manifests |
| :-: | :--- | :--- | :--- | :--- |
| 01 | Lab A1 | **RHOAI 3.5.6 on an 8 GB On-Prem GPU** — 6 setup fixes + FP16 (28.02 tok/s) vs. Red Hat W8A8-INT8 (41.95 tok/s, +2.58 GiB KV cache), OGX Playground, and ClusterIP Gateway API HTTPRoute | [Post #01](https://michlin0825.github.io/showroom-to-bare-metal/track-a/01-rhoai35-rtx-a1000/) | [lab-a1](manifests/lab-a1/) |
| 02 | Lab A2 (Pt 1) | **Hybrid MaaS Governance on RHOAI 3.5.7** — Streaming token caps (HTTP 429), 776/780 Free flood shed vs. Gold 10/10 200, Gateway Selector (RHOAIENG-80360), Service CA PostgreSQL TLS, and local 3B + external 120B routing | [Post #02](https://michlin0825.github.io/showroom-to-bare-metal/track-a/02-maas-hybrid-governance/) | [lab-a2](manifests/lab-a2/) |
| 03 | Lab A2 (Pt 2) | **Testing AI Readiness Gates on an 8 GB Testbed** — EvalHub v1, MLflow 3.14, Taiwan TMMLU+ smoke probe (3B vs. 120B), and streaming concurrency SLAs | [Post #03](https://michlin0825.github.io/showroom-to-bare-metal/track-a/03-evalhub-tmmluplus-sla/) | [lab-a2](manifests/lab-a2/) |
| 04 | Lab A3 (Pt 1) | **Sovereign zh-TW RAG Platform** — AWS Bedrock comparison, non-PRC weights, Milvus 2.5, S3 role split, MariaDB charset trace, and burst sizing (parse vs. full DAG) | [Post #04](https://michlin0825.github.io/showroom-to-bare-metal/track-a/04-sovereign-zhtw-rag-platform/) | [lab-a3](manifests/lab-a3/) |
| 05 | Lab A3 (Pt 2) | **Taming Real Taiwan PDFs** — Zero pre-slicing across 292 untouched pages + 1 synthetic CPA scan (3.55% CER), Docling TableFormer, and spatial clause superseding | [Post #05](https://michlin0825.github.io/showroom-to-bare-metal/track-a/05-taiwan-pdf-docling-nhia-delta/) | [lab-a3](manifests/lab-a3/) |
| 06 | Lab A3 (Pt 3) | **Milvus ICU Retrieval & 8 GB GPU Physics** — Hybrid RRF search, abstention gates, prefix-cache latency gains, and MLflow dev-bank evaluation | [Post #06](https://michlin0825.github.io/showroom-to-bare-metal/track-a/06-milvus-icu-8gb-gpu-tmmlu-rag/) | [lab-a3](manifests/lab-a3/) |
| 07 | Lab A4 | **Sovereign NeMo Guardrails & Taiwan PDPA Art. 6** — TrustyAI Operator, 24-probe showdown, 100% attack recall, +39.5 ms clean p95, and zero extra GPU VRAM | [Post #07](https://michlin0825.github.io/showroom-to-bare-metal/track-a/07-nemo-guardrails-taiwan-pdpa/) | [lab-a4](manifests/lab-a4/) |
| 08 | Lab A5 | **Debugging Silent HTTP 200 Failures in AI Agents** — GA MLflow 3.14 tracing, SIGKILL-safe HITL, append-only PostgreSQL 16 MCP, and 28.6% to 100.0% financial suite + 10/10 adversarial checks | [Post #08](https://michlin0825.github.io/showroom-to-bare-metal/track-a/08-agentops-mlflow-tracing-mcp/) | [lab-a5](manifests/lab-a5/) |

---

## Live Series — Track H: AWS ROSA HCP in Production (Parts 01–04 Live)

See the [Track H Index](tracks/track-h.md) for the live AWS ROSA HCP series hub. Key Terraform VPC, `rosa` CLI, and KEDA/vLLM snippets appear inline inside each article; Track A (`manifests/lab-a1` through `lab-a5`) remains our permanent open-source IaC showcase.

| # | Lab | Focus | Article |
| :-: | :--- | :--- | :--- |
| 01 | Lab H1 | **Designing Your ROSA HCP Baseline** — Multi-AZ 2-worker floor, 0 master/infra VMs, 12m 59s stopwatch, ~94% live idle CPU (~75% request headroom), worked 2-layer TCO, and KB 7137057 scars | [Part 01](https://michlin0825.github.io/showroom-to-bare-metal/track-h/h1-rosa-hcp-day1-baseline-tco/) |
| 02 | Lab H2 | **Private ROSA HCP in an AWS SRA Perimeter** — 4-account separation, 0 public IPs in Workload, TGW Appliance Mode + Network Firewall, DMZ PrivateLink E2E TLS, live BYOK v1-to-v2 rotation, and Cognito OIDC | [Part 02](https://michlin0825.github.io/showroom-to-bare-metal/track-h/h2-rosa-hcp-regulated-perimeter/) |
| 03 | Lab H3 | **Dual-Lane Karpenter AutoNode & FinOps** — 50-pod burst (210s on 2 Spot nodes vs. 453s on 5 OD nodes), 45% burst cut / 17.2% total vs. CA / 53% total vs. peak, 138s PDB consolidation, 144s drain, 2.1 TB EBS reclaimed, and live CLUSTERS-MGMT-400 floor | [Part 03](https://michlin0825.github.io/showroom-to-bare-metal/track-h/h3-rosa-hcp-karpenter-autonode-finops/) |
| 04 | Lab H4 | **Elastic Enterprise AI on ROSA HCP** — RHOAI 3.5 + KEDA + Karpenter GPU AutoNode, CMK private ECR + 750 MB/s gp3 (4m 29s vs. 10m 04s pull), 54/54 zero-drop SSE drain, live g6-to-g5 failover, and 69.9% GPU / 26.8% total off-hours savings | [Part 04](https://michlin0825.github.io/showroom-to-bare-metal/track-h/h4-rosa-hcp-rhoai-keda-karpenter-gpu/) |

---

## Coming Next

Additional tracks are published here once tested and verified on live hardware:

- **NVIDIA Enterprise AI in Production** — Blackwell GPU benchmarks, serving architecture, and enterprise AI runtimes
- **On-Premises Virtualization, Air-Gapped OpenShift, & Private Cloud** — Bare-metal virtualization, disconnected enclaves, and VMware private cloud

---

## Security & Credential Hygiene

- **No secrets in Git:** Pull secrets, passwords, API tokens, and AWS account IDs stay out of manifests and load from git-ignored `secrets.env` or `terraform.tfvars` files generated from `*.example` templates.
- **Private lab domains:** Example routes such as `apps.ai.lab.local` are non-routable lab hostnames — swap in your own cluster domain before applying.
- **Pre-commit secret guard:** Install [`scripts/pre-commit-secret-guard.sh`](scripts/pre-commit-secret-guard.sh) into `.git/hooks/pre-commit` to block accidental secret commits automatically.
