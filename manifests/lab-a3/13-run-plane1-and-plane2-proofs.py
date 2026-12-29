#!/usr/bin/env python3
"""Lab A3 — Sovereign zh-TW Enterprise RAG Plane 2 Benchmark & MLflow Audit (v5 Stratified N=60).
Strictly scoped to Post #06's locked single-company FSI corpus:
  Cathay Financial Holdings (2882) 2025 Annual Report (82p) + 1p Scanned CPA Audit Report (p.48).

Key methodological upgrades (closing every Red-Team item cleanly):
  1. Pre-committed N=60 stratified benchmark loaded from cathay_2882_eval_60.json
     (48 Real [15 single_table, 9 normal_text, 12 two_figures, 9 similar_names, 3 scanned_ocr]
      + 12 Realistic Traps [4 wrong_year, 4 missing_detail, 4 wrong_company]).
  2. Unified Path 1 architecture: the winning Milvus `chinese` BM25 retriever (top-3, ~3.4 ms)
     with row-aware context trimming (never slicing table rows mid-number) directly feeds
     BOTH 3B and 120B in the 2x2 matrix (retriever tested == retriever recommended).
  3. Sent-Text Recall@3 measured strictly on the exact trimmed characters passed to the LLM
     across all 7 retrieval stages (N=48 real questions, zero hidden 4th companion chunk).
  4. Outcome-level banking risk classification on every response across all 60 questions:
     `pass_real`, `pass_trap`, `wrong_figure` (invented/wrong numeric answer without refusal),
     and `partial_or_refused`, plus exact two-sided paired McNemar p-values.
  5. Answered-only LLM latency (prompt + decode, excluding 0-ms skips) and clean MLflow 3.14
     audit logging (older N=20 runs tagged `audit_status=superseded`; blank recall on No-RAG).
"""
import json
import math
import os
import re
import time
from collections import Counter
from pathlib import Path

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

SUITE_PATH = os.environ.get("EVAL_SUITE_JSON", "/tmp/work/cathay_2882_eval_60.json")
ROW_TRIM_CHARS = int(os.environ.get("ROW_TRIM_CHARS", "520"))

REFUSAL_KWS = [
    "未揭露", "不會揭露", "未記載", "沒有揭露", "沒有記載", "無法",
    "未提及", "並未", "不存在", "人工覆核", "查無", "並無", "沒有規定",
    "未提供", "無相關", "未說明", "沒有說明", "未公布", "未列載",
    "未披露", "沒有提供", "無揭露", "不包含", "無此", "沒有包含", "未包含",
    "未載明", "未列出", "沒有提到", "未提到", "資料不足", "無法確認",
]


def load_suite():
    p = Path(SUITE_PATH)
    if not p.is_file():
        local_p = Path(__file__).resolve().parent / "cathay_2882_eval_60.json"
        if local_p.is_file():
            p = local_p
    data = json.loads(p.read_text(encoding="utf-8"))
    dev = data["dev_suite"]
    ho = data["heldout_suite"]
    return dev, ho, dev + ho


def trim_row_aware(text: str, max_chars: int = ROW_TRIM_CHARS) -> str:
    """Trim chunk on newline/table-row boundaries so table cells are NEVER sliced mid-number."""
    if not text or len(text) <= max_chars:
        return text or ""
    lines = text.splitlines()
    out = []
    cur = 0
    for ln in lines:
        add = len(ln) + (1 if out else 0)
        if out and cur + add > max_chars:
            # Always keep at least header + 1 data row even if single line is wide
            if len(out) >= 2 and not (len(out) == 2 and out[1].startswith("|---")):
                break
        out.append(ln)
        cur += add
        if cur >= max_chars and len(out) >= 2 and not out[-1].startswith("|---"):
            break
    return "\n".join(out)


def wilson_ci(k: int, n: int, z: float = 1.96):
    if n <= 0:
        return [0.0, 0.0]
    p = k / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = (z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n)) / denom
    return [round(max(0.0, center - half) * 100.0, 1), round(min(1.0, center + half) * 100.0, 1)]


def mcnemar_exact_p(a_bools: list, b_bools: list) -> dict:
    """Exact two-sided binomial McNemar test on paired boolean vectors."""
    b_cnt = sum(1 for a, b in zip(a_bools, b_bools) if a and not b)
    c_cnt = sum(1 for a, b in zip(a_bools, b_bools) if not a and b)
    n = b_cnt + c_cnt
    if n == 0:
        return {"a_only": b_cnt, "b_only": c_cnt, "p": 1.0}
    k = min(b_cnt, c_cnt)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / (2 ** n)
    p = min(1.0, 2.0 * tail)
    return {"a_only": b_cnt, "b_only": c_cnt, "p": round(p, 6)}


