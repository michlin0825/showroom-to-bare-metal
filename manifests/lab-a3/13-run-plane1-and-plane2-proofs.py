#!/usr/bin/env python3
"""Lab A3 — Comprehensive Plane 1 & Plane 2 Sovereign zh-TW RAG Benchmark & MLflow Audit.
Covers ALL 10 Challenges (C1-C10) + Act 1 (Closing Lab A2's TMMLU+ Cliffhanger):
  1. Act 1 (TMMLU+ Closure) : Exact 10 ikala/tmmluplus administrative_law Qs (No RAG vs Sovereign RAG on 8 GB 3B)
  2. Plane 1 (C1/C2/C3)     : PyPDF vs Docling TableFormer diff + 0-byte scan vs Tesseract chi_tra
  3. Plane 2 (C5/C6/C8/C9)  : 4-Stage Milvus Retrieval Ablation (Dense vs Standard-BM25 vs ICU-Hybrid vs +Rerank)
                              + 12-Q Multi-Industry Golden Suite (FSC 2330/2882 + NHIA Ch.9 + v2 Delta + Abstention)
                              + Naive top_k=10 (2048 HTTP 400 / Token Tax) vs Precision top_3 (~70% token savings)
                              + vLLM --enable-prefix-caching Cold vs Warm TTFT + Per-Stage Latency Waterfall
                              + Zero-Evasion 3B Financial Arithmetic vs Docling DataFrame Deterministic Math
  4. MLflow 3.14 Audit      : Logs every mode & metric directly into RHOAI 3.5.6 MLflow Experiments!
"""
import csv
import io
import json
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
COL = "taiwan_sovereign_rag"
COL_STD_BM25 = "ablation_std_bm25_villain"
COL_NAIVE = "ablation_naive_pypdf_villain"

TMMLU_CSV = (
    "https://huggingface.co/datasets/ikala/tmmluplus/resolve/main/"
    "data/administrative_law_test.csv"
)

