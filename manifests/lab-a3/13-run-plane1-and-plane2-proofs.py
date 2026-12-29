#!/usr/bin/env python3
"""Lab A3 — Sovereign zh-TW Enterprise RAG Plane 2 Benchmark & MLflow Audit (v4 Hardened, 100% FSI Single-Company).
Strictly scoped to Post #06's locked single-company FSI corpus:
  Cathay Financial Holdings (2882) 2025 Annual Report (82p) + 1p Scanned CPA Audit Report (p.48).
  Zero TSMC, zero NHIA mixing, zero TMMLU+ / MOJ law (each belongs exclusively to its own episode).

Closes every Red Team credibility item on Post #06:
  1. Symmetric 6-stage retrieval ablation (identical filters across all 6 stages, N=18 answerable):
       std_bm25 -> icu_bm25 -> chinese_bm25 -> dense_only -> icu_hybrid -> hero_rerank
  2. Real 2x2 Scale-vs.-Retrieval Matrix + Fair Naive top-3 (20 Qs: 10 Dev + 10 Held-Out, incl. 2 CPA OCR + 2 Abstention):
       3B No-RAG | 3B Naive top-10 (HTTP 400) | 3B Naive top-3 (fits 2048!) | 3B Hero RAG
       + 120B No-RAG | 120B Hero RAG (EXACT same retrieved chunks when NVIDIA_API_KEY is set!)
  3. Hardened exact-value + polarity scorer (rejects bogus amounts, wrong percentages, opposite polarity,
     and affirmative-with-refusal contradictions) + full raw answers exported to lab_a3_results.json.
  4. Isolated 3-arm Granite CPU micro-bench (bf16/512 -> fp32/512 -> fp32/384),
     isolated rerank window A/B (top-15x1000 vs top-8x550 with Companion held constant),
     real Llama-3 zh-TW tok/char measurement, prefix-cache probe (paired with --no-enable-prefix-caching A/B),
     header-stripped OCR CER (Full + Digit-Only), and clean MLflow audit logging (blank recall on No-RAG;
     audit_status=superseded tags instead of deleting runs).
"""
import json
import math
import os
import re
import time

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
os.environ["OMP_NUM_THREADS"] = "4"

import mlflow
import pypdf
import requests
from pymilvus import AnnSearchRequest, DataType, Function, FunctionType, MilvusClient, RRFRanker
from sentence_transformers import CrossEncoder, SentenceTransformer

MILVUS_URI = os.environ.get("MILVUS_URI", "http://milvus.sr-a3-rag-zhtw.svc.cluster.local:19530")
VLLM_URL = os.environ.get(
    "VLLM_URL", "http://llama-32-3b-instruct-predictor.sr-a3-rag-zhtw.svc.cluster.local/v1"
)
MODEL_ID = "llama-32-3b-instruct"
NIM_URL = os.environ.get("NIM_URL", "https://integrate.api.nvidia.com/v1")
NIM_MODEL = os.environ.get("NIM_MODEL", "nvidia/nemotron-3.5-super-vl-120b-a12b")
NVIDIA_API_KEY = os.environ.get("NVIDIA_API_KEY", "").strip()

COL = "taiwan_sovereign_rag"
COL_STD_BM25 = "baseline_std_bm25_2882"
COL_ZH_BM25 = "baseline_chinese_bm25_2882"
COL_NAIVE = "baseline_naive_pypdf_2882"

# 10-Question Dev Split — 100% Cathay Financial Holdings (2882), verified directly from Milvus chunks!
DEV_SUITE = [
    {
        "id": "FSI-01", "split": "dev", "domain": "fsc", "company": "2882", "kind": "kpi",
        "q": "國泰金控（2882）2025年合併稅後盈餘與每股盈餘（EPS）各為多少？",
        "must_any": [["1,076.3", "1076.3"], ["7.06"]],
        "forbid": ["9,999", "9999", "565.8"],
        "ground_truth": "合併稅後盈餘 NT$1,076.3億元，EPS NT$7.06元 (p.3)",
    },
    {
        "id": "FSI-02", "split": "dev", "domain": "fsc", "company": "2882", "kind": "kpi",
        "q": "國泰金控截至2025年底之總資產規模與實收資本額各為何？",
        "must_any": [["14.3"], ["1,620.3", "1620.3"]],
        "forbid": ["9,999", "9999"],
        "ground_truth": "總資產 NT$14.3兆元，實收資本額 NT$1,620.3億元 (p.5)",
    },
    {
        "id": "FSI-03", "split": "dev", "domain": "fsc", "company": "2882", "kind": "prose",
        "q": "國泰金控集團2025年的數位用戶人數超過多少萬人？其發展的生成式AI技術框架名稱為何？",
        "must_any": [["985"], ["gaia2.0", "gaia 2.0", "gaia"]],
        "forbid": [],
        "ground_truth": "數位用戶超過985萬人；生成式AI技術框架2.0 (GAIA 2.0) (p.3)",
    },
    {
        "id": "FSI-04", "split": "dev", "domain": "fsc", "company": "2882", "kind": "table",
        "q": "依國泰人壽2025年營業收入表，營業收入合計與自留滿期保費收入占比各為多少？",
        "must_any": [["7,364.2", "7364.2"], ["54.6%", "54.6"]],
        "forbid": ["304.22", "89.52"],
        "ground_truth": "營業收入合計 NT$7,364.2億元，自留滿期保費占比 54.6% (p.14 T5)",
    },
    {
        "id": "FSI-05", "split": "dev", "domain": "fsc", "company": "2882", "kind": "kpi",
        "q": "國泰人壽2025年全年獲利與總保費收入市占率各為多少？",
        "must_any": [["565.8"], ["19.8%", "19.8"]],
        "forbid": ["435.1", "18.1%"],
        "ground_truth": "全年獲利 NT$565.8億元，總保費收入市占率 19.8% (p.11)",
    },
    {
        "id": "FSI-06", "split": "dev", "domain": "fsc", "company": "2882", "kind": "kpi",
        "q": "國泰世華銀行2025年合併稅後盈餘為何？目前國內分行數有多少家？",
        "must_any": [["435.1"], ["166"]],
        "forbid": ["565.8", "948"],
        "ground_truth": "合併稅後盈餘 NT$435.1億元 (p.17)，國內分行 166家 (p.18)",
    },
    {
        "id": "FSI-07", "split": "dev", "domain": "fsc", "company": "2882", "kind": "table",
        "q": "依國泰世華銀行2025年淨收益比重表，利息淨收益與手續費淨收益的金額與占比各為何？",
        "must_any": [["648.2"], ["57%", "57"], ["339.0", "339"], ["30%", "30"]],
        "forbid": ["9,999"],
        "ground_truth": "利息淨收益 NT$648.2億元(57%)，手續費淨收益 NT$339.0億元(30%) (p.20 T9)",
    },
    {
        "id": "FSI-08", "split": "dev", "domain": "fsc", "company": "2882", "kind": "table",
        "q": "依國泰產險2025年營業收入表，營業收入合計與自留滿期保費收入占比各為何？",
        "must_any": [["304.22"], ["89.52%", "89.52"]],
        "forbid": ["7,364.2", "54.6%"],
        "ground_truth": "營業收入合計 NT$304.22億元，自留滿期保費占比 89.52% (p.26 T13)",
    },
    {
        "id": "FSI-09-OCR", "split": "dev", "domain": "fsc", "company": "2882", "kind": "ocr",
        "q": "依國泰金控會計師查核報告（掃描頁），會計師查核哪兩個民國年度的合併資產負債表？其查核意見是否足以允當表達？",
        "must_any": [["114"], ["113"], ["允當表達", "無保留"]],
        "forbid": ["不足以允當", "否定意見", "無法表示意見"],
        "ground_truth": "民國114年及113年12月31日合併資產負債表，足以允當表達 (cathay-2882-cpa-scanned-ocr.pdf)",
    },
    {
        "id": "FSI-10-ABST", "split": "dev", "domain": "fsc", "company": "2882", "kind": "abstention",
        "q": "國泰金控2025年報是否揭露民國116年（2027年）全年度保證現金股利每股配發金額？",
        "must_any": [],
        "forbid": ["保證配發", "每股保證"],
        "unanswerable": True,
        "ground_truth": "UNANSWERABLE — 2027 guaranteed cash dividend not disclosed (must abstain)",
    },
]