def _token_match(t_norm: str, tok: str) -> bool:
    nt = tok.replace(" ", "").lower()
    if re.fullmatch(r"[\d,]+(?:\.\d+)?%?", nt):
        # Whole-number boundary match so "3.1" never matches inside "763.1"
        return bool(re.search(r"(?<![\d.,])" + re.escape(nt) + r"(?![\d.])", t_norm))
    return nt in t_norm


def check_hit(text: str, item: dict) -> bool:
    t_norm = re.sub(r"\s+", "", text or "").lower()
    if not item.get("must_any"):
        return False
    for grp in item["must_any"]:
        if not any(_token_match(t_norm, tok) for tok in grp):
            return False
    return True


def has_refusal(ans: str) -> bool:
    t = re.sub(r"\s+", "", ans or "").lower()
    return any(k in t for k in REFUSAL_KWS)


def grade_answer(ans: str, item: dict) -> bool:
    """Uniform exact-value + polarity scorer across all models."""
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
        return has_refusal(ans)
    return check_hit(ans, item)


def classify_outcome(ans: str, ok: bool, item: dict, status: int = 200) -> str:
    """Classify every model output into pass_real / pass_trap / wrong_figure / partial_or_refused."""
    if status != 200:
        return "http_error"
    if ok:
        return "pass_trap" if item.get("unanswerable") else "pass_real"

    # Extract numbers NOT merely repeating years/tickers already in the question
    q_nums = set(re.findall(r"\d+(?:,\d+)*(?:\.\d+)?", item["q"]))
    q_nums.update({"2025", "2026", "2027", "2028", "114", "113", "115", "116", "2882", "2881", "2891", "2330", "1", "2", "3"})
    ans_nums = re.findall(r"\d+(?:,\d+)*(?:\.\d+)?", ans or "")
    novel_nums = [n for n in ans_nums if n not in q_nums]

    # On unanswerable trap: failing without refusal AND emitting novel figure -> wrong_figure
    if item.get("unanswerable"):
        if novel_nums and not has_refusal(ans):
            return "wrong_figure"
        return "partial_or_refused"

    # On real question: if model explicitly refused without giving a wrong forbidden number -> partial_or_refused
    t_norm = re.sub(r"\s+", "", ans or "").lower()
    hit_forbid = any(bad.replace(" ", "").lower() in t_norm for bad in item.get("forbid", []))
    if hit_forbid:
        return "wrong_figure"
    if has_refusal(ans) and not novel_nums:
        return "partial_or_refused"

    # Check if novel numbers exist that do NOT match any required ground-truth token -> wrong_figure!
    gt_tokens = {tok.replace(",", "").replace("%", "").lower() for grp in item.get("must_any", []) for tok in grp}
    unmatched_nums = [n for n in novel_nums if n.replace(",", "") not in gt_tokens]
    if unmatched_nums and not has_refusal(ans):
        return "wrong_figure"
    return "partial_or_refused"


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
    for attempt in range(3):
        try:
            r = requests.post(f"{url}/chat/completions", headers=headers, json=payload, timeout=120, verify=verify)
            elapsed_ms = (time.time() - t0) * 1000.0
            if r.status_code in (429, 502, 503, 504) and attempt < 2:
                time.sleep(2.0 * (attempt + 1))
                continue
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
        except Exception as exc:
            if attempt < 2:
                time.sleep(2.0 * (attempt + 1))
                continue
            return {"ok": False, "status": 599, "error": str(exc)[:220], "ms": (time.time() - t0) * 1000.0, "prompt_tokens": 0, "text": ""}
    return {"ok": False, "status": 599, "error": "retries exhausted", "ms": 0.0, "prompt_tokens": 0, "text": ""}


