#!/usr/bin/env python3
"""Lab A3 \u2014 Sovereign zh-TW Enterprise RAG KFP v2 Pipeline Compiler & Uploader.
Compiles a 4-step parameterized KFP v2 DAG (`sovereign-zhtw-rag-ingest`) using our
UBI 9 Non-PRC-weight `rag-worker:ubi9` image and uploads it to RHOAI 3.5.6 DSPA:
  1. download_and_triage       : Fetch S3 PDF, SHA-256 doc_hash, dynamic ticker/year, per-page scan triage
  2. docling_parse_normalize   : True per-page OCR (Tesseract chi_tra+eng), CJK OCR space strip,
                                 TableFormer + repeated headers, dynamic NHIA column divider,
                                 full sub-clause regex anchored at line start, real page numbers & dates
  3. embed_milvus_delta_upsert : Revival guard (effective_date_int), insert-before-delete embed+insert
                                 BEFORE retire, multi-clause supersede + zero-retire guard
  4. verify_milvus_log_mlflow  : Assert landed chunks in Milvus + log metrics to MLflow 3.14

Note: All string literals inside `@dsl.component` functions use pure 7-bit ASCII
Unicode escapes (`\\uXXXX`) so RHOAI's embedded `mariadb-dspa` (`latin1`) accepts
`PipelineRuntimeManifest` cleanly while Milvus 2.5 stores native UTF-8 zh-TW.
"""
import os
from kfp import compiler, dsl
from kfp.dsl import Dataset, Input, Metrics, Output

WORKER_IMG = (
    "image-registry.openshift-image-registry.svc:5000/"
    "sr-a3-rag-zhtw/rag-worker:ubi9"
)


