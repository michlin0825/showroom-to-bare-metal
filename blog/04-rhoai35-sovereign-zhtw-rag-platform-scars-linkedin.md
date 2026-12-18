Managed cloud RAG hides database charsets, CJK tokenizers, and burst math behind one API call.
Move onto sovereign bare metal — and 5 platform traps surface before your first document indexes.

In Part 04 of our "Showroom to Bare Metal" series (Part 1 of our 3-part Sovereign RAG deep dive), we stood up a 100% Non-PRC enterprise RAG foundation on bare-metal OpenShift AI 3.5.6 with Milvus 2.5.27 and Kubeflow Pipelines v2 (KFP v2).

What we unpacked inside:
• Managed cloud vs. sovereign on-prem reality check: Comparing AWS Bedrock's managed parsers, Textract Traditional Chinese support, and file-level sync against OpenShift AI's clause-level sovereign control.
• 100% Non-PRC, commercial-safe 5-layer stack: Llama-3.2-3B, IBM Granite 278M embeddings, mMARCO reranker, Tesseract 5 Traditional Chinese OCR, and Milvus 2.5 ICU hybrid search.
• Clean S3 storage separation: Isolating regulated source filings from KFP v2 step artifacts to prevent webhook loops and keep audit trails clean.
• 5 bare-metal platform lessons: Including tracing a MariaDB latin1 UTF-8 crash byte-for-byte on Traditional Chinese characters, fixing an IBM Granite CPU bfloat16 stall, and cutting Docling Markdown whitespace bloat by 54.6%.
• Peak filing burst economics: Modeling Taiwan's Apr–Jun annual filing wave (~1,800 listed and OTC firms, ~180,000 pages) — scaling from 1 CPU worker (6.6 days) to 20 ephemeral KFP v2 parallel workers (7.9 hours at TSMC density, up to ~14.7 hours for dense IFRS-17 tables — scaling to zero after filing season).

When evaluating RAG architectures for regulated enterprises, what drives your platform choice most — data residency, predictable burst TCO, or full parser control?

Full walkthrough: https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k
Declarative Manifests (zero secrets): https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a3

#RedHat #OpenShiftAI #EnterpriseRAG #SovereignAI #Milvus #Kubernetes
