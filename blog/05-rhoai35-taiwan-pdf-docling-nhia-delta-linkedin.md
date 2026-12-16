Most RAG tutorials look great because they pre-slice 2 clean pages before indexing. What happens when you drop ALL 293 untouched pages of real Taiwan FSC annual reports (TSMC 2330, Cathay FHC 2882) and NHIA cancer-drug amendments into OpenShift AI 3.5.6?

Part 2 of our 3-part Sovereign zh-TW RAG series is live — built as a bookmarkable field guide with 5 real 250-DPI original PDF red-box evidence crops:
- At-a-Glance Technique Cue Card mapping all 10 Taiwan RAG challenges (`C1`–`C10`)
- C1: Double-page landscape TSMC `p.65` spread (`PyPDF` soup vs. `Docling TableFormer + compact_md -54.6%`)
- C2: Cathay `2882` detached `單位：新台幣仟元`, accounting parentheses `( 2,969,734 )`, red corporate chop seals (`印鑑`), & Same-Page Companion Expansion
- C3: 0-byte scanned CPA Audit Report (`會計師查核報告`) -> `PyPDF: 0 chars` vs. `Tesseract 5 (chi_tra+eng): 3,379 chars` in `10.85s`
- C4: NHIA `9.1.1 Exemestane` (`3 years`, `tamoxifen` exclusion) isolated from neighboring `9.1.2` (`5 yrs`) & `9.1.3` (`2.5mg / 4 yrs`)
- C7 (Crown Jewel): Borderless 2-column NHIA `9.67.Ponatinib` `修訂對照表` -> Docling `bbox.l < 48%` spatial cut drops legacy `原給付規定`, flips old chunks to `[SUPERSEDED]` in `Milvus 2.5`, and row-locks `BC27269100` (`1,674 -> 1,215`)!

Read Part 2 with all real 250-DPI crops & code:
https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402

#OpenShiftAI #RAG #Docling #Milvus #OCR #Tesseract #TaiwanAI #LLM #DataEngineering