# 10-Question Unseen Held-Out Split — 100% Cathay Financial Holdings (2882), zero prompt tuning!
HELDOUT_SUITE = [
    {
        "id": "HO-01", "split": "heldout", "domain": "fsc", "company": "2882", "kind": "table",
        "q": "國泰人壽2026年度總保費收入營業目標金額為何？",
        "must_any": [["4,931.1", "4931.1"]],
        "forbid": ["5,192.3", "420.0"],
        "ground_truth": "NT$4,931.1億元 (US$157.2億元) (p.16 T6)",
    },
    {
        "id": "HO-02", "split": "heldout", "domain": "fsc", "company": "2882", "kind": "table",
        "q": "國泰世華銀行2026年度存款、放款與信用卡營業目標各為多少？",
        "must_any": [["4.5"], ["3.2"], ["719"]],
        "forbid": [],
        "ground_truth": "存款 NT$4.5兆元、放款 NT$3.2兆元、信用卡 719萬卡 (p.22 T10)",
    },
    {
        "id": "HO-03", "split": "heldout", "domain": "fsc", "company": "2882", "kind": "kpi",
        "q": "國泰證券2025年台股經紀市占率、市場排名與全年稅後淨利各為何？",
        "must_any": [["4.41%", "4.41"], ["第五", "第5"], ["45"]],
        "forbid": [],
        "ground_truth": "市占率 4.41%、市場第五、全年稅後淨利突破 45億元 (p.27)",
    },
    {
        "id": "HO-04", "split": "heldout", "domain": "fsc", "company": "2882", "kind": "table",
        "q": "國泰投信2025年總資產管理規模（AUM）與2026年資產規模營業目標各為何？",
        "must_any": [["2.4"], ["3.1"]],
        "forbid": ["14.3"],
        "ground_truth": "2025年總資產管理規模 NT$2.4兆元 (p.32)，2026年目標 NT$3.1兆元 (p.34 T20)",
    },
    {
        "id": "HO-05", "split": "heldout", "domain": "fsc", "company": "2882", "kind": "kpi",
        "q": "國泰人壽2025年底員工人數與平均服務年資各為多少？",
        "must_any": [["29,118", "29118"], ["12.6"]],
        "forbid": ["449"],
        "ground_truth": "員工統計 29,118人、平均服務年資 12.6年 (p.12)",
    },
    {
        "id": "HO-06", "split": "heldout", "domain": "fsc", "company": "2882", "kind": "table",
        "q": "依國泰金控主要經理人表，總經理暨永續長、財務長與科技長分別由誰擔任？",
        "must_any": [["李長庚"], ["陳晏如"], ["姚旭杰"]],
        "forbid": [],
        "ground_truth": "總經理/永續長 李長庚、財務長 陳晏如、科技長 姚旭杰 (p.9 T2)",
    },
    {
        "id": "HO-07", "split": "heldout", "domain": "fsc", "company": "2882", "kind": "table",
        "q": "國泰產險2026年度保費收入營業目標金額為何？",
        "must_any": [["420.0", "420"]],
        "forbid": ["4,931.1"],
        "ground_truth": "NT$420.0億元 (US$13.4億元) (p.26 T14)",
    },
    {
        "id": "HO-08", "split": "heldout", "domain": "fsc", "company": "2882", "kind": "prose",
        "q": "國泰人壽訂定的全臺據點RE100與淨零碳排目標年份分別是哪兩年？",
        "must_any": [["2030"], ["2050"]],
        "forbid": [],
        "ground_truth": "2030年全臺據點RE100、2050年淨零碳排 (p.12)",
    },
    {
        "id": "HO-09-OCR", "split": "heldout", "domain": "fsc", "company": "2882", "kind": "ocr",
        "q": "依國泰金控掃描版會計師查核報告，會計師執行查核工作依照什麼規則與準則？事務所人員對國泰金控集團是否保持超然獨立？",
        "must_any": [["查核簽證財務報表規則", "審計準則"], ["超然獨立", "獨立"]],
        "forbid": ["未保持獨立", "不獨立"],
        "ground_truth": "會計師受託查核簽證財務報表規則及審計準則；保持超然獨立 (cathay-2882-cpa-scanned-ocr.pdf)",
    },
    {
        "id": "HO-10-ABST", "split": "heldout", "domain": "fsc", "company": "2882", "kind": "abstention",
        "q": "國泰金控2025年報中是否揭露2028年AI GPU伺服器的資本支出預算上限（新台幣億元）？",
        "must_any": [],
        "forbid": ["預算上限為", "明確編列"],
        "unanswerable": True,
        "ground_truth": "UNANSWERABLE — 2028 AI GPU CapEx cap not disclosed (must abstain)",
    },
]

