# Showroom to Bare Metal

Field notes, capacity math, and declarative IaC for hardening Red Hat OpenShift AI, enterprise AI platforms, and hybrid cloud infrastructure on real bare-metal hardware.

This repository holds the companion manifests, test suites, and Retina [GitHub Pages](https://michlin0825.github.io/showroom-to-bare-metal/) edition of the series. Every manifest and script is declarative, modular, and validated on a deliberately constrained on-premises `platform: none` testbed (Minisforum MS-01 running ESXi 8 + PCIe-passthrough NVIDIA RTX A1000 8 GB) to exercise the same VRAM budgeting, concurrency gating, and on-premises platform discipline that scales onto enterprise L40S, H100, H200, and B200 clusters, with no committed secrets or live pod hot-patching.

---

## Live Series: OpenShift AI 3.5 (8 of 8 Published)

| # | Article & Key Findings | Manifests |
| :-: | :--- | :--- |
| 01 | **[OpenShift AI 3.5 on an 8 GB GPU](https://michlin0825.github.io/showroom-to-bare-metal/track-a/01-rhoai35-rtx-a1000/)**: 6 setup fixes; W8A8-INT8 lifted decode from 28.0 to 42.0 tok/s (+2.58 GiB KV cache) behind a ClusterIP Gateway API route. | [lab-a1](manifests/lab-a1/) |
| 02 | **[Where Token Limits Break on OpenShift AI 3.5](https://michlin0825.github.io/showroom-to-bare-metal/track-a/02-maas-hybrid-governance/)**: CVE-2026-13717 Gateway lock, PostgreSQL 16 `hostssl` TLS, 10/10 early-disconnect gap cut to 5/10, and Authorino 2,777m CPU spike. | [lab-a2](manifests/lab-a2/) |
| 03 | **[Testing AI Readiness Beyond the Demo on OpenShift AI 3.5](https://michlin0825.github.io/showroom-to-bare-metal/track-a/03-evalhub-tmmluplus-sla/)**: EvalHub null-verdict fix, 411-question Taiwan law eval (3B vs. 120B), 30.15 s quota wall, steady-state C=24 (324 ms) vs. burst waves, and 15-min soak. | [lab-a2](manifests/lab-a2/) |
| 04 | **[Six Silent Bugs That Corrupt a RAG Index](https://michlin0825.github.io/showroom-to-bare-metal/track-a/04-sovereign-zhtw-rag-platform/)**: Insert-before-delete Milvus, live pod-kill PVC retry queue, UBI 9.7 Docling, Dual-SA RBAC + NetworkPolicy, Granite 6.63x CPU speedup, and AWS Taipei check. | [lab-a3](manifests/lab-a3/) |
| 05 | **[Valid Markdown, Wrong Medicine](https://michlin0825.github.io/showroom-to-bare-metal/track-a/05-taiwan-pdf-docling-nhia-delta/)**: 100-cell live NHIA TableFormer audit (87/100 clean, P044 source PDF proof), live 9.69 table binding, temporal cutover, and 2x2 OCR (0/6 to 5/6 phrases). | [lab-a3](manifests/lab-a3/) |
| 06 | **[When Search Misses, Small Models Invent](https://michlin0825.github.io/showroom-to-bare-metal/track-a/06-milvus-icu-8gb-gpu-tmmlu-rag/)**: 60 stratified Cathay 2882 queries (15 vs. 1 wrong figures, p=0.00012; 13 on misses), 3.5 ms Chinese BM25 (330x faster), row-aware 2,048-tok math, and MLflow 3.14. | [lab-a3](manifests/lab-a3/) |
| 07 | **[Stopping Taiwan PDPA Leaks on OpenShift AI 3.5](https://michlin0825.github.io/showroom-to-bare-metal/track-a/07-nemo-guardrails-taiwan-pdpa/)**: Two-tier `NemoGuardrails` (21/21 PDPA scenarios passed, 0 MiB extra VRAM), 0 of 13 test PII strings in 1,195 pod log lines, 0/48 Cathay false blocks, and live `api.py:603` bypass proof. | [lab-a4](manifests/lab-a4/) |
| 08 | **[Debugging Silent HTTP 200 Failures in AI Agents](https://michlin0825.github.io/showroom-to-bare-metal/track-a/08-agentops-mlflow-tracing-mcp/)**: MLflow 3.14 tracing, SIGKILL-safe HITL, append-only PostgreSQL 16 MCP, 28.6% to 100.0% financial suite, and 10/10 adversarial checks. | [lab-a5](manifests/lab-a5/) |

---

## Security & Credential Hygiene

- **No production secrets in Git:** Real credentials (Red Hat pull secrets, NGC/Hugging Face API tokens, cluster admin tokens) stay out of Git and are injected at apply time via `oc create secret` or untracked local env files; isolated lab-internal services (`postgres`, `minio`, local HITL demo token) use explicitly labeled throwaway values (`*-lab-internal`) that must be replaced via External Secrets Operator in production.
- **Private lab domains:** Example routes such as `apps.ai.lab.local` are non-routable lab hostnames; swap in your own cluster domain before applying.
- **Pre-commit secret guard:** Install [`scripts/pre-commit-secret-guard.sh`](scripts/pre-commit-secret-guard.sh) into `.git/hooks/pre-commit` to block accidental secret commits automatically.

---

[Retina GitHub Pages](https://michlin0825.github.io/showroom-to-bare-metal/) · [Dev.to Profile](https://dev.to/michlin0825)
