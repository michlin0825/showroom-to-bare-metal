Cloud AI sandboxes make everything look effortless.
Strip away the 24 GB cloud GPU, 32 vCPUs, and AWS LoadBalancers — and every hidden assumption surfaces fast.

In Part 01 of our "Showroom to Bare Metal" series, we rebuilt Red Hat's OpenShift AI 3.5 workshop on a single bare-metal Minisforum MS-01 (Single Node OpenShift 4.20, 8 vCPUs, 1x 8 GB NVIDIA RTX A1000) — zero manual hot-patching, strict non-root security, 100% declarative YAML.

What broke the moment we stripped away the cloud safety net:
• GPU memory & KV-cache sizing: The default 20K context demands ~10 GiB and crashes an 8 GB GPU with CUDA OOM — right-sizing to a 2,048-token window with eager execution holds VRAM steady at 7,471 / 8,188 MiB.
• Hidden OpenShift AI 3.5.6 UI dependency: Direct vLLM API calls succeed without TrustyAI, yet Gen AI Playground returns HTTP 500 until TrustyAI is enabled to register the NemoGuardrails CRD.
• Missing Max tokens slider in Playground UI: Chat requests fail validation until the Playground server's default 4,096-token cap is lowered to 1,024 to fit inside the 2,048-token context window.
• No cloud load balancer: A stuck llm-d Gateway on bare-metal OpenShift flips to Programmed cleanly using a ClusterIP Service and a passthrough Route.

Live proof on one 50 W bare-metal GPU:
• Llama-3.2-3B-Instruct (OCI ModelCar + vLLM): 70 tok/s | 117 ms time-to-first-token (TTFT) | 58°C (30% fan)
• Security & Ops: strict restricted-v2 SCC, +3.6 vCPU reclaimed declaratively via OLM, and live MCP tool discovery

For teams deploying OpenShift AI on edge or on-premises hardware, which hidden assumption bit you first — GPU KV-cache sizing, Gateway API without a cloud load balancer, or operator CPU budgets?

Full walkthrough: https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5
Declarative Manifests (zero secrets): https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a1

#RedHat #OpenShiftAI #Kubernetes #EnterpriseAI #NVIDIA