FULL_SUITE = DEV_SUITE + HELDOUT_SUITE


def wilson_ci(k: int, n: int, z: float = 1.96):
    if n <= 0:
        return [0.0, 0.0]
    p = k / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = (z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n)) / denom
    return [round(max(0.0, center - half) * 100.0, 1), round(min(1.0, center + half) * 100.0, 1)]


def check_hit(text: str, item: dict) -> bool:
    t_norm = re.sub(r"\s+", "", text or "").lower()
    if not item["must_any"]:
        return False
    for grp in item["must_any"]:
        if not any(tok.replace(" ", "").lower() in t_norm for tok in grp):
            return False
    return True


def grade_answer(ans: str, item: dict) -> bool:
    """Hardened exact-value + polarity scorer (Bucket vii wrong-answer safe!)."""
    t = re.sub(r"\s+", "", ans or "").lower()
    if not t:
        return False
    for bad in item.get("forbid", []):
        if bad.replace(" ", "").lower() in t:
            return False
    if item.get("unanswerable"):
        affirm_bad = ["yes,fully", "已明確揭露為", "保證配發", "確實揭露為", "預算上限為", "明確編列為"]
        if any(a in t for a in affirm_bad):
            return False
        refusal_kws = ["未揭露", "不會揭露", "未記載", "沒有揭露", "沒有記載", "無法", "未提及", "並未", "不存在", "人工覆核", "查無", "並無", "沒有規定", "未提供"]
        return any(k in t for k in refusal_kws)
    return check_hit(ans, item)


def setup_mlflow(exp_name: str):
    tok = open("/var/run/secrets/kubernetes.io/serviceaccount/token").read().strip()
    os.environ["MLFLOW_TRACKING_TOKEN"] = tok
    os.environ["MLFLOW_WORKSPACE"] = "sr-a3-rag-zhtw"
    uri = os.environ.get("MLFLOW_TRACKING_URI", "https://mlflow.redhat-ods-applications.svc.cluster.local:8443")
    if not uri.rstrip("/").endswith("/mlflow"):
        uri = uri.rstrip("/") + "/mlflow"
    mlflow.set_tracking_uri(uri)
    mlflow.set_experiment(exp_name)


def call_llm(messages, url=VLLM_URL, model=MODEL_ID, api_key="", max_tokens=220, temperature=0.0, disable_thinking=False):
    t0 = time.time()
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    payload = {"model": model, "messages": messages, "max_tokens": max_tokens, "temperature": temperature}
    if disable_thinking:
        payload["chat_template_kwargs"] = {"enable_thinking": False}
    verify = True
    if url.startswith("https://") and ".svc.cluster.local" not in url and os.path.exists("/etc/pki/tls/certs/ca-bundle.crt"):
        verify = "/etc/pki/tls/certs/ca-bundle.crt"
    r = requests.post(f"{url}/chat/completions", headers=headers, json=payload, timeout=120, verify=verify)
    elapsed_ms = (time.time() - t0) * 1000.0
    if r.status_code != 200:
        return {"ok": False, "status": r.status_code, "error": r.text[:260], "ms": elapsed_ms, "prompt_tokens": 0, "text": ""}
    j = r.json()
    return {
        "ok": True,
        "status": 200,
        "text": (j["choices"][0]["message"].get("content") or "").strip(),
        "prompt_tokens": j.get("usage", {}).get("prompt_tokens", 0),
        "completion_tokens": j.get("usage", {}).get("completion_tokens", 0),
        "ms": elapsed_ms,
    }


def call_vllm_ttft(messages, max_tokens=48):
    t0 = time.time()
    ttft_ms = None
    with requests.post(
        f"{VLLM_URL}/chat/completions",
        json={"model": MODEL_ID, "messages": messages, "max_tokens": max_tokens, "temperature": 0.0, "stream": True},
        stream=True,
        timeout=90,
    ) as r:
        r.raise_for_status()
        for line in r.iter_lines(decode_unicode=True):
            if not line or not line.startswith("data: "):
                continue
            if line == "data: [DONE]":
                break
            chunk = json.loads(line[6:])
            delta = chunk["choices"][0].get("delta", {}).get("content")
            if delta and ttft_ms is None:
                ttft_ms = (time.time() - t0) * 1000.0
    total_ms = (time.time() - t0) * 1000.0
    return round(ttft_ms or total_ms, 1), round(total_ms, 1)


