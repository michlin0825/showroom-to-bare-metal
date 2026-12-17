Cloud AI sandboxes make everything look effortless.
Strip away the 24 GB cloud GPU, 32 vCPUs, and AWS LoadBalancers — and every hidden assumption surfaces fast.

In Part 01 of our "Showroom to Bare Metal" series, we rebuilt Red Hat's flagship OpenShift AI 3.x workshop on a single bare-metal Minisforum MS-01 running OpenShift 4.20 SNO (8 vCPU, 1x 8 GB NVIDIA RTX A1000, RHOAI 3.5.6 eus-3.5) — zero sed hacks, zero root SCCs, 100% declarative OpenShift YAML.

4 production realities cloud sandboxes rarely show:
1. Exact GQA KV-cache math (112 KiB/token): Why upstream's 20K context OOMs an 8 GB GPU at ~10 GiB — and why --max-model-len=2048 + --enforce-eager holds steady at 7,471 / 8,188 MiB with zero OOMs.
2. Hidden RHOAI 3.5.6 UI dependency: Direct vLLM API calls succeed without TrustyAI, yet Gen AI Playground throws HTTP 500 until trustyai: Managed registers the NemoGuardrails CRD.
3. Missing Max tokens slider in Playground UI: Why chat requests fail until OGXServer sets VLLM_MAX_TOKENS_1=1024 to satisfy input + max_tokens <= 2048.
4. Bare-metal platform: none Gateway API: Turning a stuck LoadBalancer <pending> llm-d Gateway into PROGRAMMED = True using ClusterIP parametersRef + a passthrough Route.

Live proof on one 50W bare-metal GPU:
• Llama-3.2-3B-Instruct (OCI ModelCar + vLLM v0.24.0): 70 tok/s | 117ms TTFT | 58°C (30% fan)
• Security & Ops: strict restricted-v2 SCC, +3.6 vCPU reclaimed declaratively via OLM, and live MCP server discovery

For teams deploying OpenShift AI on edge or on-prem hardware, which hidden assumption bit you first — GPU KV-cache sizing, Gateway API without a cloud LB, or operator CPU requests?

Full walkthrough (Dev.to): https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5
Declarative Manifests (zero secrets): https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a1

#RedHat #OpenShiftAI #RHOAI #vLLM #Kubernetes #EnterpriseAI #NVIDIA #MLOps #BareMetal