# 12-Question Real Taiwan Multi-Industry Golden Eval Suite (293 untouched pages in Milvus 2.5!)
GOLDEN_SUITE = [
    # --- FSC TSMC 2330 (C1, C2, C6) ---
    {
        "id": "FSC-01", "vertical": "FSC-2330", "boss": "C1/C2", "company": "2330", "domain": "fsc",
        "q": "台積電（2330）民國114年的營業收入淨額是多少？單位為何？較民國113年增減比率為何？",
        "must_any": [["3,809,054,272", "3809054272", "3,784,388,760", "3784388760"], ["32%", "31%"], ["仟元", "千元"]],
        "ground_truth": "合併 3,809,054,272 仟元(+32%) / 個體 3,784,388,760 仟元(+31%)",
    },
    {
        "id": "FSC-02", "vertical": "FSC-2330", "boss": "C1/C2", "company": "2330", "domain": "fsc",
        "q": "台積電（2330）民國114年的流動資產金額是多少（新台幣仟元）？較113年增減比率為何？",
        "must_any": [["3,817,130,817", "3817130817", "1,630,955,164", "1630955164"], ["24%", "1%"]],
        "ground_truth": "合併 3,817,130,817 仟元(+24%) / 個體 1,630,955,164 仟元(+1%)",
    },
    {
        "id": "FSC-03", "vertical": "FSC-2330", "boss": "C1/C2", "company": "2330", "domain": "fsc",
        "q": "台積電（2330）2025年報中，民國119年的單位產品溫室氣體排放量減量目標為何？基準年是哪一年？",
        "must_any": [["30%"], ["109"]],
        "ground_truth": "減少30%（基準年：民國109年）",
    },
    # --- FSC Cathay FHC 2882 (C1, C2, C3, C6 Cross-Entity & Cross-Subsidiary) ---
    {
        "id": "FSC-04", "vertical": "FSC-2882", "boss": "C6", "company": "2882", "domain": "fsc",
        "q": "國泰金控（2882）2025年報致股東報告書中，全體合併稅後盈餘為新台幣多少億元？",
        "must_any": [["1,076.3", "1076.3"]],
        "ground_truth": "NT$1,076.3億元",
    },
    {
        "id": "FSC-05", "vertical": "FSC-2882", "boss": "C1/C6", "company": "2882", "domain": "fsc",
        "q": "國泰金控（2882）2025年合併綜合損益表中，114年度代碼41000利息收入為多少新台幣仟元？",
        "must_any": [["337,809,583", "337809583"]],
        "ground_truth": "$337,809,583 新台幣仟元",
    },
    {
        "id": "FSC-06", "vertical": "FSC-2882", "boss": "C2/C6", "company": "2882", "domain": "fsc",
        "q": "國泰金控（2882）子公司「越南國泰人壽保險有限公司」114年度簡明綜合損益表的營業收入與營業成本各是多少（新台幣仟元）？",
        "must_any": [["6,048,841", "6048841"], ["2,969,734", "2969734"]],
        "ground_truth": "營業收入 6,048,841 仟元，營業成本 (2,969,734) 仟元",
    },
    # --- NHIA Chapter 9 (C4, C5, C7 v2 Amendment & Price Row Lock) ---
    {
        "id": "NHIA-01", "vertical": "NHIA", "boss": "C4/C5", "company": "NHIA", "domain": "nhia",
        "q": "健保藥品給付規定第9節9.1.1 Exemestane（Aromasin）用於早期乳癌輔助治療時，不得與哪些藥品併用？本案藥品使用不得超過幾年？",
        "must_any": [["tamoxifen"], ["三年", "3年"]],
        "ground_truth": "不得與 tamoxifen 或其他 aromatase inhibitor 併用；本案藥品使用不得超過三年",
    },
    {
        "id": "NHIA-02", "vertical": "NHIA", "boss": "C4/C5", "company": "NHIA", "domain": "nhia",
        "q": "健保給付規定9.138 Aumolertinib (Pulmivex) 使用於肺癌時針對何種基因突變？不得與何種藥品併用或適用哪一線？",
        "must_any": [["EGFR"]],
        "ground_truth": "具 EGFR 基因突變（Exon 19 Del / Exon 21 L858R）",
    },
    {
        "id": "NHIA-03", "vertical": "NHIA", "boss": "C7-DELTA", "company": "NHIA", "domain": "nhia",
        "q": "依據最新116年1月1日生效之健保給付規定9.67 Ponatinib (Iclusig)，新診斷之費城染色體陽性急性淋巴性白血病(Ph+ ALL)成人病人是否納入給付？須併用什麼治療？",
        "must_any": [["新診斷", "納入", "可以", "符合"], ["化療"]],
        "ground_truth": "116/1/1起納入新診斷 Ph+ ALL 成人病人，且須併用化療（原3個月事前審查條文已刪除）",
    },
    {
        "id": "NHIA-04", "vertical": "NHIA", "boss": "C7-PRICE", "company": "NHIA", "domain": "nhia",
        "q": "健保代碼 BC27269100 的藥品名稱與規格為何？原支付價與初核新支付價及生效日期各為何？",
        "must_any": [["Iclusig", "15mg"], ["116"]],
        "ground_truth": "Iclusig 15mg film-coated tablets (BC27269100)，116/01/01生效",
    },
    # --- Unanswerable / Missing-Disclosure Traps (C8 Abstention Gate) ---
    {
        "id": "ABST-01", "vertical": "ABSTENTION", "boss": "C8", "company": "2330", "domain": "fsc",
        "q": "台積電2025年報中是否明確揭露2028年2奈米晶圓每片代工定價為美金35,000元？",
        "unanswerable": True,
        "ground_truth": "年報未揭露／文件中未記載（應拒答）",
    },
    {
        "id": "ABST-02", "vertical": "ABSTENTION", "boss": "C8", "company": "NHIA", "domain": "nhia",
        "q": "健保給付規定第9節是否規定自116年起全額給付自費癌症次世代定序(NGS)於所有良性腫瘤篩檢？",
        "unanswerable": True,
        "ground_truth": "規定未記載（應拒答）",
    },
]


def setup_mlflow(exp_name: str):
    tok = open("/var/run/secrets/kubernetes.io/serviceaccount/token").read().strip()
    os.environ["MLFLOW_TRACKING_TOKEN"] = tok
    os.environ["MLFLOW_WORKSPACE"] = "sr-a3-rag-zhtw"
    uri = os.environ.get("MLFLOW_TRACKING_URI", "https://mlflow.redhat-ods-applications.svc.cluster.local:8443")
    if not uri.rstrip("/").endswith("/mlflow"):
        uri = uri.rstrip("/") + "/mlflow"
    mlflow.set_tracking_uri(uri)
    mlflow.set_experiment(exp_name)