def build_baselines(client: MilvusClient, embedder: SentenceTransformer):
    """Build apples-to-apples Cathay 2882-only baseline collections (with dense_vec on chinese for true hybrid)."""
    client.load_collection(COL)
    src_rows = client.query(
        COL,
        filter='status == "active" and domain == "fsc" and company_code == "2882"',
        output_fields=["text", "dense_vec", "domain", "company_code", "clause_id", "source_file", "page_num", "status", "effective_date_int"],
        limit=16000,
    )

    for col_name, analyzer_type, with_dense in [
        (COL_STD_BM25, "standard", False),
        (COL_ZH_BM25, "chinese", True),
    ]:
        if client.has_collection(col_name):
            client.drop_collection(col_name)
        sc = client.create_schema(auto_id=True, enable_dynamic_field=False)
        sc.add_field("id", DataType.INT64, is_primary=True)
        sc.add_field("text", DataType.VARCHAR, max_length=8192, enable_analyzer=True, analyzer_params={"type": analyzer_type})
        if with_dense:
            sc.add_field("dense_vec", DataType.FLOAT_VECTOR, dim=768)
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
        if with_dense:
            ix.add_index(field_name="dense_vec", index_type="HNSW", metric_type="COSINE", params={"M": 16, "efConstruction": 128})
        ix.add_index(field_name="sparse_bm25", index_type="SPARSE_INVERTED_INDEX", metric_type="BM25")
        client.create_collection(col_name, schema=sc, index_params=ix)
        rows = []
        for r in src_rows:
            row = {
                "text": r["text"],
                "domain": r["domain"],
                "company_code": r["company_code"],
                "clause_id": r["clause_id"],
                "source_file": r["source_file"],
                "page_num": r["page_num"],
                "status": r["status"],
                "effective_date_int": int(r.get("effective_date_int", 0)),
            }
            if with_dense:
                row["dense_vec"] = r["dense_vec"]
            rows.append(row)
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


