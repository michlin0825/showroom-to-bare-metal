# Track H — AWS ROSA HCP in Production: Managed OpenShift & Hybrid Fleet

Status: Live (Parts 01–04 Published) · Cloud: AWS us-east-1 · OpenShift 4.22.25 Hosted Control Planes · [Dev.to](https://dev.to/michlin0825) · [Portfolio Index](../README.md)

Hands-on production blueprints for **Red Hat OpenShift Service on AWS with Hosted Control Planes (ROSA HCP)** — moving from on-premises bare-metal OpenShift discipline into AWS with live telemetry, honest multi-year cloud Kubernetes TCO modeling, and verified late-2026 CLI and teardown realities. Key Terraform VPC, `rosa` CLI, and KEDA/vLLM snippets appear inline inside each walkthrough; full turnkey Track H automation bundles stay private for live walkthroughs on request, while [Track A](track-a.md) holds our permanent open-source declarative IaC showcase.

| # | Lab | Article & Highlights | Pages | Dev.to |
| :-: | :--- | :--- | :--- | :--- |
| 01 | Lab H1 | **Designing Your ROSA HCP Baseline** — Multi-AZ 2-worker floor, 0 master/infra VMs, 12m 59s stopwatch, ~94% live idle CPU (~75% request headroom), worked 2-layer TCO, and KB 7137057 scars | [Part 01](https://michlin0825.github.io/showroom-to-bare-metal/track-h/h1-rosa-hcp-day1-baseline-tco/) | [Dev.to](https://dev.to/michlin0825/from-bare-metal-to-managed-cloud-without-starting-over-designing-your-rosa-hcp-baseline-pgo) |
| 02 | Lab H2 | **Private ROSA HCP in an AWS SRA Perimeter** — 4-account separation, 0 public IPs in Workload, TGW Appliance Mode + Network Firewall, DMZ PrivateLink E2E TLS, live BYOK v1-to-v2 rotation, and Cognito OIDC | [Part 02](https://michlin0825.github.io/showroom-to-bare-metal/track-h/h2-rosa-hcp-regulated-perimeter/) | [Dev.to](https://dev.to/michlin0825/the-only-version-regulated-enterprises-accept-private-rosa-hcp-inside-an-aws-sra-multi-account-3pkk) |
| 03 | Lab H3 | **Dual-Lane Karpenter AutoNode & FinOps** — 50-pod burst (210s on 2 Spot nodes vs. 453s on 5 OD nodes), 45% burst cut / 17.2% total vs. CA / 53% total vs. peak, 138s PDB consolidation, 144s drain, 2.1 TB EBS reclaimed, and live CLUSTERS-MGMT-400 floor | [Part 03](https://michlin0825.github.io/showroom-to-bare-metal/track-h/h3-rosa-hcp-karpenter-autonode-finops/) | [Dev.to](https://dev.to/michlin0825/rosa-hcp-karpenter-autonode-vs-cluster-autoscaler-cutting-compute-40-44k6) |
| 04 | Lab H4 | **Elastic Enterprise AI on ROSA HCP** — RHOAI 3.5 + KEDA + Karpenter GPU AutoNode, CMK private ECR + 750 MB/s gp3 (4m 29s vs. 10m 04s pull), 54/54 zero-drop SSE drain, live g6-to-g5 failover, and 69.9% GPU / 26.8% total off-hours savings | [Part 04](https://michlin0825.github.io/showroom-to-bare-metal/track-h/h4-rosa-hcp-rhoai-keda-karpenter-gpu/) | [Dev.to](https://dev.to/michlin0825/elastic-ai-on-rosa-hcp-rhoai-35-keda-karpenter-gpus-zero-drop-sse-375k) |

---

[Back to Home](../README.md) · [Track A: OpenShift AI 3.5](track-a.md) · [Dev.to Profile](https://dev.to/michlin0825)
