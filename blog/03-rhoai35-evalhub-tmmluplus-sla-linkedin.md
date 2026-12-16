# LinkedIn Companion Teaser — Post #03 (Lab A2 · Part 2: EvalHub, Taiwan TMMLU+, & Concurrency SLAs)
*(Held back for series publishing cadence — swap in live Dev.to URL before posting!)*

An `80%` score on English `arc_easy` can lull an AI team into false confidence.

In **Post #03** of my **Showroom to Bare Metal** series, I wired **EvalHub v1 + MLflow 3.14.0** into our bare-metal OpenShift AI 3.5.6 MaaS gateway, benchmarked **Taiwan Administrative Law (`ikala/tmmluplus`, Traditional Chinese `zh-TW`)**, and stress-tested a single `50W` `8 GB` NVIDIA RTX A1000 across **`C = 1 -> 24`** concurrent streaming users.

**What the live data actually proved:**
1. **The Sovereign Reality Check:** Local `Llama-3.2-3B` passed English `arc_easy` at **`80%`**, dropped to **`40%`** on `truthfulqa_mc1` and **`40%`** on Taiwan `TMMLU+` — and bursting to a **40× larger US frontier model (`NVIDIA Nemotron 3.5 Super 120B`)** lifted Taiwan law to **`70%`** (`+30%`), yet **still missed `30%`** of hyper-local Taiwan statutory rules! Bigger models help, **sovereign RAG & fine-tuning close the final compliance gap**.
2. **Two Real Bare-Metal Eval Scars:** Fixing EvalHub's Two-CA `HTTP 502` by injecting OpenShift's external Ingress CA (`ca_cert`) into `Secret/model-auth`, AND bypassing HuggingFace `datasets >= 4.0`'s ban on `tmmluplus.py` with a direct-CSV evaluator hardened with truncated exponential backoff + random jitter.
3. **Finding the Exact Capacity Knee (`1× 50W RTX A1000`):** vLLM continuous batching scaled **`19.1×`** (`27.2 -> 520.5 tok/s`, `~10.4 tok/s/W`, flat `7,475 MiB` VRAM), with **TTFT p95 pinpointing `C = 16`** (`372.2 tok/s`, `417 ms p95`, `82°C`) as the safe `<500 ms` interactive SLA ceiling before `C = 24` breaches (`603.5 ms`, `84°C`).
4. **Enterprise Scaling Bridge:** How those exact bare-metal physics map 1:1 to `8-GPU` NVLink (`DP`/`TP`/Prefill-Decode disaggregation) and `16+ GPU` `LeaderWorkerSet` clusters.

Read the full walkthrough + charts + manifests: https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel
GitHub repo: https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a2

#RedHat #OpenShiftAI #EvalHub #MLflow #NVIDIA #vLLM #SovereignAI #TMMLU #Benchmarks #EnterpriseAI
