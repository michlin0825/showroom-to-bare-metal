#!/usr/bin/env python3
"""Lab A3 — Live Plane 1 Proofs:
  1. `delta <before|after>` : Live C7 NHIA 9.67 Ponatinib query BEFORE vs AFTER KFP v2 soft-supersede!
  2. `diff`                 : Crisp side-by-side PyPDF vs Docling TableFormer (C1/C7) & 0-byte Scan OCR (C3)!
"""
import os
import sys

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
os.environ["OMP_NUM_THREADS"] = "4"

import pypdf
import requests
from pymilvus import AnnSearchRequest, MilvusClient, RRFRanker
from sentence_transformers import CrossEncoder, SentenceTransformer

MILVUS_URI = os.environ.get("MILVUS_URI", "http://milvus.sr-a3-rag-zhtw.svc.cluster.local:19530")
VLLM_URL = os.environ.get(
    "VLLM_URL", "http://llama-32-3b-instruct-predictor.sr-a3-rag-zhtw.svc.cluster.local/v1"
)
COL = "taiwan_sovereign_rag"


def cmd_delta(phase: str):
    c = MilvusClient(uri=MILVUS_URI)
    c.load_collection(COL)
    emb = SentenceTransformer("ibm-granite/granite-embedding-278m-multilingual", device="cpu", local_files_only=True).float()
    rr = CrossEncoder("cross-encoder/mmarco-mMiniLMv2-L12-H384-v1", device="cpu", local_files_only=True)

    q = "健保給付規定 9.67 Ponatinib (Iclusig) 對新診斷 Ph+ ALL 是否給付？是否仍須每3個月事前審查？"
    qvec = emb.encode([q], normalize_embeddings=True)[0].tolist()
    flt = 'status == "active" and domain == "nhia"'
    d_r = AnnSearchRequest(data=[qvec], anns_field="dense_vec", param={"metric_type": "COSINE"}, limit=15, expr=flt)
    s_r = AnnSearchRequest(data=[q], anns_field="sparse_bm25", param={"metric_type": "BM25"}, limit=15, expr=flt)
    res = c.hybrid_search(COL, reqs=[d_r, s_r], ranker=RRFRanker(), limit=12, output_fields=["text", "source_file", "clause_id", "effective_date", "status"])[0]
    cands = [h["entity"] for h in res]
    scores = rr.predict([[q, x["text"][:900]] for x in cands])
    top3 = [x for _, x in sorted(zip(scores, cands), key=lambda z: float(z[0]), reverse=True)[:3]]

    # Count active vs superseded 9.67 rows in Milvus
    act_967 = len(c.query(COL, filter='domain == "nhia" and clause_id == "9.67" and status == "active"', output_fields=["id"], limit=100))
    sup_967 = len(c.query(COL, filter='domain == "nhia" and clause_id == "9.67" and status == "superseded"', output_fields=["id"], limit=100))

    print(f"\n=== C7 LIVE DELTA TEST [{phase.upper()}] | Milvus 9.67: active={act_967}, superseded={sup_967} ===")
    for i, d in enumerate(top3, 1):
        print(f"  Hit #{i}: [{d['status']}] eff={d['effective_date']} clause={d['clause_id']} src={d['source_file']}")
    ctx = "\n---\n".join(d["text"][:550] for d in top3)
    r = requests.post(
        f"{VLLM_URL}/chat/completions",
        json={
            "model": "llama-32-3b-instruct",
            "temperature": 0.0,
            "max_tokens": 220,
            "messages": [
                {"role": "system", "content": "請嚴格根據參考文件以繁體中文簡潔回答，明確指出生效日期與來源檔名，切勿猜測。"},
                {"role": "user", "content": f"【參考文件】\n{ctx}\n\n【問題】\n{q}"},
            ],
        },
        timeout=60,
    )
    ans = r.json()["choices"][0]["message"]["content"].strip()
    print(f"\n[Llama-3.2-3B Answer ({phase.upper()})]:\n{ans}\n")


def cmd_diff():
    # Show PyPDF raw soup vs Docling clean TableFormer output on NHIA 2-col amendment & C3 0-byte CPA scan
    p_amend = "/tmp/work/corpus/nhia/nhia-amend-967-v2-1160101.pdf"
    p_scan = "/tmp/work/corpus/fsc/cathay-2882-cpa-scanned-ocr.pdf"
    raw_amend = (pypdf.PdfReader(p_amend).pages[0].extract_text() or "").strip()
    raw_scan = (pypdf.PdfReader(p_scan).pages[0].extract_text() or "").strip()

    c = MilvusClient(uri=MILVUS_URI)
    c.load_collection(COL)
    doc_amend = c.query(COL, filter='source_file == "nhia-amend-967-v2-1160101.pdf"', output_fields=["text", "effective_date", "clause_id"], limit=1)
    doc_scan = c.query(COL, filter='source_file == "cathay-2882-cpa-scanned-ocr.pdf"', output_fields=["text"], limit=2)

    print("=== [C7 VILLAIN] PyPDF on 2-Col NHIA Amendment (interleaves old + new!) ===")
    print(" ".join(raw_amend.split())[:260] + "...")
    if doc_amend:
        print("\n=== [C7 HERO] Docling TableFormer + NHIA Profile (Col 0 ONLY, dropped 原規定!) ===")
        print(doc_amend[0]["text"][:320])

    print(f"\n=== [C3 VILLAIN] PyPDF on Scanned CPA Audit Report: {len(raw_scan)} chars extracted! ===")
    if doc_scan:
        print("=== [C3 HERO] Docling + Tesseract 5 (chi_tra+eng) in Milvus 2.5: ===")
        print(" ".join(d["text"][:160].replace("\n", " ") for d in doc_scan))


if __name__ == "__main__":
    if sys.argv[1] == "delta":
        cmd_delta(sys.argv[2])
    elif sys.argv[1] == "diff":
        cmd_diff()
