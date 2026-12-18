Most RAG demos look effortless because someone pre-sliced 2 clean pages before indexing.
Drop 293 untouched pages of real financial filings and cancer-drug rules in — and standard splitters break.

In Part 05 of our "Showroom to Bare Metal" series (Part 2 of our Sovereign RAG deep dive on OpenShift AI 3.5.6), we documented the exact ingestion pipeline with 250-DPI source crops from live Taiwan FSC annual reports (TSMC, Cathay FHC) and NHIA cancer-drug amendments:

• Double-page landscape financial tables: Replacing PyPDF text soup with Docling TableFormer + compact Markdown (54.6% less chunk bloat from whitespace trimming).
• Detached financial units and red corporate stamps: Preserving "NT$ in thousands" headers, accounting parentheses for negative numbers, and detached statement headings with their sibling numeric tables that standard chunkers split apart.
• 0-byte scanned CPA Audit Reports: Catching image-only signature pages where PyPDF returns 0 characters — and recovering 3,379 clean Traditional Chinese characters via Tesseract 5 OCR in 10.85 seconds.
• Fine-grained drug-reimbursement isolation: Keeping neighboring NHIA cancer-drug clauses (3-year vs. 5-year vs. 4-year rules) cleanly separated so the LLM never blends eligibility criteria.
• Borderless 2-column regulatory amendment tables: Using Docling bounding-box geometry (left-edge coordinate < 48% of page width) to drop legacy amendment columns, mark outdated Milvus chunks as superseded, and lock the updated NHIA drug price accurately.

What is the nastiest real-world PDF layout your RAG ingestion pipeline has had to survive — scanned sign-off pages, multi-page financial tables, or side-by-side policy amendments?

Full walkthrough: https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402
Declarative Manifests (zero secrets): https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a3

#RedHat #OpenShiftAI #RAG #Docling #Milvus #SovereignAI