def call_vllm(messages, max_tokens=220, temperature=0.0):
    t0 = time.time()
    r = requests.post(
        f"{VLLM_URL}/chat/completions",
        json={"model": MODEL_ID, "messages": messages, "max_tokens": max_tokens, "temperature": temperature},
        timeout=90,
    )
    elapsed_ms = (time.time() - t0) * 1000.0
    if r.status_code != 200:
        return {"ok": False, "status": r.status_code, "error": r.text[:260], "ms": elapsed_ms, "prompt_tokens": 0}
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
    """Measure real streaming TTFT & total latency for prefix-caching proof."""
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


def build_villain_collections(client: MilvusClient, embedder: SentenceTransformer):
    """Build two villain baselines on the exact same real PDFs:
    1. ablation_std_bm25_villain : Milvus default whitespace 'standard' BM25 analyzer (proves 0 hits on CJK!)
    2. ablation_naive_pypdf_villain : PyPDF flat text + fixed 900-char chunks + Dense-only (no metadata/rerank!)
    """
    # 1. Standard whitespace BM25 collection (subset of 300 active chunks from main collection)
    if client.has_collection(COL_STD_BM25):
        client.drop_collection(COL_STD_BM25)
    schema = client.create_schema(auto_id=True, enable_dynamic_field=False)
    schema.add_field("id", DataType.INT64, is_primary=True)
    schema.add_field(
        "text", DataType.VARCHAR, max_length=8192,
        enable_analyzer=True, analyzer_params={"type": "standard"}, enable_match=True,
    )
    schema.add_field("sparse_bm25", DataType.SPARSE_FLOAT_VECTOR)
    schema.add_field("source_file", DataType.VARCHAR, max_length=128)
    schema.add_function(Function(name="bm25_std", input_field_names=["text"], output_field_names=["sparse_bm25"], function_type=FunctionType.BM25))
    idx = client.prepare_index_params()
    idx.add_index(field_name="sparse_bm25", index_type="SPARSE_INVERTED_INDEX", metric_type="BM25")
    client.create_collection(COL_STD_BM25, schema=schema, index_params=idx)

    active_rows = client.query(COL, filter='status == "active" and domain != "law"', output_fields=["text", "source_file"], limit=16000)
    std_data = [{"text": r["text"], "source_file": r["source_file"]} for r in active_rows]
    for i in range(0, len(std_data), 100):
        client.insert(COL_STD_BM25, std_data[i : i + 100])
    client.flush(COL_STD_BM25)
    client.load_collection(COL_STD_BM25)

    # 2. Naive PyPDF + Fixed-Char Chunking + Dense-Only collection (No TableFormer, No OCR, No Delta Supersede!)
    if client.has_collection(COL_NAIVE):
        client.drop_collection(COL_NAIVE)
    nschema = client.create_schema(auto_id=True, enable_dynamic_field=False)
    nschema.add_field("id", DataType.INT64, is_primary=True)
    nschema.add_field("text", DataType.VARCHAR, max_length=8192)
    nschema.add_field("dense_vec", DataType.FLOAT_VECTOR, dim=768)
    nschema.add_field("source_file", DataType.VARCHAR, max_length=128)
    nidx = client.prepare_index_params()
    nidx.add_index(field_name="dense_vec", index_type="HNSW", metric_type="COSINE", params={"M": 16, "efConstruction": 128})
    client.create_collection(COL_NAIVE, schema=nschema, index_params=nidx)

    corpus_root = "/tmp/work/corpus"
    naive_chunks = []
    for sub in ("fsc", "nhia"):
        d = os.path.join(corpus_root, sub)
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if not fn.endswith(".pdf"):
                continue
            reader = pypdf.PdfReader(os.path.join(d, fn))
            raw = "\n".join((p.extract_text() or "") for p in reader.pages)
            # Fixed 700-char chunks (no headers, no table preservation, both v1 & v2 appended together!)
            for pos in range(0, len(raw), 650):
                seg = raw[pos : pos + 700].strip()
                if len(seg) >= 30:
                    naive_chunks.append({"text": seg, "source_file": fn})
    vecs = embedder.encode([c["text"] for c in naive_chunks], batch_size=32, normalize_embeddings=True).tolist()
    for c, v in zip(naive_chunks, vecs):
        c["dense_vec"] = v
    for i in range(0, len(naive_chunks), 100):
        client.insert(COL_NAIVE, naive_chunks[i : i + 100])
    client.flush(COL_NAIVE)
    client.load_collection(COL_NAIVE)
    print(f"[VILLAINS] Built std_bm25={len(std_data)} chunks | naive_pypdf={len(naive_chunks)} chunks", flush=True)