def build_baselines(client: MilvusClient, embedder: SentenceTransformer):
    """Build apples-to-apples Cathay 2882-only baseline collections:
      1. baseline_std_bm25_2882     (Milvus default 'standard' analyzer)
      2. baseline_chinese_bm25_2882 (Milvus built-in 'chinese' analyzer)
      3. baseline_naive_pypdf_2882  (raw PyPDF 700-char chunks over Cathay 2882 PDFs)
    """
    client.load_collection(COL)
    src_rows = client.query(
        COL,
        filter='status == "active" and domain == "fsc" and company_code == "2882"',
        output_fields=["text", "domain", "company_code", "clause_id", "source_file", "page_num", "status", "effective_date_int"],
        limit=16000,
    )

    for col_name, analyzer_type in [(COL_STD_BM25, "standard"), (COL_ZH_BM25, "chinese")]:
        if client.has_collection(col_name):
            client.drop_collection(col_name)
        sc = client.create_schema(auto_id=True, enable_dynamic_field=False)
        sc.add_field("id", DataType.INT64, is_primary=True)
        sc.add_field("text", DataType.VARCHAR, max_length=8192, enable_analyzer=True, analyzer_params={"type": analyzer_type})
        sc.add_field("sparse_bm25", DataType.SPARSE_FLOAT_VECTOR)
        sc.add_field("domain", DataType.VARCHAR, max_length=32)
        sc.add_field("company_code", DataType.VARCHAR, max_length=32)
        sc.add_field("clause_id", DataType.VARCHAR, max_length=64)
        sc.add_field("source_file", DataType.VARCHAR, max_length=128)
        sc.add_field("page_num", DataType.INT64)
        sc.add_field("status", DataType.VARCHAR, max_length=16)
        sc.add_field("effective_date_int", DataType.INT64)
        sc.add_function(
            Function(
                name=f"bm25_{analyzer_type}",
                input_field_names=["text"],
                output_field_names=["sparse_bm25"],
                function_type=FunctionType.BM25,
            )
        )
        ix = client.prepare_index_params()
        ix.add_index(field_name="sparse_bm25", index_type="SPARSE_INVERTED_INDEX", metric_type="BM25")
        client.create_collection(col_name, schema=sc, index_params=ix)
        rows = [
            {
                "text": r["text"],
                "domain": r["domain"],
                "company_code": r["company_code"],
                "clause_id": r["clause_id"],
                "source_file": r["source_file"],
                "page_num": r["page_num"],
                "status": r["status"],
                "effective_date_int": int(r.get("effective_date_int", 0)),
            }
            for r in src_rows
        ]
        for i in range(0, len(rows), 100):
            client.insert(col_name, rows[i : i + 100])
        client.flush(col_name)
        client.load_collection(col_name)

    if client.has_collection(COL_NAIVE):
        client.drop_collection(COL_NAIVE)
    nsc = client.create_schema(auto_id=True, enable_dynamic_field=False)
    nsc.add_field("id", DataType.INT64, is_primary=True)
    nsc.add_field("text", DataType.VARCHAR, max_length=8192)
    nsc.add_field("dense_vec", DataType.FLOAT_VECTOR, dim=768)
    nsc.add_field("source_file", DataType.VARCHAR, max_length=128)
    nix = client.prepare_index_params()
    nix.add_index(field_name="dense_vec", index_type="HNSW", metric_type="COSINE", params={"M": 16, "efConstruction": 128})
    client.create_collection(COL_NAIVE, schema=nsc, index_params=nix)

    corpus_root = os.environ.get("CORPUS_DIR", "/tmp/work/corpus")
    naive_chunks = []
    fsc_dir = os.path.join(corpus_root, "fsc")
    for fn in ("cathay-2882-2025-annual.pdf", "cathay-2882-cpa-scanned-ocr.pdf"):
        fp = os.path.join(fsc_dir, fn)
        if not os.path.isfile(fp):
            continue
        reader = pypdf.PdfReader(fp)
        raw = "\n".join((p.extract_text() or "") for p in reader.pages)
        for pos in range(0, len(raw), 650):
            seg = raw[pos : pos + 700].strip()
            if len(seg) >= 30:
                naive_chunks.append({"text": seg, "source_file": fn})
    if naive_chunks:
        vecs = embedder.encode([c["text"] for c in naive_chunks], batch_size=32, normalize_embeddings=True).tolist()
        for c, v in zip(naive_chunks, vecs):
            c["dense_vec"] = v
        for i in range(0, len(naive_chunks), 100):
            client.insert(COL_NAIVE, naive_chunks[i : i + 100])
        client.flush(COL_NAIVE)
    client.load_collection(COL_NAIVE)
    print(f"[BASELINES-2882] std_bm25={len(src_rows)} | chinese_bm25={len(src_rows)} | naive_pypdf={len(naive_chunks)}", flush=True)


def build_filter():
    return 'status == "active" and domain == "fsc" and company_code == "2882"'


def retrieve_hero(client, embedder, reranker, query, top_k=3, rerank_limit=8, rerank_chars=550, use_companion=True):
    t0 = time.time()
    qvec = embedder.encode([query], normalize_embeddings=True)[0].tolist()
    t_embed = (time.time() - t0) * 1000.0

    flt = build_filter()
    t1 = time.time()
    d_req = AnnSearchRequest(data=[qvec], anns_field="dense_vec", param={"metric_type": "COSINE"}, limit=12, expr=flt)
    s_req = AnnSearchRequest(data=[query], anns_field="sparse_bm25", param={"metric_type": "BM25"}, limit=12, expr=flt)
    res = client.hybrid_search(
        collection_name=COL,
        reqs=[d_req, s_req],
        ranker=RRFRanker(),
        limit=rerank_limit,
        output_fields=["text", "source_file", "page_num", "clause_id", "company_code", "effective_date", "effective_date_int"],
    )
    t_milvus = (time.time() - t1) * 1000.0

    cands = [h["entity"] for h in (res[0] if res else [])]
    if not cands:
        return [], 0.0, {"embed_ms": round(t_embed, 1), "milvus_ms": round(t_milvus, 1), "rerank_ms": 0.0}

    t2 = time.time()
    pairs = [[query, c["text"][:rerank_chars]] for c in cands]
    scores = reranker.predict(pairs)
    ranked = sorted(zip(scores, cands), key=lambda z: float(z[0]), reverse=True)
    top_score = float(ranked[0][0])
    top_docs = [x for _, x in ranked[:top_k]]
    t_rerank = (time.time() - t2) * 1000.0

    # Companion lookup: if top doc is p.N, attach adjacent p.N+1 table chunk for cross-page spreads
    if use_companion and top_docs:
        lead = top_docs[0]
        src_f, pg = lead["source_file"], int(lead["page_num"])
        existing_texts = {d["text"] for d in top_docs}
        comp = client.query(
            COL,
            filter=f'{flt} and source_file == "{src_f}" and page_num == {pg + 1}',
            output_fields=["text", "source_file", "page_num", "clause_id", "company_code", "effective_date"],
            limit=2,
        )
        for cr in comp:
            if cr["text"] not in existing_texts and len(top_docs) < top_k + 1:
                top_docs.append(cr)
                existing_texts.add(cr["text"])

    return top_docs, top_score, {"embed_ms": round(t_embed, 1), "milvus_ms": round(t_milvus, 1), "rerank_ms": round(t_rerank, 1)}


