#!/usr/bin/env python3
"""Lab A3 Act 1 (Close Lab A2 TMMLU+ Cliffhanger) — Ingest Official Taiwan Administrative Law Statutes.
Fetches verbatim statutory articles directly from Taiwan Ministry of Justice (law.moj.gov.tw),
embeds with 100% Non-PRC IBM Granite 278M Multilingual, and indexes into Milvus 2.5
(`taiwan_sovereign_rag`, domain='law') with native ICU BM25 + HNSW Cosine.
"""
import hashlib
import os
import re
import time

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
os.environ["OMP_NUM_THREADS"] = "4"

import requests
import urllib3
from bs4 import BeautifulSoup
from pymilvus import MilvusClient
from sentence_transformers import SentenceTransformer

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

MILVUS_URI = os.environ.get("MILVUS_URI", "http://milvus.sr-a3-rag-zhtw.svc.cluster.local:19530")
COL = "taiwan_sovereign_rag"

# Official Taiwan MOJ pcodes covering Taiwan Administrative Law (TMMLU+ administrative_law)
STATUTES = [
    ("A0030055", "行政程序法"),
    ("A0030020", "訴願法"),
    ("A0030023", "行政執行法"),
    ("A0040003", "地方制度法"),
    ("S0020038", "公務員服務法"),
    ("S0040001", "公務人員考績法"),
    ("S0020001", "公務人員任用法"),
    ("A0030159", "憲法訴訟法"),
]


def fetch_statute(pcode: str, fallback_name: str):
    url = f"https://law.moj.gov.tw/LawClass/LawAll.aspx?pcode={pcode}"
    # Taiwan MOJ uses GPKI root CA (not bundled in Fedora/service-ca.crt)
    r = requests.get(url, headers={"User-Agent": "lab-a3-sovereign-rag/1.0"}, verify=False, timeout=30)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    t_el = soup.select_one("a#hlLawName") or soup.select_one("title")
    real_name = t_el.get_text(strip=True).split("-")[0].strip() if t_el else fallback_name
    articles = []
    for row in soup.select("div.law-reg-content div.row"):
        no_el = row.select_one("div.col-no")
        data_el = row.select_one("div.col-data")
        if not no_el or not data_el:
            continue
        art_no = re.sub(r"\s+", "", no_el.get_text(" ", strip=True))
        body = re.sub(r"\s+", " ", data_el.get_text(" ", strip=True))
        if not art_no or len(body) < 8:
            continue
        articles.append((art_no, body))
    return real_name, articles


def main():
    client = MilvusClient(uri=MILVUS_URI)
    if not client.has_collection(COL):
        raise RuntimeError(f"Collection '{COL}' not created yet — finish TSMC canary KFP run first!")

    # Remove prior law chunks for idempotency
    old = client.query(COL, filter='domain == "law"', output_fields=["id"], limit=16000)
    if old:
        client.delete(COL, ids=[r["id"] for r in old])
        print(f"[IDEMPOTENT] Cleared {len(old)} prior law chunks.")

    chunks = []
    for pcode, name in STATUTES:
        try:
            real_name, arts = fetch_statute(pcode, name)
            h = hashlib.sha256(f"{pcode}:{len(arts)}".encode()).hexdigest()[:16]
            for idx, (art_no, body) in enumerate(arts, 1):
                txt = f"[領域:LAW | 法規:{real_name}({pcode}) | 條次:{art_no} | 來源:law.moj.gov.tw]\n{real_name} {art_no}：{body[:1400]}"
                chunks.append({
                    "text": txt,
                    "domain": "law",
                    "company_code": pcode,
                    "clause_id": f"{pcode}-{art_no}",
                    "fiscal_year": "115",
                    "effective_date": "115/12/16",
                    "doc_hash": h,
                    "source_file": f"{pcode}-{real_name[:12]}.html",
                    "page_num": idx,
                    "chunk_kind": "statute_article",
                    "status": "active",
                })
            print(f"[FETCH] {real_name} ({pcode}): {len(arts)} articles", flush=True)
        except Exception as exc:
            print(f"[WARN] {name} ({pcode}) failed: {exc}", flush=True)

    t0 = time.time()
    model = SentenceTransformer("ibm-granite/granite-embedding-278m-multilingual", device="cpu", local_files_only=True).float()
    model.max_seq_length = 384
    texts = [c["text"] for c in chunks]
    vecs = model.encode(texts, batch_size=32, normalize_embeddings=True).tolist()
    rows = []
    for c, v in zip(chunks, vecs):
        row = dict(c)
        row["dense_vec"] = v
        rows.append(row)
    for i in range(0, len(rows), 100):
        client.insert(collection_name=COL, data=rows[i : i + 100])
    client.flush(COL)
    client.load_collection(COL)
    print(f"[DONE] Indexed {len(rows)} official MOJ statutory articles into Milvus 2.5 in {time.time()-t0:.1f}s!")


if __name__ == "__main__":
    main()