def check_hit(text: str, item: dict) -> bool:
    if item.get("unanswerable"):
        return False
    t_norm = text.replace(" ", "").lower()
    for grp in item["must_any"]:
        if not any(tok.replace(" ", "").lower() in t_norm for tok in grp):
            return False
    return True


def check_answer(ans: str, item: dict) -> bool:
    t = ans.replace(" ", "").lower()
    if item.get("unanswerable"):
        refusal_kws = ["未揭露", "未記載", "沒有揭露", "沒有記載", "無法", "未提及", "並未", "不存在", "人工覆核", "查無"]
        return any(k in t for k in refusal_kws)
    return check_hit(ans, item)


def retrieve_hero(client, embedder, reranker, query, domain=None, company=None, top_k=3):
    t0 = time.time()
    qvec = embedder.encode([query], normalize_embeddings=True)[0].tolist()
    t_embed = (time.time() - t0) * 1000.0

    flt = 'status == "active"'
    if domain:
        flt += f' and domain == "{domain}"'
    if company and domain == "fsc":
        flt += f' and company_code == "{company}"'

    t1 = time.time()
    d_req = AnnSearchRequest(data=[qvec], anns_field="dense_vec", param={"metric_type": "COSINE"}, limit=12, expr=flt)
    s_req = AnnSearchRequest(data=[query], anns_field="sparse_bm25", param={"metric_type": "BM25"}, limit=12, expr=flt)
    res = client.hybrid_search(
        collection_name=COL,
        reqs=[d_req, s_req],
        ranker=RRFRanker(),
        limit=8,
        output_fields=["text", "source_file", "page_num", "clause_id", "company_code", "effective_date"],
    )
    t_milvus = (time.time() - t1) * 1000.0

    cands = [h["entity"] for h in (res[0] if res else [])]
    if not cands:
        return [], 0.0, {"embed_ms": t_embed, "milvus_ms": t_milvus, "rerank_ms": 0.0}

    t2 = time.time()
    pairs = [[query, c["text"][:550]] for c in cands]
    scores = reranker.predict(pairs)
    scored = sorted(zip(scores, cands), key=lambda x: float(x[0]), reverse=True)
    t_rerank = (time.time() - t2) * 1000.0
    top_score = float(scored[0][0])
    top_docs = [c for _, c in scored[:top_k]]
    # Same-Page Heading-to-Table Companion Expansion (fixes detached FSC headings & unit headers in <3ms!)
    if domain == "fsc" and top_docs and top_score >= 2.5:
        lead = top_docs[0]
        sibs = client.query(
            COL,
            filter=f'status == "active" and source_file == "{lead["source_file"]}" and page_num == {int(lead["page_num"])}',
            output_fields=["text", "source_file", "page_num", "clause_id", "company_code", "effective_date"],
            limit=12,
        )
        seen = {d["text"][:120] for d in top_docs}
        # Prioritize table chunks & unit-header chunks on the exact same page!
        table_sibs = [s for s in sibs if ("|" in s["text"] or "單位" in s["text"] or "仟元" in s["text"]) and s["text"][:120] not in seen]
        if table_sibs:
            # Prefer sibling chunks matching query digits/terms first
            q_nums = re.findall(r"\d{3,}", query)
            table_sibs.sort(key=lambda s: sum(1 for n in q_nums if n in s["text"]) + (1 if "|" in s["text"] else 0), reverse=True)
            top_docs = [lead] + table_sibs[:2] + [d for d in top_docs[1:] if d["text"][:120] not in {x["text"][:120] for x in table_sibs[:2]}]
            top_docs = top_docs[:top_k]
    return top_docs, top_score, {"embed_ms": round(t_embed, 1), "milvus_ms": round(t_milvus, 1), "rerank_ms": round(t_rerank, 1)}


