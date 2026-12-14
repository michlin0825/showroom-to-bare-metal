Cloud AI sandboxes hide the friction. Put Red Hat OpenShift AI 3.5.6 on an 8 GB NVIDIA RTX A1000 and an 8 vCPU Free ESXi 8 host, and every hidden assumption breaks fast.

I just got Llama-3.2-3B-Instruct running at 70 tok/s (117ms TTFT, 58°C) with RHOAI 3.5.6 Gen AI Playground, MCP discovery, and a bare-metal llm-d Gateway on a Minisforum MS-01 — zero sed hacks, zero root SCCs.

4 battle scars nobody warns you about:
• Exact GQA KV-cache math (112 KiB/token): why upstream 20K context OOMs an 8 GB GPU at ~10 GiB — and why --max-model-len=2048 + --enforce-eager holds rock-solid at 7471 / 8188 MiB.
• Hidden RHOAI 3.5.6 UI trap: direct vLLM API calls work without TrustyAI, but Playground throws HTTP 500 unless trustyai: Managed installs the NeMoGuardrails CRD.
• No Max tokens slider in Playground UI: patching OGXServer VLLM_MAX_TOKENS_1=1024 to satisfy input + max_tokens <= 2048.
• Bare-metal platform: none Gateway API: fixing LoadBalancer <pending> with ClusterIP parametersRef + passthrough Route.

Full deep dive + KV-cache math + 5 fixed-GPU levers: https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5
Clean modular YAMLs (00–08, zero secrets): https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a1

[Attach: assets/a1/01-playground-50tps-hero.png]

#RedHat #OpenShiftAI #vLLM #Kubernetes #LLMOps