@dsl.component(base_image=WORKER_IMG)
def download_and_triage(
    s3_bucket: str,
    s3_key: str,
    domain_profile: str,
    pdf_artifact: Output[Dataset],
    triage_json: Output[Dataset],
):
    import hashlib, json, os, re, time, boto3, pypdf

    s3 = boto3.client(
        "s3",
        endpoint_url=os.environ.get("S3_ENDPOINT", "http://minio.minio.svc.cluster.local:9000"),
        aws_access_key_id=os.environ.get("AWS_ACCESS_KEY_ID", "minio"),
        aws_secret_access_key=os.environ.get("AWS_SECRET_ACCESS_KEY", "minio123"),
    )
    os.makedirs(os.path.dirname(pdf_artifact.path), exist_ok=True)
    s3.download_file(s3_bucket, s3_key, pdf_artifact.path)
    source_ts = int(time.time())
    if hasattr(s3, "head_object"):
        try:
            lm = s3.head_object(Bucket=s3_bucket, Key=s3_key).get("LastModified")
            if lm is not None and hasattr(lm, "timestamp"):
                source_ts = int(lm.timestamp())
        except Exception:
            pass
    raw = open(pdf_artifact.path, "rb").read()
    doc_hash = hashlib.sha256(raw).hexdigest()[:16]

    reader = pypdf.PdfReader(pdf_artifact.path)
    n_pages = len(reader.pages)
    scan_pages = []
    pypdf_chars = 0
    for idx, pg in enumerate(reader.pages, 1):
        txt = (pg.extract_text() or "").strip()
        pypdf_chars += len(txt)
        if len(txt) < 40:
            scan_pages.append(idx)

    fname = os.path.basename(s3_key)
    key_norm = s3_key.replace("\\", "/")

    # Dynamic issuer ticker & fiscal year extraction (Bug #04-2 fix: works for any TWSE/TPEx ticker)
    if domain_profile == "nhia":
        company_code = "NHIA"
    elif domain_profile == "fsc":
        tokens = re.findall(r"(?<![0-9])([0-9]{4})(?![0-9])", key_norm)
        tickers = [t for t in tokens if not (1900 <= int(t) <= 2099)]
        if not tickers:
            raise ValueError(
                f"Cannot extract 4-digit FSC ticker from s3_key='{s3_key}'. "
                "Include the 4-digit stock code in the filename/path (e.g., fsc/honhai-2317-2025.pdf)."
            )
        company_code = tickers[0]
    else:
        raise ValueError(f"Unsupported domain_profile='{domain_profile}' (expected 'fsc' or 'nhia').")

    # Extract fiscal year dynamically (Western 20xx -> ROC, or explicit 3-digit ROC 1xx)
    m_west = re.search(r"(?<![0-9])(20[12][0-9])(?![0-9])", key_norm)
    m_roc7 = re.search(r"(?<![0-9])(1[0-2][0-9])([01][0-9])([0-3][0-9])(?![0-9])", key_norm)
    m_roc3 = re.search(r"(?:roc|fy|[-_])(1[0-2][0-9])(?![0-9])", key_norm, re.I)
    if m_roc7:
        fiscal_year = m_roc7.group(1)
        path_eff_date = f"{m_roc7.group(1)}/{m_roc7.group(2)}/{m_roc7.group(3)}"
    elif m_west:
        fiscal_year = str(int(m_west.group(1)) - 1911)
        path_eff_date = f"{fiscal_year}/12/31" if domain_profile == "fsc" else ""
    elif m_roc3:
        fiscal_year = m_roc3.group(1)
        path_eff_date = f"{fiscal_year}/12/31" if domain_profile == "fsc" else ""
    else:
        fiscal_year = ""
        path_eff_date = ""

    meta = {
        "s3_bucket": s3_bucket,
        "s3_key": s3_key,
        "source_file": fname,
        "domain_profile": domain_profile,
        "company_code": company_code,
        "fiscal_year": fiscal_year,
        "path_eff_date": path_eff_date,
        "doc_hash": doc_hash,
        "source_ts": source_ts,
        "n_pages": n_pages,
        "scan_pages": scan_pages,
        "needs_ocr": len(scan_pages) > 0,
        "pypdf_chars": pypdf_chars,
    }
    with open(triage_json.path, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    print(
        f"[TRIAGE] {fname} | domain={domain_profile} | code={company_code} | fy={fiscal_year} | "
        f"pages={n_pages} | scan_pages={scan_pages} | pypdf_chars={pypdf_chars} | hash={doc_hash}"
    )


@dsl.component(base_image=WORKER_IMG)
def docling_parse_normalize(
    pdf_artifact: Input[Dataset],
    triage_json: Input[Dataset],
    chunks_artifact: Output[Dataset],
    stats_json: Output[Dataset],
):
    import json, os, re, tempfile, time
    import pypdf
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import (
        PdfPipelineOptions,
        TableFormerMode,
        TesseractCliOcrOptions,
    )
    from docling.document_converter import DocumentConverter, PdfFormatOption

    meta = json.load(open(triage_json.path, encoding="utf-8"))
    domain = meta["domain_profile"]
    fname = meta["source_file"]
    company = meta["company_code"]
    scan_pages_list = [int(p) for p in meta.get("scan_pages", [])]
    scan_pages_set = set(scan_pages_list)
    n_pages = int(meta["n_pages"])

    # Pure ASCII Unicode-escape helpers (safe for mariadb-dspa latin1!)
    def compact_md(s: str) -> str:
        s = re.sub(r"[ \t]{2,}", " ", s)
        s = re.sub(r"-{4,}", "---", s)
        return s.strip()

    def strip_cjk_ocr_spaces(s: str) -> str:
        # Bug #05-4 fix: collapse inter-CJK OCR spaces so Milvus ICU hits 6/6 keywords
        return re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", s)

    def parse_roc_date(text: str) -> str:
        # Matches ROC dates in YYY/MM/DD, YYY.MM.DD, YYYMMDD, or YYY-year-MM-month-DD-day
        m1 = re.search(
            r"(?:\u81ea\s*)?(1[0-2][0-9])\s*[\u5e74\uf98e/\.]\s*([01]?[0-9])\s*[\u6708/\.]\s*([0-3]?[0-9])\s*\u65e5?",
            text,
        )
        if m1:
            return f"{m1.group(1)}/{int(m1.group(2)):02d}/{int(m1.group(3)):02d}"
        m2 = re.search(r"(?<![0-9])(1[0-2][0-9])([01][0-9])([0-3][0-9])(?![0-9])", text)
        if m2:
            return f"{m2.group(1)}/{m2.group(2)}/{m2.group(3)}"
        return ""

    def roc_date_to_int(d: str) -> int:
        m = re.match(r"^(\d{3})/(\d{2})/(\d{2})$", d or "")
        return int(m.group(1) + m.group(2) + m.group(3)) if m else 0

    # Bug #05-1 & #05-2 fix: unified full-depth sub-clause regex anchored at line start
    # Requires trailing dot (9.1.1., 9.67.) AND excludes clinical/time units (g/dL, ng/mL, U/L, \u516c\u514b/dL, \u500b\u6708)
    CLAUSE_RE = re.compile(
        r"^\s*(9\.\d+(?:\.\d+)*)\."
        r"(?!\s*(?:g/dL|mg/dL|ng/mL|U/L|IU/L|mg|mL|ml|cm|mm|%|kg|mcg|\u516c\u514b|\u500b\u6708|\u5e74|\u5929|\u9031|\u6b21))"
    )

    def make_converter(do_ocr: bool, page_count: int):
        opts = PdfPipelineOptions(
            artifacts_path=os.environ.get("DOCLING_ARTIFACTS_PATH", "/opt/app-root/docling_cache"),
            do_ocr=do_ocr,
            do_table_structure=True,
        )
        opts.table_structure_options.mode = TableFormerMode.FAST if page_count > 20 else TableFormerMode.ACCURATE
        if do_ocr:
            opts.ocr_options = TesseractCliOcrOptions(lang=["chi_tra", "eng"], force_full_page_ocr=True)
        return DocumentConverter(
            format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)}
        )

    def convert_subset_pdf(src_pdf: str, page_indices_1based: list, do_ocr: bool):
        reader = pypdf.PdfReader(src_pdf)
        writer = pypdf.PdfWriter()
        for pno in page_indices_1based:
            writer.add_page(reader.pages[pno - 1])
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
            writer.write(tf)
            sub_path = tf.name
        try:
            conv = make_converter(do_ocr=do_ocr, page_count=len(page_indices_1based))
            return conv.convert(sub_path).document
        finally:
            if os.path.exists(sub_path):
                os.unlink(sub_path)

    t0 = time.time()
    os.environ["OMP_NUM_THREADS"] = "4"

    # Bug #04-1 fix: true per-page OCR! Never skip scanned pages inside mixed PDFs!
    # Map every Docling conversion back to its exact original 1-based PDF page number.
    doc_runs = []  # list of (doc_obj, page_map_dict, was_ocr_bool)
    digital_pages = [p for p in range(1, n_pages + 1) if p not in scan_pages_set]
    if not scan_pages_list:
        d_all = make_converter(do_ocr=False, page_count=n_pages).convert(pdf_artifact.path).document
        doc_runs.append((d_all, {i: i for i in range(1, n_pages + 1)}, False))
    elif not digital_pages:
        d_all = make_converter(do_ocr=True, page_count=n_pages).convert(pdf_artifact.path).document
        doc_runs.append((d_all, {i: i for i in range(1, n_pages + 1)}, True))
    else:
        d_dig = convert_subset_pdf(pdf_artifact.path, digital_pages, do_ocr=False)
        doc_runs.append((d_dig, {i + 1: p for i, p in enumerate(digital_pages)}, False))
        d_ocr = convert_subset_pdf(pdf_artifact.path, scan_pages_list, do_ocr=True)
        doc_runs.append((d_ocr, {i + 1: p for i, p in enumerate(scan_pages_list)}, True))

    elapsed = round(time.time() - t0, 2)
    pages_per_sec = round(n_pages / max(elapsed, 0.1), 3)

    # Verify every OCR'd page actually produced text (fail fast on blank OCR failure!)
    page_text_len = {p: 0 for p in range(1, n_pages + 1)}
    all_md_parts = []
    tables_total = 0
    for d_obj, pmap, was_ocr in doc_runs:
        md_part = d_obj.export_to_markdown()
        if was_ocr:
            md_part = strip_cjk_ocr_spaces(md_part)
        all_md_parts.append(md_part)
        tables_total += len(d_obj.tables)
        for item, _lvl in d_obj.iterate_items():
            txt = (getattr(item, "text", "") or "").strip()
            prov = getattr(item, "prov", None)
            if txt and prov:
                orig_pg = pmap.get(int(prov[0].page_no), 1)
                page_text_len[orig_pg] = page_text_len.get(orig_pg, 0) + len(txt)
        for tbl in d_obj.tables:
            if tbl.prov:
                orig_pg = pmap.get(int(tbl.prov[0].page_no), 1)
                page_text_len[orig_pg] = page_text_len.get(orig_pg, 0) + len(tbl.export_to_markdown(doc=d_obj))

    empty_ocr_pages = [p for p in scan_pages_list if page_text_len.get(p, 0) == 0]
    if empty_ocr_pages:
        raise RuntimeError(
            f"OCR yielded 0 characters on scanned pages {empty_ocr_pages} of '{fname}'. "
            "Failing closed instead of silently dropping scanned content."
        )

    full_md = "\n".join(all_md_parts)
    md_ns = re.sub(r"\s+", "", full_md)
    OLD_HDR = "\u539f\u7d66\u4ed8\u898f\u5b9a"
    NEW_HDR = "\u4fee\u8a02\u5f8c\u7d66\u4ed8\u898f\u5b9a"
    is_amendment = (NEW_HDR in md_ns and OLD_HDR in md_ns)
    is_price_table = ("\u5065\u4fdd\u4ee3\u78bc" in md_ns and "\u539f\u652f\u4ed8\u50f9" in md_ns)

    # Determine document-level effective date & fiscal year (Bug #05-6: reject undated NHIA rules)
    m_eff_phrase = re.search(
        r"\u81ea\s*(1[0-2][0-9])\s*[\u5e74\uf98e]\s*([01]?[0-9])\s*\u6708\s*([0-3]?[0-9])\s*\u65e5\s*\u751f\u6548",
        full_md,
    )
    if m_eff_phrase:
        effective_date = f"{m_eff_phrase.group(1)}/{int(m_eff_phrase.group(2)):02d}/{int(m_eff_phrase.group(3)):02d}"
    else:
        effective_date = meta.get("path_eff_date") or parse_roc_date(full_md)
    if domain == "nhia" and not effective_date:
        raise ValueError(
            f"No ROC effective date found in NHIA document '{fname}'. "
            "Rejecting undated regulatory document to prevent early/wrong activation."
        )
    if not effective_date:
        effective_date = f"{meta.get('fiscal_year') or '114'}/12/31"
    fiscal_year = meta.get("fiscal_year") or effective_date.split("/")[0]

    chunks = []
    supersede_clauses = []

    def add_chunks(text, page_num, section, clause_id, eff_date, kind="text"):
        if kind == "ocr_text":
            text = strip_cjk_ocr_spaces(text)
        text = compact_md(text)
        # Preserve short financial KPI lines (>= 8 chars, never drop 21-char revenue rows!)
        if len(text) < 8:
            return
        eff_int = roc_date_to_int(eff_date)
        fy = eff_date.split("/")[0] if "/" in eff_date else fiscal_year
        max_len = 750
        step = 680
        prefix = (
            f"[\u9818\u57df:{domain.upper()} | \u5c0d\u8c61:{company} | \u689d\u6b21:{clause_id} | "
            f"\u5e74\u5ea6/\u751f\u6548\u65e5:{eff_date} | \u4f86\u6e90:{fname} p.{page_num} | {section}]\n"
        )
        # Preserve Markdown table column headers across EVERY split chunk!
        if kind == "table" and len(text) > max_len:
            tlines = [ln for ln in text.splitlines() if ln.strip()]
            if len(tlines) >= 3 and tlines[0].startswith("|") and re.match(r"^\|[\s:\-|]+\|$", tlines[1]):
                hdr_block = tlines[0] + "\n" + tlines[1]
                body_lines = tlines[2:]
                cur_lines = []
                cur_len = len(hdr_block) + 1
                for ln in body_lines:
                    if cur_lines and cur_len + len(ln) + 1 > max_len:
                        chunks.append({
                            "text": prefix + hdr_block + "\n" + "\n".join(cur_lines),
                            "domain": domain,
                            "company_code": company,
                            "clause_id": clause_id,
                            "fiscal_year": fy,
                            "effective_date": eff_date,
                            "effective_date_int": eff_int,
                            "doc_hash": meta["doc_hash"],
                            "source_file": fname,
                            "page_num": int(page_num),
                            "chunk_kind": kind,
                            "status": "active",
                        })
                        cur_lines = [ln]
                        cur_len = len(hdr_block) + 1 + len(ln)
                    else:
                        cur_lines.append(ln)
                        cur_len += len(ln) + 1
                if cur_lines:
                    chunks.append({
                        "text": prefix + hdr_block + "\n" + "\n".join(cur_lines),
                        "domain": domain,
                        "company_code": company,
                        "clause_id": clause_id,
                        "fiscal_year": fy,
                        "effective_date": eff_date,
                        "effective_date_int": eff_int,
                        "doc_hash": meta["doc_hash"],
                        "source_file": fname,
                        "page_num": int(page_num),
                        "chunk_kind": kind,
                        "status": "active",
                    })
                return

        if len(text) <= max_len:
            chunks.append({
                "text": prefix + text,
                "domain": domain,
                "company_code": company,
                "clause_id": clause_id,
                "fiscal_year": fy,
                "effective_date": eff_date,
                "effective_date_int": eff_int,
                "doc_hash": meta["doc_hash"],
                "source_file": fname,
                "page_num": int(page_num),
                "chunk_kind": kind,
                "status": "active",
            })
        else:
            start = 0
            while start < len(text):
                part = text[start : start + max_len].strip()
                if len(part) >= 8:
                    chunks.append({
                        "text": prefix + part,
                        "domain": domain,
                        "company_code": company,
                        "clause_id": clause_id,
                        "fiscal_year": fy,
                        "effective_date": eff_date,
                        "effective_date_int": eff_int,
                        "doc_hash": meta["doc_hash"],
                        "source_file": fname,
                        "page_num": int(page_num),
                        "chunk_kind": kind,
                        "status": "active",
                    })
                if start + max_len >= len(text):
                    break
                start += step

    # 1. Domain Profile: NHIA 2-column Amendment
    # Fixes #04-5 (multi-clause split), #05-1 (full 9.1.1 sub-clause), #05-2 (line-start anchor),
    # #05-3 (dynamic divider from old-rule header + leak check on BOTH table and bbox routes),
    # #05-5 (real block page_no), & R4-1 (standalone replacement data tables emitted as kind="table")
    amendment_route = ""
    if domain == "nhia" and is_amendment:
        ordered_events = []  # list of (ev_kind, orig_pg, payload) where ev_kind in ("prose", "table")
        seen_cmp = False
        for d_obj, pmap, was_ocr in doc_runs:
            cmp_table_ids = set()
            cont_cmp_table_ids = set()
            for tbl in getattr(d_obj, "tables", []):
                df_chk = tbl.export_to_dataframe(doc=d_obj)
                if df_chk is None or df_chk.shape[1] < 2:
                    continue
                hdr_join = "".join(re.sub(r"\s+", "", str(c)) for c in df_chk.columns)
                first_vals = []
                for r_i, (_, r_obj) in enumerate(df_chk.iterrows()):
                    if r_i >= 2:
                        break
                    for c_i in range(len(df_chk.columns)):
                        first_vals.append(re.sub(r"\s+", "", str(r_obj.iloc[c_i])))
                first_rows = "".join(first_vals)
                if NEW_HDR in hdr_join or OLD_HDR in hdr_join or NEW_HDR in first_rows or OLD_HDR in first_rows:
                    cmp_table_ids.add(id(tbl))
                    seen_cmp = True
                elif df_chk.shape[1] == 2:
                    if seen_cmp:
                        # Continuation of an earlier 2-column comparison table without repeated headers:
                        # keep ONLY Column 0 (never index repealed Column 1 or emit kind="table"!).
                        cmp_table_ids.add(id(tbl))
                        cont_cmp_table_ids.add(id(tbl))
                    else:
                        orig_pg_amb = pmap.get(int(tbl.prov[0].page_no), 1) if getattr(tbl, "prov", None) else 1
                        raise RuntimeError(
                            f"Ambiguous 2-column table without comparison headers on p.{orig_pg_amb} of '{fname}'. "
                            "Failing closed to prevent repealed-column leakage."
                        )

            seen_tbl_ids = set()

            def _emit_amend_table(tbl_obj):
                seen_tbl_ids.add(id(tbl_obj))
                orig_pg = pmap.get(int(tbl_obj.prov[0].page_no), 1) if getattr(tbl_obj, "prov", None) else 1
                if id(tbl_obj) in cmp_table_ids:
                    df = tbl_obj.export_to_dataframe(doc=d_obj)
                    col0_raw = str(df.columns[0]).strip()
                    if was_ocr:
                        col0_raw = strip_cjk_ocr_spaces(col0_raw)
                    col0_hdr = re.sub(r"\s+", "", col0_raw)
                    if OLD_HDR in col0_hdr:
                        raise RuntimeError(
                            f"Old-column header '{OLD_HDR}' detected in Column 0 on p.{orig_pg} of '{fname}'."
                        )
                    if (
                        id(tbl_obj) in cont_cmp_table_ids
                        and col0_raw
                        and NEW_HDR not in col0_hdr
                        and not col0_raw.startswith("Unnamed:")
                        and not col0_raw.isdigit()
                    ):
                        ordered_events.append(("prose", orig_pg, col0_raw))
                    for v in df.iloc[:, 0].tolist():
                        sv = str(v).strip()
                        if was_ocr:
                            sv = strip_cjk_ocr_spaces(sv)
                        if not sv:
                            continue
                        if OLD_HDR in re.sub(r"\s+", "", sv):
                            raise RuntimeError(
                                f"Old-column text leaked into Column 0 cell on p.{orig_pg} of '{fname}'."
                            )
                        ordered_events.append(("prose", orig_pg, sv))
                else:
                    md_tbl = tbl_obj.export_to_markdown(doc=d_obj)
                    if was_ocr:
                        md_tbl = strip_cjk_ocr_spaces(md_tbl)
                    if OLD_HDR in re.sub(r"\s+", "", md_tbl):
                        raise RuntimeError(
                            f"Old-column text leaked into replacement table on p.{orig_pg} of '{fname}'."
                        )
                    ordered_events.append(("table", orig_pg, md_tbl))

            if cmp_table_ids:
                amendment_route = "table"
                for item, _lvl in d_obj.iterate_items():
                    label = getattr(item, "label", "")
                    if str(label).lower().endswith("table") or item.__class__.__name__ == "TableItem":
                        _emit_amend_table(item)
                for tbl in getattr(d_obj, "tables", []):
                    if id(tbl) not in seen_tbl_ids:
                        _emit_amend_table(tbl)
            else:
                amendment_route = "header_bbox"
                # Dynamic per-page divider from OLD_HDR bbox.l (Bug #05-3 fix!)
                page_div = {}
                for item, _lvl in d_obj.iterate_items():
                    label = getattr(item, "label", "")
                    if str(label).lower().endswith("table") or item.__class__.__name__ == "TableItem":
                        continue
                    txt = (getattr(item, "text", "") or "").strip()
                    prov = getattr(item, "prov", None)
                    if not txt or not prov:
                        continue
                    pno = int(prov[0].page_no)
                    if OLD_HDR in re.sub(r"\s+", "", txt):
                        page_div[pno] = float(prov[0].bbox.l) - 4.0
                for item, _lvl in d_obj.iterate_items():
                    label = getattr(item, "label", "")
                    if str(label).lower().endswith("table") or item.__class__.__name__ == "TableItem":
                        _emit_amend_table(item)
                        continue
                    txt = (getattr(item, "text", "") or "").strip()
                    prov = getattr(item, "prov", None)
                    if not txt or not prov:
                        continue
                    if was_ocr:
                        txt = strip_cjk_ocr_spaces(txt)
                    pno = int(prov[0].page_no)
                    pg_w = d_obj.pages[pno].size.width if pno in d_obj.pages else 595.0
                    div_x = page_div.get(pno, pg_w * 0.48)
                    bbox_l = float(prov[0].bbox.l)
                    bbox_r = float(getattr(prov[0].bbox, "r", bbox_l))
                    # Reject right-column blocks; log left-to-right cross-column spans explicitly
                    if bbox_l >= div_x:
                        continue
                    if bbox_r > div_x + 12.0:
                        print(f"[SKIP-SPAN] p.{pno} x=[{bbox_l:.1f}..{bbox_r:.1f}] div={div_x:.1f} len={len(txt)}")
                        continue
                    if OLD_HDR in re.sub(r"\s+", "", txt):
                        raise RuntimeError(
                            f"Old-column header leaked past dynamic divider (x={div_x:.1f}) on p.{pno} of '{fname}'."
                        )
                    ordered_events.append(("prose", pmap.get(pno, 1), txt))
                for tbl in getattr(d_obj, "tables", []):
                    if id(tbl) not in seen_tbl_ids:
                        _emit_amend_table(tbl)

        # Split active column by EVERY line-anchored clause header (multi-clause safe!)
        # and bind any standalone replacement data tables to their preceding clause as kind="table".
        clause_groups = {}  # (clause_id, page_no) -> [lines]
        amend_tables = []   # list of (clause_id, page_no, md_tbl)
        cur_cid = None
        for ev_kind, pg_no, payload in ordered_events:
            if ev_kind == "table":
                if cur_cid:
                    amend_tables.append((cur_cid, pg_no, payload))
                continue
            for ln in payload.splitlines():
                ln_s = ln.strip()
                if not ln_s:
                    continue
                mc = CLAUSE_RE.match(ln_s)
                if mc:
                    cur_cid = mc.group(1)
                    if cur_cid not in supersede_clauses:
                        supersede_clauses.append(cur_cid)
                if cur_cid:
                    clause_groups.setdefault((cur_cid, pg_no), []).append(ln_s)
        if not supersede_clauses:
            raise RuntimeError(
                f"No valid line-start NHIA clause header matched in amendment '{fname}'."
            )
        for (cid, pg_no), glines in clause_groups.items():
            joined = "\n".join(glines)
            if OLD_HDR in re.sub(r"\s+", "", joined):
                raise RuntimeError(f"Old-column text leaked into clause {cid} on p.{pg_no}.")
            add_chunks(
                joined,
                pg_no,
                "\u4fee\u8a02\u5f8c\u73fe\u884c\u6709\u6548\u898f\u5b9a(\u5df2\u6392\u9664\u539f\u898f\u5b9a\u6b04)",
                cid,
                effective_date,
                kind="nhia_amendment",
            )
        for t_idx, (cid, pg_no, md_tbl) in enumerate(amend_tables, 1):
            add_chunks(
                md_tbl,
                pg_no,
                f"\u4fee\u8a02\u9644\u8868#{t_idx}(TableFormer)",
                cid,
                effective_date,
                kind="table",
            )
        print(
            f"[NHIA-AMEND] Clauses={supersede_clauses} effective={effective_date} "
            f"chunks={len(chunks)} tables={len(amend_tables)}"
        )

    # 2. Domain Profile: NHIA Price Table (Bug #05-6: per-row effective date, reject undated rows!)
    elif domain == "nhia" and is_price_table:
        for d_obj, pmap, was_ocr in doc_runs:
            for t_idx, tbl in enumerate(d_obj.tables):
                orig_pg = pmap.get(int(tbl.prov[0].page_no), 1) if tbl.prov else 1
                df = tbl.export_to_dataframe(doc=d_obj)
                cols = [str(c).strip() for c in df.columns]
                for _, row in df.iterrows():
                    vals = [f"{cols[i]}: {str(row.iloc[i]).strip()}" for i in range(len(cols)) if str(row.iloc[i]).strip()]
                    row_txt = " | ".join(vals)
                    if was_ocr:
                        row_txt = strip_cjk_ocr_spaces(row_txt)
                    m_code = re.search(r"([A-Z]{2}\d{8})", row_txt)
                    if not m_code:
                        continue
                    cid = m_code.group(1)
                    row_eff = parse_roc_date(row_txt) or effective_date
                    if not row_eff:
                        raise ValueError(f"NHIA price row {cid} in '{fname}' has no effective date.")
                    if cid not in supersede_clauses:
                        supersede_clauses.append(cid)
                    add_chunks(
                        row_txt,
                        orig_pg,
                        "\u5065\u4fdd\u85e5\u54c1\u652f\u4ed8\u50f9\u683c\u7570\u52d5\u660e\u7d30",
                        cid,
                        row_eff,
                        kind="nhia_price_row",
                    )

    # 3. General FSC Annual Report / NHIA Baseline Chapter
    else:
        t_counter = 0
        cur_clause = "GENERAL"
        cur_sec = "\u672c\u6587"
        for d_obj, pmap, was_ocr in doc_runs:
            page_buf = {}
            page_clause = {}
            seen_tables = set()

            def emit_table(tbl_obj, owning_clause):
                nonlocal t_counter
                t_counter += 1
                seen_tables.add(id(tbl_obj))
                orig_pg = pmap.get(int(tbl_obj.prov[0].page_no), 1) if getattr(tbl_obj, "prov", None) else 1
                md_tbl = tbl_obj.export_to_markdown(doc=d_obj)
                if was_ocr:
                    md_tbl = strip_cjk_ocr_spaces(md_tbl)
                sec = f"\u8868\u683c#{t_counter}(TableFormer)"
                if domain == "fsc":
                    sec += " \u55ae\u4f4d:\u65b0\u53f0\u5e63\u4edf\u5143(\u82e5\u672a\u53e6\u8a3b)"
                if domain == "nhia":
                    cid = owning_clause
                    if cid != "GENERAL" and cid not in supersede_clauses:
                        supersede_clauses.append(cid)
                else:
                    cid = f"{company}-T{t_counter}"
                add_chunks(md_tbl, orig_pg, sec, cid, effective_date, kind="table")

            # Walk Docling items in reading order so every NHIA table binds to the immediately
            # preceding clause AND carries across continuation pages (e.g. p.51-53 PD-L1 tables)!
            # Match ONLY real tables (never PictureItem, which also exposes export_to_markdown).
            for item, _lvl in d_obj.iterate_items():
                label = getattr(item, "label", "")
                if str(label).lower().endswith("table") or item.__class__.__name__ == "TableItem":
                    emit_table(item, cur_clause)
                    continue
                txt = (getattr(item, "text", "") or "").strip()
                if not txt:
                    continue
                if was_ocr:
                    txt = strip_cjk_ocr_spaces(txt)
                orig_pg = pmap.get(int(item.prov[0].page_no), 1) if getattr(item, "prov", None) else 1
                if domain == "nhia":
                    mc = CLAUSE_RE.match(txt)
                    if mc:
                        cur_clause = mc.group(1)
                        cur_sec = txt[:48]
                        if cur_clause not in supersede_clauses:
                            supersede_clauses.append(cur_clause)
                elif "section_header" in str(label).lower() or "title" in str(label).lower():
                    cur_sec = txt[:48]
                page_clause[orig_pg] = cur_clause
                key = (orig_pg, cur_clause, cur_sec, was_ocr)
                page_buf.setdefault(key, []).append(txt)

            # Fallback for any table object present in d_obj.tables but not yielded by iterate_items()
            for tbl in d_obj.tables:
                if id(tbl) in seen_tables:
                    continue
                orig_pg = pmap.get(int(tbl.prov[0].page_no), 1) if getattr(tbl, "prov", None) else 1
                # Carry last seen clause from current or prior pages (never drop to GENERAL mid-chapter!)
                prior_pgs = [p for p in page_clause if p <= orig_pg]
                fallback_clause = page_clause[max(prior_pgs)] if prior_pgs else cur_clause
                emit_table(tbl, fallback_clause)

            for (pg, cid, sec, item_was_ocr), lines in page_buf.items():
                add_chunks(
                    "\n".join(lines),
                    pg,
                    sec,
                    cid,
                    effective_date,
                    kind="ocr_text" if item_was_ocr else "prose",
                )

    with open(chunks_artifact.path, "w", encoding="utf-8") as f:
        json.dump(chunks, f, ensure_ascii=False)

    stats = {
        **meta,
        "docling_elapsed_sec": elapsed,
        "pages_per_sec": pages_per_sec,
        "tables_extracted": tables_total,
        "chunks_generated": len(chunks),
        "supersede_clauses": supersede_clauses,
        "is_amendment": is_amendment,
        "amendment_route": amendment_route,
        "effective_date": effective_date,
        "effective_date_int": roc_date_to_int(effective_date),
        "docling_chars": len(full_md),
    }
    with open(stats_json.path, "w", encoding="utf-8") as f:
        json.dump(stats, f, ensure_ascii=False, indent=2)
    print(
        f"[DOCLING] {fname} | {elapsed}s ({pages_per_sec} p/s) | "
        f"tables={tables_total} | chunks={len(chunks)} | eff={effective_date}"
    )