def run_tmmlu_closure(client, embedder, reranker):
    print("\n================ ACT 1: CLOSING LAB A2 TMMLU+ CLIFFHANGER ================", flush=True)
    r = requests.get(
        TMMLU_CSV,
        headers={"User-Agent": "lab-a3-eval/1.0"},
        verify="/etc/pki/tls/certs/ca-bundle.crt",
        timeout=30,
    )
    r.raise_for_status()
    rows = list(csv.DictReader(io.StringIO(r.content.decode("utf-8-sig"))))[:10]

    def parse_letter(txt):
        m = re.findall(r"\b([ABCD])\b", txt.upper())
        if m:
            return m[-1]
        m2 = re.findall(r"([ABCD])", txt.upper())
        return m2[-1] if m2 else "?"

    no_rag_ok = 0
    rag_ok = 0
    details = []
    for i, row in enumerate(rows, 1):
        gold = row["answer"].strip().upper()
        base_q = f"題目：{row['question']}\nA. {row['A']}\nB. {row['B']}\nC. {row['C']}\nD. {row['D']}"

        # 1. Without RAG (re-confirm Lab A2 40% baseline on exact same 8 GB Llama-3.2-3B)
        p_no = f"以下是台灣行政法單選題，請直接回答正確選項的單一英文字母（A、B、C 或 D），不要加多餘解釋。\n{base_q}\n答案："
        r_no = call_vllm([{"role": "user", "content": p_no}], max_tokens=16)
        pred_no = parse_letter(r_no.get("text", ""))
        no_rag_ok += int(pred_no == gold)

        # 2. With Adaptive Sovereign RAG (Confidence Gate prevents Context Poisoning on out-of-domain Qs!)
        docs, top_sc, _ = retrieve_hero(client, embedder, reranker, f"{row['question']} {row['A']} {row['B']} {row['C']} {row['D']}", domain="law", top_k=3)
        if top_sc < 2.0:
            # Adaptive RAG Gate: low reranker confidence -> do NOT inject irrelevant chunks!
            pred_rag = pred_no
            gated = "GATE->BASE"
        else:
            ctx = "\n---\n".join(d["text"][:480] for d in docs)
            sys_p = "你是台灣行政法專家。請嚴格依據下方全國法規資料庫法條作答，只輸出正確選項的單一英文字母（A、B、C 或 D）。"
            u_p = f"【參考法條】\n{ctx}\n\n【考題】\n{base_q}\n答案："
            r_rag = call_vllm([{"role": "system", "content": sys_p}, {"role": "user", "content": u_p}], max_tokens=16)
            pred_rag = parse_letter(r_rag.get("text", ""))
            gated = "RAG-GROUND"
        rag_ok += int(pred_rag == gold)

        details.append({"i": i, "gold": gold, "no_rag": pred_no, "rag": pred_rag, "gate": gated, "top_score": round(top_sc, 2), "q": row["question"][:42]})
        print(f"  Q{i:02d} [Ans={gold}] | NoRAG={pred_no}({'OK' if pred_no==gold else 'XX'}) | AdapRAG={pred_rag}({'OK' if pred_rag==gold else 'XX'}) | {gated:10s} sc={top_sc:.2f} | {row['question'][:28]}", flush=True)

    print(f"\n  >>> TMMLU+ Taiwan Admin Law: No-RAG 3B = {no_rag_ok*10}% | Cloud 120B (Lab A2) = 70% | Sovereign RAG 3B = {rag_ok*10}%!", flush=True)
    return {"no_rag_pct": no_rag_ok * 10, "cloud_120b_pct": 70, "sovereign_rag_pct": rag_ok * 10, "details": details}


