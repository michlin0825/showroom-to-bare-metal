An 80% score on an English benchmark can lull an enterprise AI team into false confidence.
On Traditional Chinese Taiwan law, the same 3B model fell to 40% — and a 40x larger cloud model still missed 30%.

In Part 03 of our "Showroom to Bare Metal" series, we wired EvalHub v1 and MLflow 3.14 into our OpenShift AI 3.5.6 Model-as-a-Service (MaaS) gateway, benchmarked Traditional Chinese Taiwan Administrative Law (TMMLU+), and load-tested a single 50 W 8 GB RTX A1000 from C = 1 to 24 concurrent streaming users.

What the live numbers showed:
• The sovereign accuracy gap: Local Llama-3.2-3B scored 80% on English science (arc_easy), but dropped to 40% on Taiwan TMMLU+ law. Bursting to a 40x larger frontier model (NVIDIA Nemotron 3.5 Super 120B) lifted accuracy to 70% (+30 pts) — yet still missed 30% of local statutory nuances that require sovereign RAG.
• Two real bare-metal evaluation fixes: We resolved EvalHub's Two-CA HTTP 502 by injecting OpenShift's external Ingress CA into the auth Secret, and replaced deprecated Hugging Face dataset scripts with a resilient CSV evaluator.
• Finding the exact interactive SLA knee: vLLM continuous batching scaled 19.1x (27.2 -> 520.5 tok/s on flat 7,475 MiB VRAM), with p95 time-to-first-token (TTFT) pinpointing C = 16 (372.2 tok/s, 417 ms p95) as the safe < 500 ms ceiling before C = 24 breaches (603.5 ms).
• Enterprise scaling bridge: Those exact bare-metal physics map cleanly to 8-GPU NVLink and 16+ GPU LeaderWorkerSet clusters.

Which metric has surprised your team most when moving an LLM from pilot to production — local-language accuracy drops or p95 TTFT under real concurrency?

Full walkthrough: https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel
Declarative Manifests (zero secrets): https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a2

#RedHat #OpenShiftAI #EvalHub #MLflow #EnterpriseAI #NVIDIA