@dsl.component(base_image=WORKER_IMG)
def embed_milvus_delta_upsert(
    chunks_artifact: Input[Dataset],
    stats_json: Input[Dataset],
    collection_name: str,
    as_of_roc_int: int,
    upsert_summary: Output[Dataset],
):
    import datetime, json, os, time
    from pymilvus import DataType, Function, FunctionType, MilvusClient
    from sentence_transformers import SentenceTransformer

    chunks = json.load(open(chunks_artifact.path, encoding="utf-8"))
    stats = json.load(open(stats_json.path, encoding="utf-8"))
    # Use Asia/Taipei (UTC+8) fixed offset so midnight cutovers in Taiwan never lag behind UTC!
    taipei_tz = datetime.timezone(datetime.timedelta(hours=8))
    now = datetime.datetime.now(taipei_tz)
    eff_today_roc = as_of_roc_int if as_of_roc_int > 0 else ((now.year - 1911) * 10000 + now.month * 100 + now.day)
    uri = os.environ.get("MILVUS_URI", "http://milvus.sr-a3-rag-zhtw.svc.cluster.local:19530")
    client = MilvusClient(uri=uri)

    # Milvus 2.5 Native Hybrid Collection (Granite 768-dim Dense + Unicode ICU BM25 + INT64 effective_date_int)
    if not client.has_collection(collection_name):
        schema = client.create_schema(auto_id=True, enable_dynamic_field=False)
        schema.add_field("id", DataType.INT64, is_primary=True)
        schema.add_field(
            "text",
            DataType.VARCHAR,
            max_length=8192,
            enable_analyzer=True,
            analyzer_params={"tokenizer": "icu", "filter": ["lowercase", "removepunct"]},
            enable_match=True,
        )
        schema.add_field("dense_vec", DataType.FLOAT_VECTOR, dim=768)
        schema.add_field("sparse_bm25", DataType.SPARSE_FLOAT_VECTOR)
        schema.add_field("domain", DataType.VARCHAR, max_length=32)
        schema.add_field("company_code", DataType.VARCHAR, max_length=32)
        schema.add_field("clause_id", DataType.VARCHAR, max_length=64)
        schema.add_field("fiscal_year", DataType.VARCHAR, max_length=16)
        schema.add_field("effective_date", DataType.VARCHAR, max_length=32)
        schema.add_field("effective_date_int", DataType.INT64)
        schema.add_field("ingested_at_ts", DataType.INT64)
        schema.add_field("doc_hash", DataType.VARCHAR, max_length=32)
        schema.add_field("source_file", DataType.VARCHAR, max_length=128)
        schema.add_field("page_num", DataType.INT64)
        schema.add_field("chunk_kind", DataType.VARCHAR, max_length=32)
        schema.add_field("status", DataType.VARCHAR, max_length=16)
        schema.add_function(
            Function(
                name="text_bm25_icu",
                input_field_names=["text"],
                output_field_names=["sparse_bm25"],
                function_type=FunctionType.BM25,
            )
        )
        idx = client.prepare_index_params()
        idx.add_index(field_name="dense_vec", index_type="HNSW", metric_type="COSINE", params={"M": 16, "efConstruction": 128})
        idx.add_index(field_name="sparse_bm25", index_type="SPARSE_INVERTED_INDEX", metric_type="BM25")
        client.create_collection(collection_name=collection_name, schema=schema, index_params=idx)
        print(f"[MILVUS] Created collection '{collection_name}' with ICU BM25 + HNSW + effective_date_int")

    client.load_collection(collection_name)

    # Detect whether the live collection includes ingested_at_ts (new collections have it;
    # older live collections stay compatible via the already-superseded doc_hash guard below).
    has_ts = False
    if hasattr(client, "describe_collection"):
        try:
            col_desc = client.describe_collection(collection_name)
            has_ts = any(f.get("name") == "ingested_at_ts" for f in col_desc.get("fields", []))
        except Exception:
            has_ts = False
    incoming_ts = int(stats.get("source_ts") or time.time())
    out_fields = [
        "id", "text", "dense_vec", "domain", "company_code", "clause_id",
        "fiscal_year", "effective_date", "effective_date_int",
        "doc_hash", "source_file", "page_num", "chunk_kind", "status",
    ] + (["ingested_at_ts"] if has_ts else [])

    # Step 1 (Revival & Same-Date/Restated Order Guard - table-aware):
    # Never let an older effective date, older upload timestamp, or previously superseded doc_hash
    # reactivate and overwrite a newer active version. Keep an untouched baseline table active if
    # only a prose-only amendment (chunk_kind == "nhia_amendment") arrived for that clause.
    newer_clause_dates = {}
    newer_table_dates = {}
    blocked_cids = set()
    blocked_table_cids = set()
    blocked_fsc = False
    if stats["domain_profile"] == "nhia":
        cids_in_doc = sorted({c["clause_id"] for c in chunks if c["clause_id"] != "GENERAL"})
        for cid in cids_in_doc:
            filt = f'domain == "nhia" and clause_id == "{cid}" and status == "active"'
            cur_rows = client.query(
                collection_name=collection_name,
                filter=filt,
                output_fields=["effective_date_int", "doc_hash", "chunk_kind"] + (["ingested_at_ts"] if has_ts else []),
                limit=200,
            )
            other_active = [r for r in cur_rows if r.get("doc_hash") != stats["doc_hash"]]
            max_other = max((int(r.get("effective_date_int", 0)) for r in other_active), default=0)
            if max_other > 0:
                newer_clause_dates[cid] = max_other
            other_tbl_or_full = [r for r in other_active if r.get("chunk_kind") != "nhia_amendment"]
            max_other_tbl = max((int(r.get("effective_date_int", 0)) for r in other_tbl_or_full), default=0)
            if max_other_tbl > 0:
                newer_table_dates[cid] = max_other_tbl
            c_eff_cid = max((int(c.get("effective_date_int", 0)) for c in chunks if c["clause_id"] == cid), default=0)
            same_day_other = [r for r in other_active if int(r.get("effective_date_int", 0)) == c_eff_cid]
            if same_day_other:
                if has_ts and max(int(r.get("ingested_at_ts", 0)) for r in same_day_other) > incoming_ts:
                    blocked_cids.add(cid)
                    if any(r.get("chunk_kind") != "nhia_amendment" and int(r.get("ingested_at_ts", 0)) > incoming_ts for r in same_day_other):
                        blocked_table_cids.add(cid)
                else:
                    prior_self_sup = client.query(
                        collection_name=collection_name,
                        filter=f'domain == "nhia" and clause_id == "{cid}" and doc_hash == "{stats["doc_hash"]}" and status == "superseded"',
                        output_fields=["id", "chunk_kind"],
                        limit=20,
                    )
                    if prior_self_sup:
                        blocked_cids.add(cid)
                        if any(r.get("chunk_kind") == "table" for r in prior_self_sup):
                            blocked_table_cids.add(cid)
    elif stats["domain_profile"] == "fsc" and stats.get("source_file") and chunks:
        comp = chunks[0].get("company_code", "")
        src_f = stats["source_file"]
        cur_fsc = client.query(
            collection_name=collection_name,
            filter=f'domain == "fsc" and company_code == "{comp}" and source_file == "{src_f}" and status == "active"',
            output_fields=["doc_hash"] + (["ingested_at_ts"] if has_ts else []),
            limit=200,
        )
        other_fsc = [r for r in cur_fsc if r.get("doc_hash") != stats["doc_hash"]]
        if other_fsc:
            if has_ts and max(int(r.get("ingested_at_ts", 0)) for r in other_fsc) > incoming_ts:
                blocked_fsc = True
            else:
                prior_fsc_sup = client.query(
                    collection_name=collection_name,
                    filter=f'domain == "fsc" and company_code == "{comp}" and source_file == "{src_f}" and doc_hash == "{stats["doc_hash"]}" and status == "superseded"',
                    output_fields=["id"],
                    limit=1,
                )
                if prior_fsc_sup:
                    blocked_fsc = True

    revival_blocked = 0
    scheduled_chunks = 0
    for c in chunks:
        cid = c["clause_id"]
        c_eff = int(c.get("effective_date_int", 0))
        is_tbl = c.get("chunk_kind") == "table"
        max_newer = newer_table_dates.get(cid, 0) if is_tbl else newer_clause_dates.get(cid, 0)
        is_blocked_cid = (cid in blocked_table_cids) if is_tbl else (cid in blocked_cids)
        if (max_newer > 0 and c_eff < max_newer) or is_blocked_cid or blocked_fsc:
            c["status"] = "superseded"
            revival_blocked += 1
        elif stats["domain_profile"] == "nhia" and c_eff > eff_today_roc:
            # Future-dated rule (e.g., 116/01/01 ingested in Dec 115): stage as 'scheduled'
            # so currently-in-force rules are NEVER retired early!
            c["status"] = "scheduled"
            scheduled_chunks += 1

    # Step 2 (Bug #04-4 Insert-Before-Delete): Embed and INSERT new rows FIRST before retiring any old rows!
    t0 = time.time()
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["OMP_NUM_THREADS"] = "4"
    model = SentenceTransformer("ibm-granite/granite-embedding-278m-multilingual", device="cpu").float()
    model.max_seq_length = 384
    texts = [c["text"] for c in chunks]
    vecs = model.encode(texts, batch_size=32, normalize_embeddings=True).tolist() if texts else []
    embed_sec = round(time.time() - t0, 2)

    # Step 2 (Insert-Before-Delete Window A): Embed & INSERT new rows FIRST, then delete old doc_hash IDs!
    # Milvus auto_id assigns fresh PKs so old active rows stay visible until insert+flush succeeds.
    existing_same = client.query(
        collection_name=collection_name,
        filter=f'doc_hash == "{stats["doc_hash"]}"',
        output_fields=["id"],
        limit=16000,
    )
    old_same_ids = [r["id"] for r in existing_same]

    rows = []
    for c, v in zip(chunks, vecs):
        row = dict(c)
        row["dense_vec"] = v
        if has_ts:
            row["ingested_at_ts"] = incoming_ts
        rows.append(row)
    for i in range(0, len(rows), 100):
        client.insert(collection_name=collection_name, data=rows[i : i + 100])
    if rows:
        client.flush(collection_name=collection_name)

    if old_same_ids:
        client.delete(collection_name=collection_name, ids=old_same_ids)
        client.flush(collection_name=collection_name)
        print(f"[IDEMPOTENT] Replaced {len(old_same_ids)} prior chunks for doc_hash={stats['doc_hash']} (insert-before-delete)")

    # Step 3 (Insert-Before-Delete Window B + Repeat Amendment Idempotency + Full-Chapter/Price/Table Retirement):
    # Insert superseded audit copies FIRST, then delete old active rows.
    # For prose-only amendments, keep untouched clause tables active and log [TABLE-REVIEW-FLAG].
    superseded = 0
    clause_eff_map = {}
    incoming_kinds_by_clause = {}
    for c in chunks:
        cid_c = c.get("clause_id", "")
        c_eff_i = int(c.get("effective_date_int", 0))
        if cid_c and c_eff_i > clause_eff_map.get(cid_c, 0):
            clause_eff_map[cid_c] = c_eff_i
        if cid_c:
            incoming_kinds_by_clause.setdefault(cid_c, set()).add(c.get("chunk_kind", "prose"))

    for cid in stats.get("supersede_clauses", []):
        if cid in blocked_cids:
            print(f"[REVIVAL-BLOCKED] Clause {cid} kept newer active version (same-date/order guard).")
            continue
        new_eff_int = clause_eff_map.get(cid, int(stats.get("effective_date_int", 0)))
        if new_eff_int > eff_today_roc:
            continue
        filt = (
            f'domain == "{stats["domain_profile"]}" and clause_id == "{cid}" '
            f'and status == "active" and doc_hash != "{stats["doc_hash"]}"'
        )
        old_rows = client.query(
            collection_name=collection_name,
            filter=filt,
            output_fields=out_fields,
            limit=1000,
        )
        eligible = []
        for r in old_rows:
            r_eff = int(r.get("effective_date_int", 0))
            if r_eff < new_eff_int:
                eligible.append(r)
            elif r_eff == new_eff_int:
                if not has_ts or int(r.get("ingested_at_ts", 0)) <= incoming_ts:
                    eligible.append(r)

        inc_kinds = incoming_kinds_by_clause.get(cid, set())
        if stats.get("is_amendment") and "table" not in inc_kinds:
            kept_tables = [r for r in eligible if r.get("chunk_kind") == "table"]
            to_retire = [r for r in eligible if r.get("chunk_kind") != "table"]
            if kept_tables:
                print(
                    f"[TABLE-REVIEW-FLAG] Clause {cid} kept {len(kept_tables)} untouched active table "
                    "chunk(s) during prose-only amendment - flag for clinical review."
                )
        else:
            to_retire = eligible

        sup_filt = (
            f'domain == "{stats["domain_profile"]}" and clause_id == "{cid}" '
            f'and status == "superseded" and doc_hash != "{stats["doc_hash"]}"'
        )
        prior_sup = client.query(
            collection_name=collection_name,
            filter=sup_filt,
            output_fields=["doc_hash", "page_num", "text", "effective_date_int"],
            limit=1000,
        )
        older_sup = [r for r in prior_sup if int(r.get("effective_date_int", 0)) <= new_eff_int]

        if not to_retire:
            if stats.get("is_amendment"):
                if older_sup:
                    print(
                        f"[IDEMPOTENT-AMEND] Clause {cid} already superseded "
                        f"({len(older_sup)} prior archived chunks); repeat delivery succeeded."
                    )
                else:
                    raise RuntimeError(
                        f"Amendment '{stats['source_file']}' targeted clause_id='{cid}' (eff={new_eff_int}) "
                        "and found 0 prior active or superseded rows. Failing closed on regex mismatch."
                    )
            continue

        existing_sup_keys = {
            (r.get("doc_hash"), int(r.get("page_num", 0)), r.get("text", ""))
            for r in older_sup
        }
        updated = []
        retire_ids = []
        for r in to_retire:
            retire_ids.append(r["id"])
            key = (r.get("doc_hash"), int(r.get("page_num", 0)), r.get("text", ""))
            if key not in existing_sup_keys:
                copy_row = dict(r)
                copy_row.pop("id", None)
                copy_row["status"] = "superseded"
                updated.append(copy_row)
        if updated:
            client.insert(collection_name=collection_name, data=updated)
            client.flush(collection_name=collection_name)
        client.delete(collection_name=collection_name, ids=retire_ids)
        client.flush(collection_name=collection_name)
        superseded += len(retire_ids)
        print(
            f"[DELTA] Soft-superseded {len(retire_ids)} older/same-date chunks for clause_id={cid} "
            f"(inserted {len(updated)} new archive rows before deleting active IDs)"
        )

    # Step 3b (Restated FSC Annual Report Replacement, Insert-Before-Delete + Upload-Order Guard):
    # Re-uploading a newer revised FSC filing at the same source_file (different doc_hash)
    # archives the prior draft as 'superseded' without disturbing sibling filings (e.g. CPA scan).
    if stats["domain_profile"] == "fsc" and stats.get("source_file") and rows and not blocked_fsc:
        comp = chunks[0].get("company_code", "")
        src_f = stats["source_file"]
        fsc_filt = (
            f'domain == "fsc" and company_code == "{comp}" and source_file == "{src_f}" '
            f'and status == "active" and doc_hash != "{stats["doc_hash"]}"'
        )
        old_fsc = client.query(
            collection_name=collection_name,
            filter=fsc_filt,
            output_fields=out_fields,
            limit=4000,
        )
        if has_ts:
            old_fsc = [r for r in old_fsc if int(r.get("ingested_at_ts", 0)) <= incoming_ts]
        if old_fsc:
            sup_fsc = client.query(
                collection_name=collection_name,
                filter=(
                    f'domain == "fsc" and company_code == "{comp}" and source_file == "{src_f}" '
                    f'and status == "superseded" and doc_hash != "{stats["doc_hash"]}"'
                ),
                output_fields=["doc_hash", "page_num", "text"],
                limit=4000,
            )
            seen_fsc = {(r.get("doc_hash"), int(r.get("page_num", 0)), r.get("text", "")) for r in sup_fsc}
            fsc_arch, fsc_ids = [], []
            for r in old_fsc:
                fsc_ids.append(r["id"])
                k = (r.get("doc_hash"), int(r.get("page_num", 0)), r.get("text", ""))
                if k not in seen_fsc:
                    cr = dict(r)
                    cr.pop("id", None)
                    cr["status"] = "superseded"
                    fsc_arch.append(cr)
            for i in range(0, len(fsc_arch), 100):
                client.insert(collection_name=collection_name, data=fsc_arch[i : i + 100])
            if fsc_arch:
                client.flush(collection_name=collection_name)
            client.delete(collection_name=collection_name, ids=fsc_ids)
            client.flush(collection_name=collection_name)
            superseded += len(fsc_ids)
            print(f"[FSC-REVISED] Soft-superseded {len(fsc_ids)} prior draft chunks for {src_f}")
    elif blocked_fsc:
        print(f"[REVIVAL-BLOCKED] FSC {stats.get('source_file')} kept newer active version (upload-order guard).")

    if scheduled_chunks > 0:
        print(
            f"[STAGED] Future chunks eff > as_of={eff_today_roc}: "
            f"staged {scheduled_chunks} chunks as 'scheduled'; active prior rules untouched."
        )

    summary = {
        **stats,
        "collection_name": collection_name,
        "as_of_roc_int": eff_today_roc,
        "inserted_chunks": len(rows),
        "scheduled_chunks": scheduled_chunks,
        "superseded_chunks": superseded,
        "revival_blocked_chunks": revival_blocked,
        "embed_elapsed_sec": embed_sec,
    }
    with open(upsert_summary.path, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print(
        f"[UPSERT] Inserted={len(rows)} | Superseded={superseded} | "
        f"RevivalBlocked={revival_blocked} | Embed={embed_sec}s"
    )


@dsl.component(base_image=WORKER_IMG)
def verify_milvus_log_mlflow(
    upsert_summary: Input[Dataset],
    metrics: Output[Metrics],
):
    import json, os, mlflow
    from pymilvus import MilvusClient

    s = json.load(open(upsert_summary.path, encoding="utf-8"))
    uri = os.environ.get("MILVUS_URI", "http://milvus.sr-a3-rag-zhtw.svc.cluster.local:19530")
    col = s["collection_name"]
    client = MilvusClient(uri=uri)
    client.load_collection(col)
    active = len(client.query(col, filter='status == "active"', output_fields=["id"], limit=16000))
    sup = len(client.query(col, filter='status == "superseded"', output_fields=["id"], limit=16000))
    mine = len(client.query(col, filter=f'doc_hash == "{s["doc_hash"]}"', output_fields=["id"], limit=16000))

    metrics.log_metric("pages", float(s["n_pages"]))
    metrics.log_metric("pages_per_sec", float(s["pages_per_sec"]))
    metrics.log_metric("docling_elapsed_sec", float(s["docling_elapsed_sec"]))
    metrics.log_metric("inserted_chunks", float(s["inserted_chunks"]))
    metrics.log_metric("superseded_chunks", float(s["superseded_chunks"]))
    metrics.log_metric("revival_blocked_chunks", float(s.get("revival_blocked_chunks", 0)))
    metrics.log_metric("milvus_total_active", float(active))
    metrics.log_metric("milvus_total_superseded", float(sup))
    print(
        f"[VERIFY-MILVUS] collection={col} | this_doc={mine} | "
        f"total_active={active} | total_superseded={sup}"
    )

    try:
        tok = open("/var/run/secrets/kubernetes.io/serviceaccount/token").read().strip()
        os.environ["MLFLOW_TRACKING_TOKEN"] = tok
        os.environ["REQUESTS_CA_BUNDLE"] = "/var/run/secrets/kubernetes.io/serviceaccount/service-ca.crt"
        os.environ["MLFLOW_WORKSPACE"] = "sr-a3-rag-zhtw"
        mlflow.set_tracking_uri(
            os.environ.get("MLFLOW_TRACKING_URI", "https://mlflow.redhat-ods-applications.svc.cluster.local:8443/mlflow")
        )
        mlflow.set_experiment("lab-a3-ingestion-pipeline")
        with mlflow.start_run(run_name=f"ingest-{s['domain_profile']}-{s['source_file'][:28]}"):
            mlflow.log_params({
                "source_file": s["source_file"],
                "domain_profile": s["domain_profile"],
                "company_code": s["company_code"],
                "doc_hash": s["doc_hash"],
                "needs_ocr": str(s["needs_ocr"]),
                "effective_date": s["effective_date"],
            })
            mlflow.log_metrics({
                "pages": s["n_pages"],
                "pages_per_sec": s["pages_per_sec"],
                "docling_elapsed_sec": s["docling_elapsed_sec"],
                "embed_elapsed_sec": s["embed_elapsed_sec"],
                "tables_extracted": s["tables_extracted"],
                "inserted_chunks": s["inserted_chunks"],
                "superseded_chunks": s["superseded_chunks"],
                "revival_blocked_chunks": s.get("revival_blocked_chunks", 0),
                "milvus_total_active": active,
                "milvus_total_superseded": sup,
            })
        print("[MLFLOW] Logged ingestion run to experiment 'lab-a3-ingestion-pipeline'")
    except Exception as exc:
        print(f"[MLFLOW-WARN] Non-fatal MLflow log error: {exc}")


@dsl.pipeline(
    name="sovereign-zhtw-rag-ingest",
    description="Parameterized Sovereign zh-TW RAG Ingestion (FSC + NHIA -> UBI 9 Docling -> Milvus 2.5 ICU -> MLflow 3.14)",
)
def sovereign_rag_pipeline(
    s3_bucket: str = "s3-a3-rag-docs",
    s3_key: str = "fsc/tsmc-2330-2025-annual.pdf",
    domain_profile: str = "fsc",
    collection_name: str = "taiwan_sovereign_rag",
    as_of_roc_int: int = 0,
):
    t1 = download_and_triage(
        s3_bucket=s3_bucket,
        s3_key=s3_key,
        domain_profile=domain_profile,
    )
    t1.set_cpu_request("25m").set_memory_request("256Mi")

    t2 = docling_parse_normalize(
        pdf_artifact=t1.outputs["pdf_artifact"],
        triage_json=t1.outputs["triage_json"],
    )
    t2.set_cpu_request("50m").set_cpu_limit("4").set_memory_request("1Gi").set_memory_limit("6Gi")

    t3 = embed_milvus_delta_upsert(
        chunks_artifact=t2.outputs["chunks_artifact"],
        stats_json=t2.outputs["stats_json"],
        collection_name=collection_name,
        as_of_roc_int=as_of_roc_int,
    )
    t3.set_cpu_request("50m").set_cpu_limit("4").set_memory_request("1Gi").set_memory_limit("4Gi")

    t4 = verify_milvus_log_mlflow(
        upsert_summary=t3.outputs["upsert_summary"],
    )
    t4.set_cpu_request("25m").set_memory_request("256Mi")


def upload_to_dspa(yaml_path: str):
    import time, requests

    dspa = os.environ["KFP_ENDPOINT"].rstrip("/")
    tok = open("/var/run/secrets/kubernetes.io/serviceaccount/token").read().strip()
    ca = "/var/run/secrets/kubernetes.io/serviceaccount/service-ca.crt"
    hdr = {"Authorization": f"Bearer {tok}"}

    r = requests.get(f"{dspa}/apis/v2beta1/pipelines?page_size=50", headers=hdr, verify=ca, timeout=30)
    r.raise_for_status()
    pipes = r.json().get("pipelines", [])
    existing = next((p for p in pipes if p.get("display_name") == "sovereign-zhtw-rag-ingest"), None)
    if existing:
        pid = existing["pipeline_id"]
        with open(yaml_path, "rb") as f:
            ur = requests.post(
                f"{dspa}/apis/v2beta1/pipelines/upload_version",
                params={"pipelineid": pid, "name": f"v3-hardened-{int(time.time())}"},
                files={"uploadfile": ("sovereign-zhtw-rag-ingest.yaml", f, "application/x-yaml")},
                headers=hdr,
                verify=ca,
                timeout=30,
            )
        ur.raise_for_status()
        print(f"[DSPA] Uploaded new version for pipeline_id={pid}: HTTP {ur.status_code}")
    else:
        with open(yaml_path, "rb") as f:
            ur = requests.post(
                f"{dspa}/apis/v2beta1/pipelines/upload",
                params={"name": "sovereign-zhtw-rag-ingest"},
                files={"uploadfile": ("sovereign-zhtw-rag-ingest.yaml", f, "application/x-yaml")},
                headers=hdr,
                verify=ca,
                timeout=30,
            )
        ur.raise_for_status()
        print(f"[DSPA] Uploaded pipeline 'sovereign-zhtw-rag-ingest': id={ur.json().get('pipeline_id')}")


if __name__ == "__main__":
    out_yaml = "/tmp/work/sovereign-zhtw-rag-ingest.yaml"
    compiler.Compiler().compile(sovereign_rag_pipeline, out_yaml)
    print(f"[COMPILE] Compiled KFP v2 YAML -> {out_yaml}")
    upload_to_dspa(out_yaml)
