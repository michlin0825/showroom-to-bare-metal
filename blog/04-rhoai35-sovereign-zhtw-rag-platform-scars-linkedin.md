Why did I never hit half of these database, tokenizer, and VRAM bugs when building RAG on AWS Bedrock + Claude — and which half STILL silently break on AWS in Taiwan zh-TW production?

Part 1 of our 3-part Sovereign Enterprise RAG deep dive on Red Hat OpenShift AI 3.5.6 (`MS-01` bare-metal SNO + `8 GB` RTX A1000 + `Milvus 2.5.27`) is now live!

Inside Part 1:
- Verified AWS Bedrock vs. Sovereign RHOAI 3.5.6 reality check (Bedrock free Default Parser vs. BDA/FM-as-a-Parser, Textract Category 3 zh-TW, OpenSearch Serverless `analysis-icu`, and file-level S3 sync vs. clause-level delta)
- 100% Non-PRC + Commercial-Safe 5-layer stack (`Llama-3.2-3B`, `IBM Granite 278M`, `mMARCO`, `Tesseract 5 chi_tra`, `Milvus 2.5 ICU`)
- Explicit S3 separation (`s3://s3-a3-rag-docs` Document Repo vs. `s3://pipelines` KFP Artifact Store)
- 5 real bare-metal scars — including a byte-for-byte trace of `mariadb-dspa` `latin1` (`Error 1366` on `領域` = `\xE9\xA0\x98\xE5\x9F\x9F`), 3 enterprise patterns to avoid it without DB hacks, and fixing the `IBM Granite 278M` CPU `bfloat16` stall + `-54.6%` Markdown space bloat
- Grounded Apr–Jun Taiwan FSC 1,800-company (`~180,000`-page) burst sizing math: `1` CPU worker (`6.6 days`) -> `20` ephemeral OpenShift KFP v2 `ParallelFor` CPU workers (`7.9 hrs`, scale-to-zero after June)

Read the full walkthrough + declarative manifests:
https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k

#OpenShiftAI #RHOAI #EnterpriseRAG #SovereignAI #Kubernetes #Milvus #AWS #RedHat #Docling
