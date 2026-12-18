Data engineering beats parameter count — until a query hits multi-hop law or 10-digit financial math.
Naive RAG crashed 12/12 on our 8 GB GPU. Four fixes hit 83.3% accuracy — and 4.80x faster TTFT.

In Part 06 of our "Showroom to Bare Metal" series (the finale of our 3-part Sovereign RAG deep dive on OpenShift AI 3.5.6), we measured every retrieval stage, 8 GB GPU optimization, and compliance outcome in MLflow 3.14:

• 4-stage Milvus 2.5 retrieval progression across 293 untouched Taiwan pages: Standard BM25 (40% Recall@3) -> IBM Granite 278M dense (70%) -> Milvus 2.5 ICU Hybrid (80% in 4.3 ms) -> mMARCO reranker + Same-Page Companion (90.0% Recall@3, 0.850 MRR).
• 12-question compliance showdown: No-RAG scored 16.7% and Naive RAG crashed 12/12 with HTTP 400 context overflow — while our sovereign pipeline hit 83.3% (4/4 on NHIA rules and 2/2 abstentions, including 0 GPU tokens when the confidence gate short-circuits off-topic prompts).
• 8 GB GPU latency physics: Enabling vLLM prefix caching cut time-to-first-token (TTFT) by 79.2% (4.80x faster, 383.5 ms -> 79.9 ms), and tuning the CPU reranker budget cut reranking latency by 59.7%.
• Honest boundaries (closing Part 03's Taiwan TMMLU+ cliffhanger): We caught context poisoning on a 3B model, fixed it with an Adaptive Confidence Gate, and mapped clearly where lookup RAG shines (+66.6 pts) versus where multi-hop reasoning (cloud 120B burst) and deterministic tool-calling belong.

Have you seen RAG retrieval actually hurt a smaller model's accuracy before adding a confidence gate or reranker?

Full walkthrough: https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4
Declarative Manifests (zero secrets): https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a3

#RedHat #OpenShiftAI #RAG #Milvus #vLLM #EnterpriseAI