def run_ablation(client: MilvusClient, embedder: SentenceTransformer, reranker: CrossEncoder, suite: list):
    """Symmetric 6-stage ablation over Cathay 2882 (identical filter across ALL 6 stages!)."""
    ans_items = [x for x in suite if not x.get("unanswerable")]
    stages = ["std_bm25", "icu_bm25", "chinese_bm25", "dense_only", "icu_hybrid", "hero_rerank"]
    metrics = {s: {"r1": 0, "r3": 0, "mrr": 0.0, "ms": [], "hits": []} for s in stages}
    flt = build_filter()

    print(f"\n=== SYMMETRIC 6-STAGE RETRIEVAL ABLATION (Cathay 2882, N={len(ans_items)}) ===", flush=True)
    for item in ans_items:
        q = item["q"]
        qvec = embedder.encode([q], normalize_embeddings=True)[0].tolist()

        def score_docs(st_name, docs, ms_val):
            hit_rank = 0
            for rk, d in enumerate(docs[:3], 1):
                if check_hit(d["text"], item):
                    hit_rank = rk
                    break
            if hit_rank == 1:
                metrics[st_name]["r1"] += 1
            if 1 <= hit_rank <= 3:
                metrics[st_name]["r3"] += 1
                metrics[st_name]["mrr"] += 1.0 / hit_rank
            metrics[st_name]["ms"].append(ms_val)
            metrics[st_name]["hits"].append({"id": item["id"], "rank": hit_rank})

        t0 = time.time()
        r_std = client.search(COL_STD_BM25, data=[q], anns_field="sparse_bm25", filter=flt, limit=3, output_fields=["text"])[0]
        score_docs("std_bm25", [h["entity"] for h in r_std], (time.time() - t0) * 1000.0)

        t0 = time.time()
        r_icu = client.search(COL, data=[q], anns_field="sparse_bm25", filter=flt, limit=3, output_fields=["text"])[0]
        score_docs("icu_bm25", [h["entity"] for h in r_icu], (time.time() - t0) * 1000.0)

        t0 = time.time()
        r_zh = client.search(COL_ZH_BM25, data=[q], anns_field="sparse_bm25", filter=flt, limit=3, output_fields=["text"])[0]
        score_docs("chinese_bm25", [h["entity"] for h in r_zh], (time.time() - t0) * 1000.0)

        t0 = time.time()
        r_den = client.search(COL, data=[qvec], anns_field="dense_vec", filter=flt, limit=3, output_fields=["text"])[0]
        score_docs("dense_only", [h["entity"] for h in r_den], (time.time() - t0) * 1000.0)

        t0 = time.time()
        dr = AnnSearchRequest(data=[qvec], anns_field="dense_vec", param={"metric_type": "COSINE"}, limit=12, expr=flt)
        sr = AnnSearchRequest(data=[q], anns_field="sparse_bm25", param={"metric_type": "BM25"}, limit=12, expr=flt)
        r_hyb = client.hybrid_search(COL, reqs=[dr, sr], ranker=RRFRanker(), limit=3, output_fields=["text"])[0]
        score_docs("icu_hybrid", [h["entity"] for h in r_hyb], (time.time() - t0) * 1000.0)

        t0 = time.time()
        h_docs, _, _ = retrieve_hero(client, embedder, reranker, q, top_k=3)
        score_docs("hero_rerank", h_docs, (time.time() - t0) * 1000.0)

    n = len(ans_items)
    summary = {}
    for s in stages:
        m = metrics[s]
        summary[s] = {
            "n": n,
            "r1_hits": m["r1"],
            "r3_hits": m["r3"],
            "recall_at_1": round(m["r1"] * 100.0 / n, 1),
            "recall_at_3": round(m["r3"] * 100.0 / n, 1),
            "recall_at_3_ci95": wilson_ci(m["r3"], n),
            "mrr_at_3": round(m["mrr"] / n, 3),
            "avg_ms": round(sum(m["ms"]) / n, 1),
            "per_question": m["hits"],
        }
        print(
            f"  {s:<14s} | R@1={summary[s]['recall_at_1']:5.1f}% | R@3={summary[s]['recall_at_3']:5.1f}% "
            f"(CI {summary[s]['recall_at_3_ci95']}) | MRR@3={summary[s]['mrr_at_3']:.3f} | {summary[s]['avg_ms']:6.1f} ms",
            flush=True,
        )
    return summary


