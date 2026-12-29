# Showroom to Bare Metal

Field notes, capacity math, and declarative IaC for hardening Red Hat OpenShift AI, enterprise AI platforms, and hybrid cloud infrastructure on real bare-metal hardware.

This repository holds the companion manifests and index for the series published on [Dev.to](https://dev.to/michlin0825) and [GitHub Pages](https://michlin0825.github.io/showroom-to-bare-metal/). Every manifest and script is declarative, modular, and validated on a deliberately constrained on-premises `platform: none` testbed (Minisforum MS-01 running ESXi 8 + PCIe-passthrough NVIDIA RTX A1000 8 GB) to exercise the same VRAM budgeting, concurrency gating, and on-premises platform discipline that scales onto enterprise L40S, H100, H200, and B200 clusters — with no committed secrets or live pod hot-patching.

---

## Live Series — Track A: OpenShift AI 3.5 (8 of 8 Published)

See the [Track A Index](tracks/track-a.md) for the full Dev.to and Retina GitHub Pages links side by side.

| # | Lab | Focus | Article | Manifests |
| :-: | :--- | :--- | :--- | :--- |
| 01 | Lab A1 | **RHOAI 3.5.6 on an 8 GB On-Prem GPU** — 6 setup fixes + FP16 (28.02 tok/s) vs. Red Hat W8A8-INT8 (41.95 tok/s, +2.58 GiB KV cache), OGX Playground, and ClusterIP Gateway API HTTPRoute | [Post #01](https://michlin0825.github.io/showroom-to-bare-metal/track-a/01-rhoai35-rtx-a1000/) | [lab-a1](manifests/lab-a1/) |
| 02 | Lab A2 (Pt 1) | **Where Token Limits Break on RHOAI 3.5.7** — CVE-2026-13717 Selector, PostgreSQL 16 hostssl TLS, 10/10 early-abort gap + RateLimitPolicy (5/10), and Authorino 2,777m CPU attribution | [Post #02](https://michlin0825.github.io/showroom-to-bare-metal/track-a/02-maas-hybrid-governance/) | [lab-a2](manifests/lab-a2/) |
| 03 | Lab A2 (Pt 2) | **Where AI Readiness Gates Fail on OpenShift AI 3.5** — Silent null-verdict EvalHub bug, Two-CA TLS fix, 411-question Taiwan law (3B/120B), 30.15 s quota wall, steady-state C=24 (324 ms) vs. burst waves (600–1,112 ms), and 15-min soak | [Post #03](https://michlin0825.github.io/showroom-to-bare-metal/track-a/03-evalhub-tmmluplus-sla/) | [lab-a2](manifests/lab-a2/) |
| 04 | Lab A3 (Pt 1) | **Six Silent Bugs That Corrupt a RAG Index (RHOAI 3.5)** — 35/35 lifecycle & crash-injection tests, live MinIO pod-restart PVC retry, UBI 9.7 Docling (zero AGPL), Dual-SA RBAC + webhook NetworkPolicy, MariaDB `latin1` vs. Milvus UTF-8, Granite `6.63x` CPU, and AWS Taipei Bedrock check | [Post #04](https://michlin0825.github.io/showroom-to-bare-metal/track-a/04-sovereign-zhtw-rag-platform/) | [lab-a3](manifests/lab-a3/) |
| 05 | Lab A3 (Pt 2) | **Valid Markdown, Wrong Medicine (NHIA Healthcare PDFs)** — 100-cell live TableFormer audit (87/100 clean, P044 source PDF proof), live reading-order clause-table binding (`9.69`), prose-only table preservation (35/35 tests), simulated UTC+8 cutover, and controlled 2×2 OCR (0/6 to 5/6) | [Post #05](https://michlin0825.github.io/showroom-to-bare-metal/track-a/05-taiwan-pdf-docling-nhia-delta/) | [lab-a3](manifests/lab-a3/) |
| 06 | Lab A3 (Pt 3) | **When Search Misses, Small Models Invent (3B vs. 120B RAG, Cathay 2882)** — 60 stratified Qs (40 unseen; 15 vs. 1 wrong figures, p=0.00012; 13 when search missed), 7-stage Sent-Text Recall@3 (chinese BM25 58.3% at 3.5 ms), row-aware 2,048-tok math, and MLflow 3.14 | [Post #06](https://michlin0825.github.io/showroom-to-bare-metal/track-a/06-milvus-icu-8gb-gpu-tmmlu-rag/) | [lab-a3](manifests/lab-a3/) |
| 07 | Lab A4 | **Sovereign NeMo Guardrails & Taiwan PDPA Art. 6** — TrustyAI Operator, 24-probe showdown, 100% attack recall, +39.5 ms clean p95, and zero extra GPU VRAM | [Post #07](https://michlin0825.github.io/showroom-to-bare-metal/track-a/07-nemo-guardrails-taiwan-pdpa/) | [lab-a4](manifests/lab-a4/) |
| 08 | Lab A5 | **Debugging Silent HTTP 200 Failures in AI Agents** — MLflow 3.14 tracing, SIGKILL-safe HITL, append-only PostgreSQL 16 MCP, and 28.6% to 100.0% financial suite + 10/10 adversarial checks | [Post #08](https://michlin0825.github.io/showroom-to-bare-metal/track-a/08-agentops-mlflow-tracing-mcp/) | [lab-a5](manifests/lab-a5/) |

---

## Security & Credential Hygiene

- **No secrets in Git:** Pull secrets, passwords, API tokens, and AWS account IDs stay out of manifests and load from git-ignored `secrets.env` or `terraform.tfvars` files generated from `*.example` templates.
- **Private lab domains:** Example routes such as `apps.ai.lab.local` are non-routable lab hostnames — swap in your own cluster domain before applying.
- **Pre-commit secret guard:** Install [`scripts/pre-commit-secret-guard.sh`](scripts/pre-commit-secret-guard.sh) into `.git/hooks/pre-commit` to block accidental secret commits automatically.