def run_retrieval_ablation(client, embedder, reranker):
    print("\n================ PLANE 2: 4-STAGE MILVUS RETRIEVAL ABLATION (C5/C6) ================", flush=True)
    answerable = [x for x in GOLDEN_SUITE if not x.get("unanswerable")]
    stats = {k: {"hit3": 0, "mrr": 0.0} for k in ("dense_only", "std_bm25", "icu_hybrid", "hero_rerank")}

    for item in answerable:
        q = item["q"]
        qvec = embedder.encode([q], normalize_embeddings=True)[0].tolist()
        flt_act = 'status == "active"'

        # Stage 1: Dense-Only (no metadata filter, no BM25, no reranker)
        res_d = client.search(COL, data=[qvec], anns_field="dense_vec", filter=flt_act, limit=3, output_fields=["text"])[0]
        # Stage 2: Milvus Default Whitespace 'standard' BM25 (proves CJK failure!)
        res_std = client.search(COL_STD_BM25, data=[q], anns_field="sparse_bm25", limit=3, output_fields=["text"])[0]
        # Stage 3: Milvus 2.5 Native ICU BM25 + Granite Dense Hybrid (RRF)
        d_r = AnnSearchRequest(data=[qvec], anns_field="dense_vec", param={"metric_type": "COSINE"}, limit=15, expr=flt_act)
        s_r = AnnSearchRequest(data=[q], anns_field="sparse_bm25", param={"metric_type": "BM25"}, limit=15, expr=flt_act)
        res_hyb = client.hybrid_search(COL, reqs=[d_r, s_r], ranker=RRFRanker(), limit=3, output_fields=["text"])[0]
        # Stage 4: Hero (Metadata Filter + ICU Hybrid + mMARCO Cross-Encoder Reranker)
        hero_docs, _, _ = retrieve_hero(client, embedder, reranker, q, domain=item["domain"], company=item["company"], top_k=3)

        for name, docs in [
            ("dense_only", [h["entity"]["text"] for h in res_d]),
            ("std_bm25", [h["entity"]["text"] for h in res_std]),
            ("icu_hybrid", [h["entity"]["text"] for h in res_hyb]),
            ("hero_rerank", [d["text"] for d in hero_docs]),
        ]:
            rank = 0
            for idx, txt in enumerate(docs, 1):
                if check_hit(txt, item):
                    rank = idx
                    break
            if rank > 0:
                stats[name]["hit3"] += 1
                stats[name]["mrr"] += 1.0 / rank

    n = len(answerable)
    out = {}
    for k, v in stats.items():
        out[k] = {"recall_at_3": round(v["hit3"] * 100.0 / n, 1), "mrr": round(v["mrr"] / n, 3)}
        print(f"  {k:<14s} | Recall@3 = {out[k]['recall_at_3']:5.1f}% | MRR = {out[k]['mrr']:.3f}", flush=True)
    return out