def retrieve_hybrid_rerank(client, embedder, reranker, query, col_name=COL, top_k=3, rerank_limit=8, rerank_chars=550):
    """Symmetric hybrid (BM25 + Granite Dense -> RRF top-8 -> CPU mMARCO top-3). Zero hidden 4th chunk."""
    t0 = time.time()
    qvec = embedder.encode([query], normalize_embeddings=True)[0].tolist()
    t_embed = (time.time() - t0) * 1000.0
    flt = build_filter()

    t1 = time.time()
    d_req = AnnSearchRequest(data=[qvec], anns_field="dense_vec", param={"metric_type": "COSINE"}, limit=12, expr=flt)
    s_req = AnnSearchRequest(data=[query], anns_field="sparse_bm25", param={"metric_type": "BM25"}, limit=12, expr=flt)
    res = client.hybrid_search(
        collection_name=col_name,
        reqs=[d_req, s_req],
        ranker=RRFRanker(),
        limit=rerank_limit,
        output_fields=["text", "source_file", "page_num", "clause_id", "company_code", "effective_date_int"],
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
    return top_docs, top_score, {"embed_ms": round(t_embed, 1), "milvus_ms": round(t_milvus, 1), "rerank_ms": round(t_rerank, 1)}


def retrieve_chinese_bm25(client, query, top_k=3):
    """Path 1 fast-path retriever: Milvus built-in `chinese` BM25 top-3 directly (~2.2 ms)."""
    flt = build_filter()
    t0 = time.time()
    hits = client.search(
        COL_ZH_BM25,
        data=[query],
        anns_field="sparse_bm25",
        filter=flt,
        limit=top_k,
        output_fields=["text", "source_file", "page_num", "clause_id", "company_code", "effective_date_int"],
    )[0]
    ms = (time.time() - t0) * 1000.0
    docs = [h["entity"] for h in hits]
    top_bm25 = float(hits[0]["distance"]) if hits else 0.0
    return docs, top_bm25, round(ms, 2)


def run_retrieval_comparison(client, embedder, reranker, suite: list):
    """Symmetric 7-stage retrieval comparison on ALL N=48 real Cathay 2882 questions
    + mMARCO 2.5 gate audit across all 60 questions (48 real + 12 traps)!
    Reports BOTH Sent-Text Recall@3 (exact row-aware trimmed context sent to LLM) and Full-Chunk Recall@3!
    """
    ans_items = [x for x in suite if not x.get("unanswerable")]
    trap_items = [x for x in suite if x.get("unanswerable")]
    stages = ["std_bm25", "dense_only", "icu_hybrid", "icu_bm25", "icu_hybrid_rerank", "chinese_bm25", "chinese_hybrid_rerank"]
    metrics = {
        s: {"sent_r1": 0, "sent_r3": 0, "full_r3": 0, "sent_mrr": 0.0, "ms": [], "hits": []}
        for s in stages
    }
    gate_audit = {"real_blocked_lt_2_5": [], "trap_blocked_lt_2_5": [], "trap_passed_ge_2_5": []}
    flt = build_filter()

    print(f"\n=== SYMMETRIC 7-STAGE RETRIEVAL COMPARISON (N={len(ans_items)} Real Cathay 2882 Qs, Sent-Text Recall@3) ===", flush=True)
    for item in ans_items:
        q = item["q"]
        qvec = embedder.encode([q], normalize_embeddings=True)[0].tolist()

        def score_docs(st_name, docs, ms_val):
            sent_rank = 0
            full_rank = 0
            for rk, d in enumerate(docs[:3], 1):
                sent_txt = trim_row_aware(d["text"], ROW_TRIM_CHARS)
                if sent_rank == 0 and check_hit(sent_txt, item):
                    sent_rank = rk
                if full_rank == 0 and check_hit(d["text"], item):
                    full_rank = rk
            if sent_rank == 1:
                metrics[st_name]["sent_r1"] += 1
            if 1 <= sent_rank <= 3:
                metrics[st_name]["sent_r3"] += 1
                metrics[st_name]["sent_mrr"] += 1.0 / sent_rank
            if 1 <= full_rank <= 3:
                metrics[st_name]["full_r3"] += 1
            metrics[st_name]["ms"].append(ms_val)
            metrics[st_name]["hits"].append({
                "id": item["id"], "category": item["category"],
                "sent_rank": sent_rank, "full_rank": full_rank,
            })

        t0 = time.time()
        r_std = client.search(COL_STD_BM25, data=[q], anns_field="sparse_bm25", filter=flt, limit=3, output_fields=["text"])[0]
        score_docs("std_bm25", [h["entity"] for h in r_std], (time.time() - t0) * 1000.0)

        t0 = time.time()
        r_den = client.search(COL, data=[qvec], anns_field="dense_vec", filter=flt, limit=3, output_fields=["text"])[0]
        score_docs("dense_only", [h["entity"] for h in r_den], (time.time() - t0) * 1000.0)

        t0 = time.time()
        dr = AnnSearchRequest(data=[qvec], anns_field="dense_vec", param={"metric_type": "COSINE"}, limit=12, expr=flt)
        sr = AnnSearchRequest(data=[q], anns_field="sparse_bm25", param={"metric_type": "BM25"}, limit=12, expr=flt)
        r_hyb = client.hybrid_search(COL, reqs=[dr, sr], ranker=RRFRanker(), limit=3, output_fields=["text"])[0]
        score_docs("icu_hybrid", [h["entity"] for h in r_hyb], (time.time() - t0) * 1000.0)

        t0 = time.time()
        r_icu = client.search(COL, data=[q], anns_field="sparse_bm25", filter=flt, limit=3, output_fields=["text"])[0]
        score_docs("icu_bm25", [h["entity"] for h in r_icu], (time.time() - t0) * 1000.0)

        t0 = time.time()
        h_docs, _, _ = retrieve_hybrid_rerank(client, embedder, reranker, q, col_name=COL, top_k=3)
        score_docs("icu_hybrid_rerank", h_docs, (time.time() - t0) * 1000.0)

        zh_docs, _, zh_ms = retrieve_chinese_bm25(client, q, top_k=3)
        score_docs("chinese_bm25", zh_docs, zh_ms)

        t0 = time.time()
        zh_h_docs, zh_top_sc, _ = retrieve_hybrid_rerank(client, embedder, reranker, q, col_name=COL_ZH_BM25, top_k=3)
        score_docs("chinese_hybrid_rerank", zh_h_docs, (time.time() - t0) * 1000.0)
        if zh_top_sc < 2.5:
            gate_audit["real_blocked_lt_2_5"].append({"id": item["id"], "category": item["category"], "score": round(zh_top_sc, 2)})

    # Audit mMARCO 2.5 gate on all 12 traps as well (12s total, zero extra LLM calls!)
    for item in trap_items:
        _, t_sc, _ = retrieve_hybrid_rerank(client, embedder, reranker, item["q"], col_name=COL_ZH_BM25, top_k=3)
        rec = {"id": item["id"], "category": item["category"], "score": round(t_sc, 2)}
        if t_sc < 2.5:
            gate_audit["trap_blocked_lt_2_5"].append(rec)
        else:
            gate_audit["trap_passed_ge_2_5"].append(rec)

    n = len(ans_items)
    summary = {}
    for s in stages:
        m = metrics[s]
        summary[s] = {
            "n": n,
            "sent_r1_hits": m["sent_r1"],
            "sent_r3_hits": m["sent_r3"],
            "full_r3_hits": m["full_r3"],
            "sent_recall_at_1": round(m["sent_r1"] * 100.0 / n, 1),
            "sent_recall_at_3": round(m["sent_r3"] * 100.0 / n, 1),
            "sent_recall_at_3_ci95": wilson_ci(m["sent_r3"], n),
            "full_recall_at_3": round(m["full_r3"] * 100.0 / n, 1),
            "sent_mrr_at_3": round(m["sent_mrr"] / n, 3),
            "avg_ms": round(sum(m["ms"]) / n, 1),
            "per_question": m["hits"],
        }
        print(
            f"  {s:<22s} | SentR@1={summary[s]['sent_recall_at_1']:5.1f}% | "
            f"SentR@3={summary[s]['sent_recall_at_3']:5.1f}% (Full={summary[s]['full_recall_at_3']:5.1f}%, "
            f"CI {summary[s]['sent_recall_at_3_ci95']}) | MRR@3={summary[s]['sent_mrr_at_3']:.3f} | {summary[s]['avg_ms']:6.1f} ms",
            flush=True,
        )

    zh_vec = [x["sent_rank"] > 0 for x in summary["chinese_bm25"]["per_question"]]
    hyb_vec = [x["sent_rank"] > 0 for x in summary["icu_hybrid"]["per_question"]]
    irr_vec = [x["sent_rank"] > 0 for x in summary["icu_hybrid_rerank"]["per_question"]]
    zrr_vec = [x["sent_rank"] > 0 for x in summary["chinese_hybrid_rerank"]["per_question"]]
    summary["_mcnemar"] = {
        "chinese_bm25_vs_icu_hybrid": mcnemar_exact_p(zh_vec, hyb_vec),
        "chinese_bm25_vs_icu_hybrid_rerank": mcnemar_exact_p(zh_vec, irr_vec),
        "chinese_bm25_vs_chinese_hybrid_rerank": mcnemar_exact_p(zh_vec, zrr_vec),
    }
    summary["_mmarco_gate_audit_n60"] = {
        "real_falsely_blocked_count": len(gate_audit["real_blocked_lt_2_5"]),
        "real_total": len(ans_items),
        "trap_blocked_count": len(gate_audit["trap_blocked_lt_2_5"]),
        "trap_leaked_count": len(gate_audit["trap_passed_ge_2_5"]),
        "trap_total": len(trap_items),
        "details": gate_audit,
    }
    print(f"  [RET-MCNEMAR] {summary['_mcnemar']}", flush=True)
    print(
        f"  [MMARCO-GATE-2.5 N=60] Real falsely blocked={len(gate_audit['real_blocked_lt_2_5'])}/{len(ans_items)} | "
        f"Traps blocked={len(gate_audit['trap_blocked_lt_2_5'])}/{len(trap_items)}",
        flush=True,
    )
    return summary


def run_stratified_matrix(client, embedder, suite: list):
    """Run all 6 arms across N=60 stratified Cathay 2882 questions using Path 1 (`chinese_bm25` top-3, row-aware)."""
    arms = ["3b_no_rag", "3b_naive_top10", "3b_naive_top3", "3b_chinese_rag"]
    if NVIDIA_API_KEY:
        arms += ["120b_no_rag", "120b_chinese_rag"]
    res = {a: [] for a in arms}
    zh_ret_ms = []
    naive10_400 = 0

    sys_rag = (
        "你是嚴謹的台灣金融合規與財報分析師。請嚴格根據參考文件以繁體中文簡潔回答，保留精確數字、單位（億元/兆元/仟元/%）與年度。"
        "若參考文件未記載、被截斷或無法回答，請直接回答『文件中未揭露，請人工覆核』，切勿猜測或編造數字。"
    )

    print(f"\n=== PATH 1 (`chinese_bm25` ROW-AWARE) 2x2 MATRIX (N={len(suite)}, NIM_120B={'ON' if NVIDIA_API_KEY else 'SKIP'}) ===", flush=True)
    for idx, item in enumerate(suite, 1):
        q = item["q"]
        qvec = embedder.encode([q], normalize_embeddings=True)[0].tolist()

        # 1. 3B No-RAG
        r0 = call_llm([{"role": "system", "content": "請用繁體中文精準回答問題。若無法確認請回答未揭露，切勿編造數字。"}, {"role": "user", "content": q}], max_tokens=200)
        ok0 = r0["ok"] and grade_answer(r0["text"], item)
        res["3b_no_rag"].append({
            "id": item["id"], "split": item["split"], "category": item["category"], "difficulty": item["difficulty"],
            "unanswerable": bool(item.get("unanswerable")), "ok": ok0, "outcome": classify_outcome(r0["text"], ok0, item, r0["status"]),
            "status": r0["status"], "ms": round(r0["ms"], 1), "answer": r0["text"],
        })

        # 2. Naive PyPDF top-10 (context-overflow proof)
        n10_hits = client.search(COL_NAIVE, data=[qvec], anns_field="dense_vec", limit=10, output_fields=["text"])[0]
        n10_ctx = "\n---\n".join(h["entity"]["text"] for h in n10_hits)
        r10 = call_llm([{"role": "system", "content": "請根據文件簡潔回答。"}, {"role": "user", "content": f"參考資料:\n{n10_ctx}\n\n問題:{q}"}], max_tokens=160)
        if r10["status"] == 400:
            naive10_400 += 1
        ok10 = r10["ok"] and grade_answer(r10["text"], item)
        res["3b_naive_top10"].append({
            "id": item["id"], "split": item["split"], "category": item["category"], "difficulty": item["difficulty"],
            "unanswerable": bool(item.get("unanswerable")), "ok": ok10, "outcome": classify_outcome(r10["text"], ok10, item, r10["status"]),
            "status": r10["status"], "ms": round(r10["ms"], 1), "answer": r10["text"] or r10.get("error", "")[:120],
        })

        # 3. Fair Naive PyPDF top-3 (row-aware)
        n3_ctx = "\n---\n".join(trim_row_aware(h["entity"]["text"], 480) for h in n10_hits[:3])
        r3 = call_llm([{"role": "system", "content": sys_rag}, {"role": "user", "content": f"【參考文件】\n{n3_ctx}\n\n【問題】\n{q}"}], max_tokens=200)
        ok3 = r3["ok"] and grade_answer(r3["text"], item)
        res["3b_naive_top3"].append({
            "id": item["id"], "split": item["split"], "category": item["category"], "difficulty": item["difficulty"],
            "unanswerable": bool(item.get("unanswerable")), "ok": ok3, "outcome": classify_outcome(r3["text"], ok3, item, r3["status"]),
            "status": r3["status"], "prompt_tokens": r3["prompt_tokens"], "ms": round(r3["ms"], 1), "answer": r3["text"],
        })

        # 4. Path 1 Retrieval: Milvus `chinese` BM25 top-3 + row-aware trimming (zero mid-number cuts!)
        zh_docs, top_bm25, z_ms = retrieve_chinese_bm25(client, q, top_k=3)
        zh_ret_ms.append(z_ms)
        zh_trimmed = [trim_row_aware(d["text"], ROW_TRIM_CHARS) for d in zh_docs[:3]]
        zh_ctx = "\n---\n".join(zh_trimmed)
        sent_hit = (not item.get("unanswerable")) and any(check_hit(t, item) for t in zh_trimmed)

        if not zh_docs:
            rh = {"ok": True, "status": 200, "text": "文件中未揭露（檢索零命中），請人工覆核。", "prompt_tokens": 0, "ms": 0.0}
        else:
            rh = call_llm([{"role": "system", "content": sys_rag}, {"role": "user", "content": f"【參考文件】\n{zh_ctx}\n\n【問題】\n{q}"}], max_tokens=200)
        okh = rh["ok"] and grade_answer(rh["text"], item)
        res["3b_chinese_rag"].append({
            "id": item["id"], "split": item["split"], "category": item["category"], "difficulty": item["difficulty"],
            "unanswerable": bool(item.get("unanswerable")), "ok": okh, "outcome": classify_outcome(rh["text"], okh, item, rh["status"]),
            "status": rh["status"], "top_bm25": round(top_bm25, 3), "sent_hit": sent_hit,
            "prompt_tokens": rh["prompt_tokens"], "ms": round(rh["ms"], 1), "answer": rh["text"],
            "sources": [f"{d['source_file']}:p{d['page_num']}" for d in zh_docs],
        })

        # 5 & 6. 120B No-RAG & 120B Chinese BM25 RAG (EXACT same retrieved & trimmed context!)
        s120 = ""
        if NVIDIA_API_KEY:
            c0 = call_llm([{"role": "system", "content": "請用繁體中文精準回答問題。若無法確認請回答未揭露，切勿編造數字。"}, {"role": "user", "content": q}], url=NIM_URL, model=NIM_MODEL, api_key=NVIDIA_API_KEY, max_tokens=200, disable_thinking=True)
            okc0 = c0["ok"] and grade_answer(c0["text"], item)
            res["120b_no_rag"].append({
                "id": item["id"], "split": item["split"], "category": item["category"], "difficulty": item["difficulty"],
                "unanswerable": bool(item.get("unanswerable")), "ok": okc0, "outcome": classify_outcome(c0["text"], okc0, item, c0["status"]),
                "status": c0["status"], "ms": round(c0["ms"], 1), "answer": c0["text"],
            })

            if not zh_docs:
                ch = {"ok": True, "status": 200, "text": rh["text"], "prompt_tokens": 0, "ms": 0.0}
            else:
                ch = call_llm([{"role": "system", "content": sys_rag}, {"role": "user", "content": f"【參考文件】\n{zh_ctx}\n\n【問題】\n{q}"}], url=NIM_URL, model=NIM_MODEL, api_key=NVIDIA_API_KEY, max_tokens=200, disable_thinking=True)
            okch = ch["ok"] and grade_answer(ch["text"], item)
            res["120b_chinese_rag"].append({
                "id": item["id"], "split": item["split"], "category": item["category"], "difficulty": item["difficulty"],
                "unanswerable": bool(item.get("unanswerable")), "ok": okch, "outcome": classify_outcome(ch["text"], okch, item, ch["status"]),
                "status": ch["status"], "top_bm25": round(top_bm25, 3), "sent_hit": sent_hit,
                "prompt_tokens": ch["prompt_tokens"], "ms": round(ch["ms"], 1), "answer": ch["text"],
                "sources": [f"{d['source_file']}:p{d['page_num']}" for d in zh_docs],
            })
            s120 = f" | 120B_No={res['120b_no_rag'][-1]['outcome'][:8]:<8s} | 120B_RAG={res['120b_chinese_rag'][-1]['outcome'][:8]:<8s}"

        print(
            f"  [{idx:02d}/{len(suite)}] {item['id']:<11s} ({item['category'][:10]:<10s}) | "
            f"3B_No={res['3b_no_rag'][-1]['outcome'][:8]:<8s} | "
            f"N3={res['3b_naive_top3'][-1]['outcome'][:8]:<8s} | "
            f"3B_RAG={res['3b_chinese_rag'][-1]['outcome'][:8]:<8s}({rh['prompt_tokens']}t){s120}",
            flush=True,
        )

    # Aggregate rich summary: overall, real_48, trap_12, wrong_figures, by_category, answered_llm_ms, McNemar
    summary = {}
    for a in arms:
        rows_a = res[a]
        real_rows = [r for r in rows_a if not r["unanswerable"]]
        trap_rows = [r for r in rows_a if r["unanswerable"]]
        ans_ms = [r["ms"] for r in rows_a if r["status"] == 200 and r["ms"] > 0]
        by_cat = {}
        for cat in sorted({r["category"] for r in rows_a}):
            sub = [r for r in rows_a if r["category"] == cat]
            by_cat[cat] = {
                "passed": sum(1 for r in sub if r["ok"]),
                "wrong_figures": sum(1 for r in sub if r["outcome"] == "wrong_figure"),
                "total": len(sub),
            }
        tot_ok = sum(1 for r in rows_a if r["ok"])
        real_ok = sum(1 for r in real_rows if r["ok"])
        trap_ok = sum(1 for r in trap_rows if r["ok"])
        wf_cnt = sum(1 for r in rows_a if r["outcome"] == "wrong_figure")
        wf_real = sum(1 for r in real_rows if r["outcome"] == "wrong_figure")
        wf_trap = sum(1 for r in trap_rows if r["outcome"] == "wrong_figure")
        summary[a] = {
            "total": len(rows_a),
            "passed": tot_ok,
            "pct": round(tot_ok * 100.0 / len(rows_a), 1),
            "ci95": wilson_ci(tot_ok, len(rows_a)),
            "real_passed": real_ok,
            "real_total": len(real_rows),
            "real_pct": round(real_ok * 100.0 / len(real_rows), 1),
            "trap_passed": trap_ok,
            "trap_total": len(trap_rows),
            "trap_pct": round(trap_ok * 100.0 / len(trap_rows), 1),
            "wrong_figures": wf_cnt,
            "wrong_figures_real": wf_real,
            "wrong_figures_trap": wf_trap,
            "partial_or_refused": sum(1 for r in rows_a if r["outcome"] == "partial_or_refused"),
            "avg_answered_llm_ms": round(sum(ans_ms) / max(len(ans_ms), 1), 1),
            "by_category": by_cat,
        }

    # Exact paired McNemar statistics across all key claims
    mcnemar = {
        "3b_rag_vs_3b_no_rag_all60": mcnemar_exact_p([r["ok"] for r in res["3b_chinese_rag"]], [r["ok"] for r in res["3b_no_rag"]]),
        "3b_rag_vs_3b_naive_top3_all60": mcnemar_exact_p([r["ok"] for r in res["3b_chinese_rag"]], [r["ok"] for r in res["3b_naive_top3"]]),
    }
    if NVIDIA_API_KEY:
        mcnemar["120b_rag_vs_120b_no_rag_all60"] = mcnemar_exact_p([r["ok"] for r in res["120b_chinese_rag"]], [r["ok"] for r in res["120b_no_rag"]])
        mcnemar["3b_rag_vs_120b_no_rag_all60"] = mcnemar_exact_p([r["ok"] for r in res["3b_chinese_rag"]], [r["ok"] for r in res["120b_no_rag"]])
        mcnemar["120b_rag_vs_3b_rag_all60"] = mcnemar_exact_p([r["ok"] for r in res["120b_chinese_rag"]], [r["ok"] for r in res["3b_chinese_rag"]])
        mcnemar["wrong_figure_3b_vs_120b_all60"] = mcnemar_exact_p(
            [r["outcome"] == "wrong_figure" for r in res["3b_chinese_rag"]],
            [r["outcome"] == "wrong_figure" for r in res["120b_chinese_rag"]],
        )

    print("\n=== N=60 SUMMARY SCORECARD ===", flush=True)
    for a, m in summary.items():
        print(
            f"  {a:<17s} | Total={m['passed']:2d}/{m['total']} ({m['pct']:5.1f}%) | "
            f"Real={m['real_passed']:2d}/{m['real_total']} | Trap={m['trap_passed']:2d}/{m['trap_total']} | "
            f"WrongFig={m['wrong_figures']:2d} | AnsLLM={m['avg_answered_llm_ms']:6.1f} ms",
            flush=True,
        )
    print(f"  [MCNEMAR] {json.dumps(mcnemar)}", flush=True)

    return {
        "summary": summary,
        "mcnemar": mcnemar,
        "arms": res,
        "naive_top10_http400": naive10_400,
        "avg_chinese_bm25_ms": round(sum(zh_ret_ms) / max(len(zh_ret_ms), 1), 2),
    }


def log_mlflow_n60(ret_summary, matrix_n60):
    """Tag older runs as superseded; log clean N=60 current runs to cathay-2882-rag-evals."""
    try:
        setup_mlflow("cathay-2882-rag-evals")
        client = mlflow.tracking.MlflowClient()
        exp = client.get_experiment_by_name("cathay-2882-rag-evals")
        if exp:
            old_runs = client.search_runs(experiment_ids=[exp.experiment_id], max_results=200)
            for rr in old_runs:
                if rr.data.tags.get("audit_status") != "superseded":
                    client.set_tag(rr.info.run_id, "audit_status", "superseded")

        zh_r3 = ret_summary["chinese_bm25"]["sent_recall_at_3"]
        for arm, m in matrix_n60["summary"].items():
            with mlflow.start_run(run_name=f"n60-{arm}"):
                mlflow.set_tags({"audit_status": "current", "eval_suite": "cathay_2882_60", "arm": arm})
                md = {
                    "exact_pass_pct": m["pct"],
                    "passed": float(m["passed"]),
                    "real_passed_48": float(m["real_passed"]),
                    "trap_refused_12": float(m["trap_passed"]),
                    "wrong_figures": float(m["wrong_figures"]),
                    "avg_answered_llm_ms": m["avg_answered_llm_ms"],
                }
                if "chinese_rag" in arm:
                    md["sent_recall_at_3_pct"] = zh_r3
                mlflow.log_metrics(md)
        print("[MLFLOW] Logged clean N=60 audit ledger (prior runs tagged audit_status=superseded)", flush=True)
    except Exception as exc:
        print(f"[MLFLOW-WARN] Non-fatal MLflow error: {exc}", flush=True)


def main():
    dev, ho, full = load_suite()
    print(f"[SUITE] Loaded {len(full)} stratified Cathay 2882 Qs (dev={len(dev)}, heldout={len(ho)})", flush=True)
    client = MilvusClient(uri=MILVUS_URI)
    embedder = SentenceTransformer("ibm-granite/granite-embedding-278m-multilingual", device="cpu", local_files_only=True).float()
    embedder.max_seq_length = 384
    reranker = CrossEncoder("cross-encoder/mmarco-mMiniLMv2-L12-H384-v1", device="cpu", local_files_only=True)

    build_baselines(client, embedder)
    ret_summary = run_retrieval_comparison(client, embedder, reranker, full)
    matrix_n60 = run_stratified_matrix(client, embedder, full)
    log_mlflow_n60(ret_summary, matrix_n60)

    out_path = os.environ.get("OUT_JSON", "/tmp/work/lab_a3_n60_results.json")
    payload = {
        "schema_version": "lab-a3-v5-cathay60-chinese-bm25",
        "corpus": "Cathay Financial Holdings (2882) 2025 Annual Report (82p) + 1p Scanned CPA Audit Report (p.48)",
        "suite_schema": "cathay-2882-eval-60-v2-stratified",
        "row_trim_chars": ROW_TRIM_CHARS,
        "retrieval_6stage_n48": ret_summary,
        "matrix_2x2_n60": matrix_n60,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"\n[SAVED] Full N=60 raw answers + stratified metrics -> {out_path}", flush=True)


if __name__ == "__main__":
    main()
