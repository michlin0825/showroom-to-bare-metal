Your RAG pipeline finally hits 83.3% accuracy on a $3K 8 GB GPU.

Then Monday morning's CISO audit lands:
"Prove our patients' Taiwan PDPA Article 6 medical charts, National IDs, and 1,000x financial unit slips can't leak across the model boundary — with zero cloud egress and zero extra GPUs."

In Post #07 of "Showroom to Bare Metal," I deployed Red Hat's strategic TrustyAI-managed NVIDIA NeMo Guardrails on OpenShift AI 3.5.6 (retiring legacy FMS) on bare-metal RTX A1000 8 GB — with 0 MiB extra GPU VRAM — and benchmarked 4 modes across 24 live Taiwan PDPA probes (G1–G8):

- Raw vLLM (Unprotected): 16.7% pass (0% attack block, 0% PII protection, 1,076 ms p50)
- Enhanced ASCII Regex: 33.3% pass (missed full-width Chinese IME IDs, missed all ID-less PDPA Art. 6 medical charts, and broke 66.7% of benign SKUs/tracking IDs)
- NeMo Deterministic (Tier 1 Only): 83.3% pass (7.3–10.9 ms hard-blocks at 0 GPU tokens; missed veiled gray-zone & Base64 attacks)
- NeMo Smart Cascade (Tier 1 + Selective Tier 2 Judge): 94.4% pass, 100% attack block recall (8/8), 100% PII protection (4/4), 100% output compliance (catching Lab A3's 1,000x unit-drop trap for HITL review), only 5.6% Tier 2 escalation, and 677.0 ms median latency (-37.1% FASTER than unprotected vLLM!)

Two real RHOAI 3.5.6 bare-metal battle scars caught and fixed declaratively along the way:
1. TrustyAI Operator configMaps[] array bug: passing 2+ ConfigMaps in one nemoConfigs[] profile fails silently with duplicate /app/config/<name> mountPath rejection. Fix: strictly 1 self-contained ConfigMap per profile.
2. The literal "Audit-Log Irony": even with enable_content_capture: false, RHOAI 3.5.6's NeMo server image hardcodes LLMRails(..., verbose=True) in api.py:417 & checks.py:118 — dumping 19 raw unmasked PII strings straight to container stdout! A declarative logging guard in actions.py dropped raw PII leaks from 19 -> 0 while preserving 117 SHA-256 audit events and 0 leaks in MLflow 3.14.

Plus: why G2 (ID-less Art. 6 hard-block), G5 (NFKC + Taiwan MOI Mod-10 masking), and G6 (Luhn bidirectional scrubbing) need three different technologies — and an honest CISO blueprint for 4-Ring Defense-in-Depth + NVIDIA Garak (GA in RHOAI 3.5) continuous red-teaming.

Read the full deep dive (and grab all single-pass YAML manifests + the 24-probe harness at the bottom):
https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7

#OpenShiftAI #RHOAI #NVIDIANeMo #Guardrails #AIGovernance #TaiwanPDPA #Kubernetes #MLOps #RedHat #BareMetalAI