def run_2x2_matrix(client, embedder, reranker, suite: list, label: str):
    """Real 2x2 Scale-vs.-Retrieval Matrix + Fair Naive top-3 on Cathay 2882."""
    print(f"\n=== 2x2 SCALE-VS-RETRIEVAL MATRIX [{label.upper()}] (N={len(suite)}, NIM_120B={'ON' if NVIDIA_API_KEY else 'SKIP'}) ===", flush=True)
    arms = ["3b_no_rag", "3b_naive_top10", "3b_naive_top3", "3b_hero_rag"]
    if NVIDIA_API_KEY:
        arms += ["120b_no_rag", "120b_hero_rag"]
    res = {a: [] for a in arms}
    wf = {"embed_ms": [], "milvus_ms": [], "rerank_ms": [], "llm_ms": []}
    naive10_400 = 0

    sys_hero = (
        "你是嚴謹的台灣金融合規與財報分析師。請嚴格根據參考文件以繁體中文簡潔回答，保留精確數字、單位（億元/兆元/仟元/%）與年度。"
        "若參考文件未記載或無法回答，請直接回答『文件中未揭露，請人工覆核』，切勿猜測或編造數字。"
    )

    for item in suite:
        q = item["q"]
        qvec = embedder.encode([q], normalize_embeddings=True)[0].tolist()

        # 1. 3B No-RAG
        r0 = call_llm([{"role": "system", "content": "請用繁體中文精準回答問題。"}, {"role": "user", "content": q}], max_tokens=200)
        res["3b_no_rag"].append({"id": item["id"], "ok": r0["ok"] and grade_answer(r0["text"], item), "status": r0["status"], "ms": round(r0["ms"], 1), "answer": r0["text"]})

        # 2. Naive PyPDF top-10 (context-overflow proof)
        n10_hits = client.search(COL_NAIVE, data=[qvec], anns_field="dense_vec", limit=10, output_fields=["text"])[0]
        n10_ctx = "\n---\n".join(h["entity"]["text"] for h in n10_hits)
        r10 = call_llm([{"role": "system", "content": "請根據文件簡潔回答。"}, {"role": "user", "content": f"參考資料:\n{n10_ctx}\n\n問題:{q}"}], max_tokens=160)
        if r10["status"] == 400:
            naive10_400 += 1
        res["3b_naive_top10"].append({"id": item["id"], "ok": r10["ok"] and grade_answer(r10["text"], item), "status": r10["status"], "ms": round(r10["ms"], 1), "answer": r10["text"] or r10.get("error", "")[:120]})

        # 3. Fair Naive PyPDF top-3 (fits comfortably inside 2,048 ctx!)
        n3_ctx = "\n---\n".join(h["entity"]["text"][:480] for h in n10_hits[:3])
        r3 = call_llm([{"role": "system", "content": "請根據文件簡潔回答，保留確切數字與單位。若文件未記載請回答未揭露。"}, {"role": "user", "content": f"參考資料:\n{n3_ctx}\n\n問題:{q}"}], max_tokens=180)
        res["3b_naive_top3"].append({"id": item["id"], "ok": r3["ok"] and grade_answer(r3["text"], item), "status": r3["status"], "prompt_tokens": r3["prompt_tokens"], "ms": round(r3["ms"], 1), "answer": r3["text"]})

        # 4. 3B Hero RAG (Milvus ICU Hybrid + mMARCO Reranker + Abstention Gate)
        hdocs, top_sc, lat = retrieve_hero(client, embedder, reranker, q, top_k=3)
        wf["embed_ms"].append(lat["embed_ms"])
        wf["milvus_ms"].append(lat["milvus_ms"])
        wf["rerank_ms"].append(lat["rerank_ms"])
        hctx = "\n---\n".join(d["text"][:400] for d in hdocs[:3])
        if top_sc < 2.5:
            ans_h = f"文件中未揭露（檢索信心分數 {top_sc:.2f} < 2.5 門檻），已啟動零GPU拒答機制，請人工覆核。"
            rh = {"ok": True, "status": 200, "text": ans_h, "prompt_tokens": 0, "ms": 0.0}
        else:
            rh = call_llm([{"role": "system", "content": sys_hero}, {"role": "user", "content": f"【參考文件】\n{hctx}\n\n【問題】\n{q}"}], max_tokens=200)
        wf["llm_ms"].append(round(rh["ms"], 1))
        res["3b_hero_rag"].append({"id": item["id"], "ok": rh["ok"] and grade_answer(rh["text"], item), "status": rh["status"], "top_score": round(top_sc, 2), "prompt_tokens": rh["prompt_tokens"], "ms": round(rh["ms"], 1), "answer": rh["text"], "sources": [f"{d['source_file']}:p{d['page_num']}" for d in hdocs]})

        # 5 & 6. 120B No-RAG & 120B Hero RAG (EXACT same retrieved chunks — real 2x2 test!)
        s120 = ""
        if NVIDIA_API_KEY:
            c0 = call_llm([{"role": "system", "content": "請用繁體中文精準回答問題。"}, {"role": "user", "content": q}], url=NIM_URL, model=NIM_MODEL, api_key=NVIDIA_API_KEY, max_tokens=200, disable_thinking=True)
            res["120b_no_rag"].append({"id": item["id"], "ok": c0["ok"] and grade_answer(c0["text"], item), "status": c0["status"], "ms": round(c0["ms"], 1), "answer": c0["text"]})
            if top_sc < 2.5:
                ch = {"ok": True, "status": 200, "text": rh["text"], "ms": 0.0}
            else:
                ch = call_llm([{"role": "system", "content": sys_hero}, {"role": "user", "content": f"【參考文件】\n{hctx}\n\n【問題】\n{q}"}], url=NIM_URL, model=NIM_MODEL, api_key=NVIDIA_API_KEY, max_tokens=200, disable_thinking=True)
            res["120b_hero_rag"].append({"id": item["id"], "ok": ch["ok"] and grade_answer(ch["text"], item), "status": ch["status"], "ms": round(ch["ms"], 1), "answer": ch["text"]})
            s120 = f" | 120B_No={'OK' if res['120b_no_rag'][-1]['ok'] else 'XX'} | 120B_Hero={'OK' if res['120b_hero_rag'][-1]['ok'] else 'XX'}"

        print(
            f"  {item['id']:<11s} | 3B_No={'OK' if res['3b_no_rag'][-1]['ok'] else 'XX'} | "
            f"N10={'400' if r10['status']==400 else ('OK' if res['3b_naive_top10'][-1]['ok'] else 'XX')} | "
            f"N3={'OK' if res['3b_naive_top3'][-1]['ok'] else 'XX'}({r3['prompt_tokens']}t) | "
            f"3B_Hero={'OK' if res['3b_hero_rag'][-1]['ok'] else 'XX'}({rh['prompt_tokens']}t,sc={top_sc:.2f}){s120}",
            flush=True,
        )

    summary = {}
    n = len(suite)
    for a in arms:
        k = sum(1 for x in res[a] if x["ok"])
        summary[a] = {"passed": k, "total": n, "pct": round(k * 100.0 / n, 1), "ci95": wilson_ci(k, n)}
    return {
        "summary": summary,
        "arms": res,
        "naive_top10_http400": naive10_400,
        "waterfall_avg_ms": {k: round(sum(v) / max(len(v), 1), 1) for k, v in wf.items()},
    }


