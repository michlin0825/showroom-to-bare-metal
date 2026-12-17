Why do so many database, tokenizer, and VRAM issues stay invisible in managed cloud RAG — and which Taiwan Traditional Chinese failure modes still break in both cloud and on-prem?

In Part 04 of our "Showroom to Bare Metal" series (Part 1 of our 3-part Sovereign RAG deep dive), we stood up a 100% Non-PRC enterprise RAG foundation on bare-metal OpenShift AI 3.5.6 with Milvus 2.5.27 and Kubeflow Pipelines v2.

What we unpacked inside:
1. Managed cloud vs. sovereign on-prem reality check: Comparing AWS Bedrock's managed parsers, Textract Traditional Chinese support, and file-level sync against OpenShift AI's clause-level sovereign control.
2. 100% Non-PRC, commercial-safe 5-layer stack: Llama-3.2-3B, IBM Granite 278M embeddings, mMARCO reranker, Tesseract 5 Traditional Chinese OCR, and Milvus 2.5 ICU hybrid search.
3. Clean S3 storage separation: Isolating regulated source filings from Kubeflow Pipeline artifact runs for auditability.
4. 5 bare-metal platform lessons: Tracing a MariaDB latin1 UTF-8 crash byte-for-byte on Traditional Chinese characters, fixing an IBM Granite CPU bfloat16 stall, and cutting Docling Markdown whitespace bloat by 54.6%.
5. Peak filing burst economics: Modeling Taiwan's ~1,800 listed companies filing simultaneously (~180,000 pages) — scaling from 1 CPU worker (6.6 days) to 20 ephemeral KFP v2 ParallelFor workers (7.9 hours, scale-to-zero after filing season).

When evaluating RAG architectures for regulated enterprises, what drives your platform choice most — data residency, predictable burst TCO, or full parser control?

Full walkthrough (Dev.to): https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k
Declarative Manifests (zero secrets): https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a3

#RedHat #OpenShiftAI #RHOAI #EnterpriseRAG #SovereignAI #Kubernetes #Milvus #Docling #AWS