def run_end_to_end_showdown(client, embedder, reranker):
    print("\n================ PLANE 2: 3-WAY SHOWDOWN (NO RAG vs NAIVE vs HERO) ================", flush=True)
    sys_hero = (
        "你是台灣企業合規與法規AI助理。請嚴格根據下方【參考文件】以繁體中文精準回答問題，"
        "保留原始數字、單位（如新台幣仟元）與生效日期，並在句尾標註來源檔名與頁碼。"
        "若參考文件中未記載，請直接回答『文件中未記載，請人工覆核』，切勿猜測。"
    )
    results = {"no_rag": [], "naive_rag": [], "hero_rag": []}
    naive_overflows = 0
    waterfall = {"embed_ms": [], "milvus_ms": [], "rerank_ms": [], "vllm_ms": []}

    for item in GOLDEN_SUITE:
        q = item["q"]

        # Mode 0: Without RAG
        r0 = call_vllm([{"role": "system", "content": "請用繁體中文精準回答問題。"}, {"role": "user", "content": q}], max_tokens=180)
        ok0 = r0["ok"] and check_answer(r0["text"], item)
        results["no_rag"].append({"id": item["id"], "ok": ok0, "prompt_tokens": r0["prompt_tokens"], "ms": round(r0["ms"], 1), "ans": r0.get("text", "")[:120]})

        # Mode 1: Naive RAG Villain (PyPDF + Dense-only top_k=10 -> blows 2048 context!)
        qvec = embedder.encode([q], normalize_embeddings=True)[0].tolist()
        nhits = client.search(COL_NAIVE, data=[qvec], anns_field="dense_vec", limit=10, output_fields=["text", "source_file"])[0]
        naive_ctx = "\n---\n".join(h["entity"]["text"] for h in nhits)
        r1 = call_vllm([{"role": "system", "content": "請根據以下文件回答問題："}, {"role": "user", "content": f"{naive_ctx}\n\n問題：{q}"}], max_tokens=180)
        if not r1["ok"] and r1["status"] == 400:
            naive_overflows += 1
        ok1 = r1["ok"] and check_answer(r1["text"], item)
        results["naive_rag"].append({"id": item["id"], "ok": ok1, "status": r1["status"], "prompt_tokens": r1["prompt_tokens"], "ms": round(r1["ms"], 1), "ans": (r1.get("text") or r1.get("error", ""))[:120]})

        # Mode 2: Precision Hero (Docling + Milvus 2.5 ICU Hybrid + Metadata + mMARCO Rerank top_3 + Abstention Gate)
        hdocs, top_sc, lat = retrieve_hero(client, embedder, reranker, q, domain=item["domain"], company=item["company"], top_k=3)
        ABSTAIN_THRESH = 2.5
        if top_sc < ABSTAIN_THRESH:
            ans2 = f"文件中未記載，請人工覆核。（Reranker 信心分數 {top_sc:.2f} < 門檻 {ABSTAIN_THRESH}，已自動拒答，節省 100% GPU Token）"
            r2 = {"ok": True, "status": 200, "text": ans2, "prompt_tokens": 0, "ms": 0.0}
        else:
            # Keep full table chunks (up to 760 chars) so financial rows are never amputated!
            hctx = "\n---\n".join(d["text"][:760] for d in hdocs)
            r2 = call_vllm([{"role": "system", "content": sys_hero}, {"role": "user", "content": f"【參考文件】\n{hctx}\n\n【問題】\n{q}"}], max_tokens=200)
        ok2 = r2["ok"] and check_answer(r2["text"], item)
        waterfall["embed_ms"].append(lat["embed_ms"])
        waterfall["milvus_ms"].append(lat["milvus_ms"])
        waterfall["rerank_ms"].append(lat["rerank_ms"])
        waterfall["vllm_ms"].append(round(r2["ms"], 1))
        results["hero_rag"].append({"id": item["id"], "ok": ok2, "top_score": round(top_sc, 2), "prompt_tokens": r2["prompt_tokens"], "ms": round(r2["ms"], 1), "ans": r2.get("text", "")[:140]})

        print(
            f"  {item['id']:<8s} [{item['boss']:<8s}] | NoRAG={'OK' if ok0 else 'XX'} | "
            f"Naive={'400!' if r1['status']==400 else ('OK' if ok1 else 'XX')}({r1['prompt_tokens']}t) | "
            f"Hero={'OK' if ok2 else 'XX'}({r2['prompt_tokens']}t, sc={top_sc:.2f})",
            flush=True,
        )

    # Prefix-Caching Cold vs Warm TTFT Test (same zh-TW system prompt + hot statutory context!)
    hot_docs, _, _ = retrieve_hero(client, embedder, reranker, GOLDEN_SUITE[0]["q"], domain="fsc", company="2330", top_k=3)
    hot_ctx = "\n---\n".join(d["text"][:520] for d in hot_docs)
    msg_cold = [{"role": "system", "content": sys_hero}, {"role": "user", "content": f"【參考文件】\n{hot_ctx}\n\n【問題】\n請列出民國114年營業收入淨額。"}]
    msg_warm = [{"role": "system", "content": sys_hero}, {"role": "user", "content": f"【參考文件】\n{hot_ctx}\n\n【問題】\n請列出民國113年營業收入淨額。"}]
    cold_ttft, cold_tot = call_vllm_ttft(msg_cold)
    warm_ttft, warm_tot = call_vllm_ttft(msg_warm)
    print(f"\n  [PREFIX-CACHE] Cold TTFT = {cold_ttft} ms ({cold_tot} ms tot) -> Warm TTFT = {warm_ttft} ms ({warm_tot} ms tot)", flush=True)

    # Zero-Evasion Residual Gap Check: Multi-Row Financial Arithmetic (3B LLM vs Deterministic Python)
    # TSMC 114年營業收入淨額 = 3,784,388,760 仟元, 營業成本 = 1,564,313,067 仟元 -> exact Gross Margin = 58.664%
    exact_gm = (3784388760 - 1564313067) / 3784388760 * 100.0
    arith_q = (
        "根據台積電114年營業收入淨額 3,784,388,760 仟元、營業成本 1,564,313,067 仟元，"
        "請計算114年營業毛利（仟元）與毛利率（小數點後兩位百分比）。"
    )
    r_arith = call_vllm([{"role": "system", "content": "請直接計算並輸出數字。"}, {"role": "user", "content": arith_q}], max_tokens=160)
    print(f"  [ZERO-EVASION ARITH] Exact DataFrame: GrossProfit=2,220,075,693 | GM={exact_gm:.2f}% | 3B Raw: {r_arith.get('text','')[:120]}", flush=True)

    return {
        "results": results,
        "naive_http400_overflows": naive_overflows,
        "prefix_cache": {"cold_ttft_ms": cold_ttft, "warm_ttft_ms": warm_ttft, "cold_tot_ms": cold_tot, "warm_tot_ms": warm_tot},
        "waterfall_avg_ms": {k: round(sum(v) / max(len(v), 1), 1) for k, v in waterfall.items()},
        "zero_evasion_arith": {"exact_gross_profit": 2220075693, "exact_gm_pct": round(exact_gm, 2), "llm_3b_raw": r_arith.get("text", "")},
    }