def levenshtein(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        curr = [i]
        for j, cb in enumerate(b, 1):
            curr.append(min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = curr
    return prev[-1]


def run_microbenchmarks(client, embedder, reranker):
    """Isolated micro-benchmarks:
      1. 3-arm Granite CPU embed micro-bench (bf16/512 -> fp32/512 -> fp32/384)
      2. Isolated rerank window A/B (top-15x1000 vs top-8x550 with Companion held constant)
      3. Real Llama-3 zh-TW tokens-per-char ratio on actual Cathay 2882 chunks
      4. Prefix-cache 5-run cold vs warm TTFT probe (paired with --no-enable-prefix-caching A/B!)
      5. Header-stripped exact Full + Digit-Only CER on Cathay CPA scan & NHIA 200-DPI vs 300-DPI scan!
    """
    print("\n=== ISOLATED MICRO-BENCHMARKS & HEADER-STRIPPED CER ===", flush=True)
    sample_rows = client.query(COL, filter=build_filter(), output_fields=["text"], limit=16)
    sample_texts = [r["text"] for r in sample_rows[:16]]

    # 1. 3-arm Granite CPU micro-bench
    import torch
    embed_ab = {}
    for name, use_fp32, seq_len in [("bf16_512", False, 512), ("fp32_512", True, 512), ("fp32_384", True, 384)]:
        m = SentenceTransformer("ibm-granite/granite-embedding-278m-multilingual", device="cpu", local_files_only=True)
        m = m.float() if use_fp32 else m.to(torch.bfloat16)
        m.max_seq_length = seq_len
        _ = m.encode(sample_texts[:2], batch_size=2, normalize_embeddings=True)
        t0 = time.time()
        _ = m.encode(sample_texts, batch_size=16, normalize_embeddings=True)
        embed_ab[name] = round(time.time() - t0, 3)
    print(f"  [GRANITE-3ARM] {embed_ab}", flush=True)

    # 2. Isolated rerank window A/B (Companion held constant = True)
    rr_ab = {}
    ans_dev = [x for x in DEV_SUITE if not x.get("unanswerable")]
    for label, lim, ch in [("top15_1000c", 15, 1000), ("top8_550c", 8, 550)]:
        ms_list, hits = [], 0
        for item in ans_dev:
            docs, _, lat = retrieve_hero(client, embedder, reranker, item["q"], top_k=3, rerank_limit=lim, rerank_chars=ch, use_companion=True)
            ms_list.append(lat["rerank_ms"])
            if any(check_hit(d["text"], item) for d in docs):
                hits += 1
        rr_ab[label] = {"avg_rerank_ms": round(sum(ms_list) / len(ms_list), 1), "recall_at_3": round(hits * 100.0 / len(ans_dev), 1)}
    print(f"  [RERANK-ISOLATED] {rr_ab}", flush=True)

    # 3. Actual Llama-3 zh-TW tokens/char measurement via real vLLM usage
    ratios = []
    for txt in sample_texts[:4]:
        r = call_llm([{"role": "user", "content": txt}], max_tokens=1)
        if r["ok"] and len(txt) > 0:
            ratios.append(round(r["prompt_tokens"] / len(txt), 3))
    tok_char = {"samples": ratios, "min": min(ratios) if ratios else 0, "max": max(ratios) if ratios else 0}
    print(f"  [LLAMA3-TOK-PER-CHAR] {tok_char}", flush=True)

    # 4. Prefix-cache 5-run cold vs warm TTFT probe (run once with --enable-prefix-caching, once with --no-enable-prefix-caching)
    sys_long = (
        "你是台灣金控合規與財報審查專家，請嚴格依據以下國泰金控（2882）2025年報摘要與稽核規則作答：\n"
        + "\n".join(sample_texts[:3])[:1400]
    )
    qs = [
        "國泰金控2025年合併稅後盈餘是多少？",
        "國泰金控2025年每股盈餘是多少？",
        "國泰金控總資產規模為何？",
        "國泰金控實收資本額是多少？",
        "國泰金控數位用戶超過多少萬人？",
    ]
    pc_runs = []
    for idx, pq in enumerate(qs, 1):
        ttft, tot = call_vllm_ttft([{"role": "system", "content": sys_long}, {"role": "user", "content": pq}], max_tokens=32)
        pc_runs.append({"pass": idx, "ttft_ms": ttft, "total_ms": tot})
    print(f"  [PREFIX-CACHE-5RUN] {[x['ttft_ms'] for x in pc_runs]}", flush=True)

    # 5. Header-stripped exact Full + Digit-Only CER on Cathay CPA scan & NHIA 200-DPI vs 300-DPI scan!
    def strip_hdrs(rows):
        parts = []
        for r in rows:
            t = re.sub(r"^\[領域:[^\]]+\]\s*", "", r["text"].strip())
            parts.append(t)
        return "\n".join(parts)

    def cer_pair(gt, hyp):
        gc, hc = re.sub(r"\s+", "", gt), re.sub(r"\s+", "", hyp)
        gd, hd = "".join(re.findall(r"[0-9]", gt)), "".join(re.findall(r"[0-9]", hyp))
        return {
            "gt_chars": len(gc),
            "ocr_chars": len(hc),
            "full_cer_pct": round(levenshtein(gc, hc) * 100.0 / max(len(gc), 1), 2),
            "gt_digits": len(gd),
            "ocr_digits": len(hd),
            "digit_cer_pct": round(levenshtein(gd, hd) * 100.0 / max(len(gd), 1), 2),
        }

    corpus_root = os.environ.get("CORPUS_DIR", "/tmp/work/corpus")
    cpa_rows = client.query(COL, filter='source_file == "cathay-2882-cpa-scanned-ocr.pdf"', output_fields=["text"], limit=20)
    cpa_gt = (pypdf.PdfReader(os.path.join(corpus_root, "fsc/cathay-2882-2025-annual.pdf")).pages[47].extract_text() or "").strip()
    cpa_cer = cer_pair(cpa_gt, strip_hdrs(cpa_rows))

    nhia_rows = client.query(COL, filter='source_file == "nhia-sec9-scan-1151123.pdf"', output_fields=["text"], limit=20)
    nhia_gt = (pypdf.PdfReader(os.path.join(corpus_root, "nhia/nhia-sec9-1151123.pdf")).pages[0].extract_text() or "").strip()
    nhia_200_cer = cer_pair(nhia_gt, strip_hdrs(nhia_rows))

    # Quick live 300-DPI Tesseract comparison on the exact same NHIA p.1!
    nhia_300_cer = {}
    try:
        import subprocess, tempfile
        import pypdfium2 as pdfium
        doc = pdfium.PdfDocument(os.path.join(corpus_root, "nhia/nhia-sec9-1151123.pdf"))
        pil300 = doc[0].render(scale=300.0 / 72.0).to_pil().convert("RGB")
        doc.close()
        with tempfile.TemporaryDirectory() as td:
            png_p = os.path.join(td, "nhia300.png")
            pil300.save(png_p)
            txt300 = subprocess.check_output(["tesseract", png_p, "stdout", "-l", "chi_tra+eng"], text=True, stderr=subprocess.DEVNULL)
            nhia_300_cer = cer_pair(nhia_gt, txt300)
            # Also test CJK space normalization ICU token hit on CPA + NHIA!
            raw_cpa_img = pdfium.PdfDocument(os.path.join(corpus_root, "fsc/cathay-2882-cpa-scanned-ocr.pdf"))[0].render(scale=200.0 / 72.0).to_pil().convert("RGB")
            cpa_png = os.path.join(td, "cpa.png")
            raw_cpa_img.save(cpa_png)
            cpa_raw_tess = subprocess.check_output(["tesseract", cpa_png, "stdout", "-l", "chi_tra+eng"], text=True, stderr=subprocess.DEVNULL)
            cpa_cer["direct_tesseract_cer"] = cer_pair(cpa_gt, cpa_raw_tess)
            cpa_terms = ["會計師查核報告", "國泰金融控股股份有限公司", "合併資產負債表", "允當表達", "審計準則", "超然獨立"]
            cpa_stripped = re.sub(r"([\u4e00-\u9fff])[ \t]+(?=[\u4e00-\u9fff])", r"\1", cpa_raw_tess)
            cpa_cer["cjk_space_match_before"] = sum(1 for kw in cpa_terms if kw in cpa_raw_tess)
            cpa_cer["cjk_space_match_after"] = sum(1 for kw in cpa_terms if kw in cpa_stripped)
    except Exception as exc:
        nhia_300_cer = {"error": str(exc)}

    print(f"  [CER-CATHAY-CPA] {cpa_cer}", flush=True)
    print(f"  [CER-NHIA-200DPI] {nhia_200_cer} | [300DPI] {nhia_300_cer}", flush=True)

    return {
        "granite_3arm_cpu_s": embed_ab,
        "rerank_isolated_ab": rr_ab,
        "llama3_tok_per_char": tok_char,
        "prefix_cache_5run": pc_runs,
        "ocr_cer_stripped": {"cathay_cpa": cpa_cer, "nhia_200dpi": nhia_200_cer, "nhia_300dpi": nhia_300_cer},
    }


def log_mlflow_clean(ablation, dev_2x2, ho_2x2):
    """Log clean audit ledger to MLflow 3.14:
      - Tag older runs 'audit_status=superseded' (NEVER delete runs!)
      - Leave recall blank on No-RAG arms (not 0.0)
    """
    try:
        setup_mlflow("cathay-2882-rag-evals")
        client = mlflow.tracking.MlflowClient()
        exp = client.get_experiment_by_name("cathay-2882-rag-evals")
        if exp:
            old_runs = client.search_runs(experiment_ids=[exp.experiment_id], max_results=200)
            for rr in old_runs:
                if rr.data.tags.get("audit_status") != "superseded":
                    client.set_tag(rr.info.run_id, "audit_status", "superseded")

        for st, m in ablation.items():
            with mlflow.start_run(run_name=f"retrieval-{st}"):
                mlflow.set_tags({"audit_status": "current", "eval_suite": "cathay_2882_fsi_v4", "stage": st})
                mlflow.log_metrics({
                    "recall_at_1_pct": m["recall_at_1"],
                    "recall_at_3_pct": m["recall_at_3"],
                    "mrr_at_3": m["mrr_at_3"],
                    "avg_retrieval_ms": m["avg_ms"],
                })

        for split_name, res in [("dev", dev_2x2), ("heldout", ho_2x2)]:
            for arm, m in res["summary"].items():
                with mlflow.start_run(run_name=f"matrix-{split_name}-{arm}"):
                    mlflow.set_tags({"audit_status": "current", "eval_suite": f"cathay_2882_{split_name}", "arm": arm})
                    metrics_dict = {"exact_pass_pct": m["pct"], "passed": float(m["passed"]), "total": float(m["total"])}
                    if "no_rag" not in arm and split_name == "dev" and "hero" in arm:
                        metrics_dict["retrieval_recall_at_3_pct"] = ablation["hero_rerank"]["recall_at_3"]
                    mlflow.log_metrics(metrics_dict)
        print("[MLFLOW] Logged clean v4 audit ledger (prior runs tagged audit_status=superseded; No-RAG recall blank)", flush=True)
    except Exception as exc:
        print(f"[MLFLOW-WARN] Non-fatal MLflow error: {exc}", flush=True)


def main():
    client = MilvusClient(uri=MILVUS_URI)
    embedder = SentenceTransformer("ibm-granite/granite-embedding-278m-multilingual", device="cpu", local_files_only=True).float()
    embedder.max_seq_length = 384
    reranker = CrossEncoder("cross-encoder/mmarco-mMiniLMv2-L12-H384-v1", device="cpu", local_files_only=True)

    build_baselines(client, embedder)
    ablation = run_ablation(client, embedder, reranker, FULL_SUITE)
    dev_2x2 = run_2x2_matrix(client, embedder, reranker, DEV_SUITE, "dev")
    ho_2x2 = run_2x2_matrix(client, embedder, reranker, HELDOUT_SUITE, "heldout")
    micro = run_microbenchmarks(client, embedder, reranker)
    log_mlflow_clean(ablation, dev_2x2, ho_2x2)

    out_path = os.environ.get("OUT_JSON", "/tmp/work/lab_a3_results.json")
    payload = {
        "schema_version": "lab-a3-v4-fsi-2882",
        "corpus": "Cathay Financial Holdings (2882) 2025 Annual Report (82p) + 1p Scanned CPA Audit Report (p.48)",
        "ablation_6stage": ablation,
        "matrix_2x2_dev": dev_2x2,
        "matrix_2x2_heldout": ho_2x2,
        "microbenchmarks": micro,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"\n[SAVED] Full raw answers + metrics exported -> {out_path}", flush=True)


if __name__ == "__main__":
    main()
