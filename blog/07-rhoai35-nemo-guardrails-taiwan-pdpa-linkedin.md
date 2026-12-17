Your sovereign RAG pipeline finally hits 83.3% accuracy on an 8 GB bare-metal GPU.

Then Monday morning's security review arrives:
"Prove Taiwan PDPA Article 6 medical charts, National IDs, and 1,000x financial unit slips cannot cross the model boundary — with zero cloud egress and zero extra GPUs."

In Part 07 of our "Showroom to Bare Metal" series, we deployed Red Hat's TrustyAI-managed NVIDIA NeMo Guardrails on OpenShift AI 3.5.6 (0 MiB extra GPU VRAM, strict restricted-v2 SCC, zero-egress NetworkPolicy) and benchmarked 4 modes across 24 live Taiwan PDPA probes:

• Unprotected vLLM: 16.7% pass (0% attack block, 0% PII protection, 1,076 ms median)
• Enhanced ASCII Regex: 33.3% pass (missed full-width Chinese IME IDs, missed ID-less medical charts, and broke 66.7% of benign SKUs/tracking IDs)
• NeMo Deterministic (Tier 1 rules): 83.3% pass (7–11 ms blocks at 0 GPU tokens; missed veiled gray-zone and Base64 attacks)
• NeMo Smart Cascade (Tier 1 + selective Tier 2 judge): 94.4% pass, 100% attack recall (8/8), 100% PII protection (4/4), 100% output compliance, only 5.6% Tier 2 escalation, and 677 ms median latency — 37.1% faster than unprotected vLLM.

Two bare-metal RHOAI 3.5.6 surprises we solved declaratively:
1. TrustyAI Operator mountPath collision: Mounting 2+ ConfigMaps into one nemoConfigs profile fails silently — fixed by bundling 1 self-contained ConfigMap per profile.
2. The "Audit-Log Irony": Even with content capture off, RHOAI 3.5.6's NeMo server hardcodes verbose=True, leaking 19 raw PII strings to pod stdout — fixed declaratively in our custom guardrail action (19 -> 0 raw leaks while keeping 117 SHA-256 audit events and 0 leaks in MLflow 3.14).

How are your teams separating deterministic compliance rules (PII checksums, hard-blocks) from probabilistic AI judges in production?

Full walkthrough: https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7
Declarative Manifests (zero secrets): https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a4

#RedHat #OpenShiftAI #RHOAI #NVIDIANeMo #Guardrails #AIGovernance #TaiwanPDPA #Kubernetes #EnterpriseAI
