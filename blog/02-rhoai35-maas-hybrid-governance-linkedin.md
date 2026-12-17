Serving one LLM on an 8 GB GPU is a demo.
Governing multi-tenant token quotas and cloud-burst failover behind one OpenAI-compatible gateway on bare metal is an enterprise AI platform.

In Part 02 of our "Showroom to Bare Metal" series, we built Red Hat's Model-as-a-Service (MaaS) architecture on bare-metal OpenShift AI 3.5.6 — routing both local sovereign Llama-3.2-3B and external NVIDIA Nemotron 3.5 Super 120B behind a single Gateway API and Kuadrant endpoint.

What broke moving from cloud sandboxes to bare metal:
• Tight-CPU survival tuning: Reclaiming +1.1 vCPU declaratively via OLM Subscriptions and Limitador resource settings (zero pod hot-patching).
• Bare-metal Gateway API (no cloud load balancer): Bringing maas-default-gateway to Programmed (and MaaS to Ready) without AWS NLB or MetalLB using a reencrypt Route and status hostname binding.
• The least-privilege informer label trap: ExternalModel returned HTTP 500 on missing API keys until we added the required inference.llm-d.ai/ipp-managed=true informer label to the Secret.
• Zero-downtime model EOL swap (HTTP 410 Gone): When an upstream 70B model retired mid-lab, a 1-line targetModel change cut over to live NVIDIA Nemotron 3.5 Super 120B in 4 seconds — zero client URL or API-key changes.

Live governance proof on the same endpoint:
• Free tier (100 tok/min): Request #1 HTTP 200 -> Request #2 HTTP 429 (Limitador) | Cloud 120B -> HTTP 403 (Authorino)
• Gold tier (20,000 tok/min local + 10,000 tok/min cloud): Uninterrupted HTTP 200 across both local 3B and cloud 120B

How are your teams enforcing per-team token budgets and model retirement today — at the API gateway, inside each app, or still manually?

Full walkthrough: https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i
Declarative Manifests (zero secrets): https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a2

#RedHat #OpenShiftAI #Kubernetes #GatewayAPI #EnterpriseAI #NVIDIA
