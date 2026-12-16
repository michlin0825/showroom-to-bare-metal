# LinkedIn Companion Teaser — Post #02 (Lab A2 · Part 1: Hybrid MaaS Governance)
*(Held back for series publishing cadence — swap in live Dev.to URL before posting!)*

Serving one LLM on an 8 GB GPU is a demo.
Governing multi-tenant token quotas + cloud-burst failover behind ONE OpenAI-compatible gateway on bare metal? That's an enterprise AI platform.

In **Post #02** of my **Showroom to Bare Metal** series, I rebuilt Red Hat's `redhat-ai-inference` MaaS architecture on a single bare-metal OpenShift 4.20 SNO node (`8 vCPU`, `1× 8 GB RTX A1000`, `RHOAI 3.5.6 eus-3.5`) — routing BOTH local sovereign `Llama-3.2-3B` AND external `NVIDIA Nemotron 3.5 Super 120B` through ONE `maas-default-gateway`.

**4 real battle scars cloud sandboxes never show you:**
1. **`8 vCPU` survival tuning:** Reclaiming `+1.1 vCPU` declaratively via OLM Subscriptions & `Limitador.spec.resourceRequirements` (zero pod hacking).
2. **`platform: none` Gateway API:** Turning `maas-default-gateway` `PROGRAMMED = True` without AWS NLB or MetalLB (`reencrypt` Route + `--subresource=status` hostname patch).
3. **The undocumented IPP Secret trap:** Why `ExternalModel` returned `HTTP 500: authType 'apikey' credentials not found` until we traced `payload-processing` to its least-privilege informer label (`inference.llm-d.ai/ipp-managed=true`).
4. **Live Day-2 Model EOL (`HTTP 410 Gone`):** When upstream `meta/llama-3.3-70b-instruct` hit EOL mid-lab, a 1-line `spec.targetModel` GitOps edit cut over to live `nvidia/nemotron-3.5-super-vl-120b-a12b` in 4 seconds — zero client URL, key, or alias changes!

**Live proof on the same GPU:**
- `FREE` key (`100 tok/1m`): Call #1 `HTTP 200` (`106` tok) -> Call #2 **`HTTP 429`** (`Limitador`) · External `120B` -> **`HTTP 403`** (`Authorino`).
- `GOLD` key (`20k` local + `10k` cloud): **`HTTP 200`** uninterrupted on both Local `3B` AND Cloud `120B`.

Read the full walkthrough + declarative manifests: https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i
GitHub repo: https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a2

#RedHat #OpenShiftAI #RHOAI #Kubernetes #GatewayAPI #MaaS #EnterpriseAI #NVIDIA #Homelab #MLOps