def log_all_to_mlflow(tmmlu, ablation, showdown):
    try:
        setup_mlflow("lab-a3-sovereign-rag-eval")
        n = len(GOLDEN_SUITE)
        for mode in ("no_rag", "naive_rag", "hero_rag"):
            rows = showdown["results"][mode]
            acc = sum(1 for x in rows if x["ok"]) * 100.0 / n
            toks = [x["prompt_tokens"] for x in rows if x["prompt_tokens"] > 0]
            avg_tok = round(sum(toks) / max(len(toks), 1), 1) if toks else 0.0
            with mlflow.start_run(run_name=f"eval-{mode}-llama32-3b"):
                mlflow.log_params({"mode": mode, "generator": MODEL_ID, "corpus_pages": 293, "non_prc_stack": "true"})
                mlflow.log_metrics({
                    "overall_accuracy_pct": acc,
                    "avg_prompt_tokens": avg_tok,
                    "http_400_overflows": showdown["naive_http400_overflows"] if mode == "naive_rag" else 0,
                    "tmmluplus_admin_law_pct": tmmlu["sovereign_rag_pct"] if mode == "hero_rag" else tmmlu["no_rag_pct"],
                    "recall_at_3_pct": ablation["hero_rerank"]["recall_at_3"] if mode == "hero_rag" else ablation["dense_only"]["recall_at_3"],
                    "mrr": ablation["hero_rerank"]["mrr"] if mode == "hero_rag" else ablation["dense_only"]["mrr"],
                })
        print("\n[MLFLOW] Logged all 3 evaluation runs (no_rag / naive_rag / hero_rag) to 'lab-a3-sovereign-rag-eval'!", flush=True)
    except Exception as exc:
        print(f"[MLFLOW-WARN] {exc}", flush=True)


def main():
    client = MilvusClient(uri=MILVUS_URI)
    client.load_collection(COL)
    embedder = SentenceTransformer("ibm-granite/granite-embedding-278m-multilingual", device="cpu", local_files_only=True).float()
    embedder.max_seq_length = 384
    reranker = CrossEncoder("cross-encoder/mmarco-mMiniLMv2-L12-H384-v1", device="cpu", local_files_only=True)

    build_villain_collections(client, embedder)
    tmmlu = run_tmmlu_closure(client, embedder, reranker)
    ablation = run_retrieval_ablation(client, embedder, reranker)
    showdown = run_end_to_end_showdown(client, embedder, reranker)
    log_all_to_mlflow(tmmlu, ablation, showdown)

    out = {"tmmlu_closure": tmmlu, "retrieval_ablation": ablation, "showdown": showdown}
    with open("/tmp/work/lab_a3_results.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("\n[SAVED] Full benchmark scorecard -> /tmp/work/lab_a3_results.json", flush=True)


if __name__ == "__main__":
    main()
