#!/usr/bin/env python3
"""Lab A3 — Reproducible Adversarial Test Suite for Ingestion Control Plane & Lifecycle.

Executes directly against the real manifest code in this directory using in-memory stand-ins
(no cluster required; zero secrets):
  - `07-kfp-s3-webhook.yaml` (literal `server.py` ConfigMap)
  - `10-compile-kfp-pipeline.py` (literal `@dsl.component` functions)
  - `13-run-plane1-and-plane2-proofs.py` (literal `grade_answer` scorer)

Covers all 6 silent data-integrity bugs plus all Red-Team crash-injection & retry scenarios:
  1. Webhook: /healthz 200, non-PDF 200, DSPA unreachable 500, malformed JSON 500,
              missing pipeline -> HTTP 500, missing pipeline version -> HTTP 500, valid PDF -> 200.
  2. Pure 7-bit ASCII guard across `@dsl.component` bodies (MariaDB latin1 protection).
  3. Dynamic 4-digit FSC ticker & fiscal year extraction (2317/2454 + fail on missing ticker).
  4. Per-page 0-byte OCR fallback (45/92 scanned), inter-CJK space strip, 21-char KPI line,
     repeated Markdown table headers, and fail-closed 0-char OCR error.
  5. Multi-clause NHIA split (9.1.1 + 9.67), 9.5 g/dL lab-value guard, dynamic header cut,
     real page number preservation, per-row price-sheet effective date, undated rejection.
  6. Future-date staging (`as_of=1151229`), embed crash safety, repeat amendment delivery
     idempotency, fail-closed bogus sub-clause (`9.999`), Revival Guard, and crash-injection
     mid-write on BOTH same-`doc_hash` re-ingest AND multi-clause soft-superseding + safe retry.
  7. FSI exact-value + polarity scorer non-triviality (rejects 4/4 wrong answers).
"""
import ast
import http.client
import http.server
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import threading
import time
import types
from dataclasses import dataclass

HERE = pathlib.Path(__file__).resolve().parent
PIPE_PATH = HERE / "10-compile-kfp-pipeline.py"
WEBHOOK_PATH = HERE / "07-kfp-s3-webhook.yaml"
EVAL_PATH = HERE / "13-run-plane1-and-plane2-proofs.py"

RESULTS = []


def record(name: str, detail: str):
    RESULTS.append({"test": name, "status": "PASS", "detail": detail})
    print(f"PASS [{name}]: {detail}")


# ==============================================================================
# PART A — LITERAL WEBHOOK TESTS (`07-kfp-s3-webhook.yaml`)
# ==============================================================================
def run_webhook_tests():
    lines = WEBHOOK_PATH.read_text(encoding="utf-8").splitlines()
    start = next(i for i, l in enumerate(lines) if l.strip() == "server.py: |") + 1
    code_lines = []
    for l in lines[start:]:
        if l.startswith("---") or (l and not l.startswith("    ")):
            break
        code_lines.append(l[4:] if l.startswith("    ") else l)
    raw_src = "\n".join(code_lines)

    # Stand-in HTTP DSPA server for controlled missing-pipeline / empty-versions / valid-run tests
    dspa_state = {"pipelines": [], "versions": [], "runs_created": []}

    class MockDSPA(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.startswith("/apis/v2beta1/pipelines?"):
                body = {"pipelines": dspa_state["pipelines"]}
            elif "/versions?" in self.path:
                body = {"pipeline_versions": dspa_state["versions"]}
            else:
                body = {}
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def do_POST(self):
            n = int(self.headers.get("Content-Length", "0"))
            req = json.loads(self.rfile.read(n).decode() or "{}")
            dspa_state["runs_created"].append(req)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"run_id": "mock-run-001"}).encode())

        def log_message(self, fmt, *args):
            pass

    dspa_srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), MockDSPA)
    dspa_port = dspa_srv.server_address[1]
    t_dspa = threading.Thread(target=dspa_srv.serve_forever, daemon=True)
    t_dspa.start()

    with tempfile.TemporaryDirectory() as td:
        tok_file = pathlib.Path(td) / "token"
        tok_file.write_text("dummy-sa-token", encoding="utf-8")
        # Patch only bind port, token path, and skip TLS context for local HTTP mock DSPA
        patched = (
            raw_src
            .replace('("0.0.0.0", 8080)', '("127.0.0.1", 18089)')
            .replace('"/var/run/secrets/kubernetes.io/serviceaccount/token"', repr(str(tok_file)))
            .replace('ctx = ssl.create_default_context(cafile=CA)', 'ctx = None')
        )
        script_path = pathlib.Path(td) / "webhook_under_test.py"
        script_path.write_text(patched, encoding="utf-8")

        def run_client_suite(endpoint: str):
            env = os.environ.copy()
            env["KFP_ENDPOINT"] = endpoint
            env["KFP_PIPELINE_NAME"] = "sovereign-zhtw-rag-ingest"
            proc = subprocess.Popen(
                [sys.executable, str(script_path)],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
            try:
                time.sleep(0.7)
                return proc
            except Exception:
                proc.terminate()
                raise

        pdf_event = json.dumps({"Records": [{"s3": {"bucket": {"name": "s3-a3-rag-docs"}, "object": {"key": "fsc/cathay-2882-2025.pdf"}}}]})
        txt_event = json.dumps({"Records": [{"s3": {"bucket": {"name": "s3-a3-rag-docs"}, "object": {"key": "fsc/readme.txt"}}}]})

        # Sub-suite 1: DSPA unreachable -> HTTP 500
        p1 = run_client_suite("http://127.0.0.1:19999")
        try:
            c = http.client.HTTPConnection("127.0.0.1", 18089, timeout=5)
            c.request("GET", "/healthz")
            r = c.getresponse(); b = r.read().decode()
            assert r.status == 200 and b.strip() == "ok"
            record("WH-01", "GET /healthz -> HTTP 200 ok")

            c.request("POST", "/webhook", body=txt_event, headers={"Content-Type": "application/json"})
            r = c.getresponse(); b = json.loads(r.read().decode())
            assert r.status == 200 and b == {"results": []}
            record("WH-02", "POST non-PDF -> HTTP 200 ignored cleanly")

            c.request("POST", "/webhook", body=pdf_event, headers={"Content-Type": "application/json"})
            r = c.getresponse(); b = json.loads(r.read().decode())
            assert r.status == 500 and "error" in b
            record("WH-03", "POST PDF with unreachable DSPA -> HTTP 500 (MinIO retries)")

            c.request("POST", "/webhook", body="{bad-json", headers={"Content-Type": "application/json"})
            r = c.getresponse(); b = json.loads(r.read().decode())
            assert r.status == 500 and "error" in b
            record("WH-04", "POST malformed JSON -> HTTP 500")
        finally:
            p1.terminate()
            p1.wait(timeout=5)

        # Sub-suite 2: Live mock DSPA — missing pipeline, missing versions, valid trigger
        p2 = run_client_suite(f"http://127.0.0.1:{dspa_port}")
        try:
            c = http.client.HTTPConnection("127.0.0.1", 18089, timeout=5)

            # Missing pipeline MUST return HTTP 500 (never silent HTTP 200!)
            dspa_state["pipelines"] = []
            c.request("POST", "/webhook", body=pdf_event, headers={"Content-Type": "application/json"})
            r = c.getresponse(); b = json.loads(r.read().decode())
            assert r.status == 500 and "not imported yet" in b.get("error", ""), (r.status, b)
            record("WH-05", "POST PDF before pipeline imported -> HTTP 500 (no silent drop)")

            # Pipeline exists but 0 versions MUST return HTTP 500
            dspa_state["pipelines"] = [{"display_name": "sovereign-zhtw-rag-ingest", "pipeline_id": "pid-1"}]
            dspa_state["versions"] = []
            c.request("POST", "/webhook", body=pdf_event, headers={"Content-Type": "application/json"})
            r = c.getresponse(); b = json.loads(r.read().decode())
            assert r.status == 500 and "no uploaded versions" in b.get("error", ""), (r.status, b)
            record("WH-06", "POST PDF with 0 pipeline versions -> HTTP 500")

            # Pipeline + version ready -> triggers newest version and returns HTTP 200
            dspa_state["versions"] = [{"pipeline_version_id": "ver-newest"}]
            c.request("POST", "/webhook", body=pdf_event, headers={"Content-Type": "application/json"})
            r = c.getresponse(); b = json.loads(r.read().decode())
            assert r.status == 200 and b["results"][0]["run_id"] == "mock-run-001", (r.status, b)
            assert dspa_state["runs_created"][0]["pipeline_version_reference"]["pipeline_version_id"] == "ver-newest"
            record("WH-07", "POST valid PDF -> HTTP 200 triggered newest pipeline version")
        finally:
            p2.terminate()
            p2.wait(timeout=5)
    dspa_srv.shutdown()


# ==============================================================================
# PART B — LITERAL PIPELINE, CRASH-INJECTION, & SCORER TESTS
# ==============================================================================
def run_pipeline_and_scorer_tests():
    pipe_src = PIPE_PATH.read_text(encoding="utf-8")
    non_ascii = [i for i, l in enumerate(pipe_src.splitlines(), 1) if i > 20 and any(ord(c) > 127 for c in l)]
    assert not non_ascii, f"Non-ASCII inside @dsl.component lines: {non_ascii}"
    record("ASCII-01", "Zero non-ASCII bytes in @dsl.component bodies (MariaDB latin1 safe)")

    ast.parse(pipe_src)
    fake_kfp = types.ModuleType("kfp")
    fake_dsl = types.ModuleType("kfp.dsl")
    fake_dsl.component = lambda **kw: (lambda fn: fn)
    fake_dsl.pipeline = lambda **kw: (lambda fn: fn)
    for cls_name in ("Dataset", "Input", "Metrics", "Output"):
        setattr(fake_dsl, cls_name, type(cls_name, (), {"__class_getitem__": classmethod(lambda cls, x: cls)}))
    fake_kfp.dsl = fake_dsl
    fake_kfp.compiler = types.SimpleNamespace(Compiler=object)
    sys.modules["kfp"] = fake_kfp
    sys.modules["kfp.dsl"] = fake_dsl

    ns = {}
    exec(compile(pipe_src, str(PIPE_PATH), "exec"), ns)
    download_and_triage = ns["download_and_triage"]
    docling_parse_normalize = ns["docling_parse_normalize"]
    embed_milvus_delta_upsert = ns["embed_milvus_delta_upsert"]

    class Art:
        def __init__(self, path):
            self.path = path

    class FakePage:
        def __init__(self, text):
            self._text = text

        def extract_text(self):
            return self._text

    class FakePdfReader:
        PAGES_BY_FILE = {}

        def __init__(self, path):
            self.pages = self.PAGES_BY_FILE[path]

    class FakePdfWriter:
        def __init__(self):
            self._pages = []

        def add_page(self, pg):
            self._pages.append(pg)

        def write(self, fh):
            FakePdfReader.PAGES_BY_FILE[fh.name] = list(self._pages)
            fh.write(b"%PDF-fake")

    fake_pypdf = types.ModuleType("pypdf")
    fake_pypdf.PdfReader = FakePdfReader
    fake_pypdf.PdfWriter = FakePdfWriter
    sys.modules["pypdf"] = fake_pypdf

    fake_boto3 = types.ModuleType("boto3")
    fake_s3 = {}

    class FakeS3Client:
        def download_file(self, bucket, key, dst):
            pathlib.Path(dst).write_bytes(fake_s3[(bucket, key)])

    fake_boto3.client = lambda *a, **kw: FakeS3Client()
    sys.modules["boto3"] = fake_boto3

    @dataclass
    class BBox:
        l: float
        r: float = 200.0

    @dataclass
    class Prov:
        page_no: int
        bbox: BBox = None

    class FakeItem:
        def __init__(self, text, page_no=1, l=40.0, r=200.0, label="text"):
            self.text = text
            self.label = label
            self.prov = [Prov(page_no=page_no, bbox=BBox(l=l, r=r))]

    class FakeDF:
        def __init__(self, cols, rows):
            self.columns = cols
            self._rows = rows
            self.shape = (len(rows), len(cols))

        @property
        def iloc(self):
            outer = self

            class _ILoc:
                def __getitem__(self, idx):
                    if isinstance(idx, tuple):
                        _, col_i = idx
                        return types.SimpleNamespace(tolist=lambda: [r[col_i] for r in outer._rows])
                    return outer._rows[idx]

            return _ILoc()

        def iterrows(self):
            for i, r in enumerate(self._rows):
                class _Row:
                    def __init__(self, vals):
                        self._v = vals

                    @property
                    def iloc(self):
                        return self._v

                yield i, _Row(r)

    class FakeTable:
        def __init__(self, md="", page_no=1, df=None):
            self._md = md
            self._df = df
            self.label = "table"
            self.prov = [Prov(page_no=page_no, bbox=BBox(l=40, r=500))]

        def export_to_markdown(self, doc=None):
            return self._md

        def export_to_dataframe(self, doc=None):
            return self._df

    class FakePicture:
        """Docling PictureItem also exposes export_to_markdown() returning 'Image not available'."""
        def __init__(self, page_no=1):
            self.label = "picture"
            self.prov = [Prov(page_no=page_no, bbox=BBox(l=40, r=300))]

        def export_to_markdown(self, doc=None):
            return "<!-- image -->\nImage not available"

    class FakeDoc:
        def __init__(self, items, tables=None, md="", page_w=595.0):
            self._items = items
            self.tables = tables or []
            self._md = md
            self.pages = {i: types.SimpleNamespace(size=types.SimpleNamespace(width=page_w)) for i in range(1, 200)}

        def export_to_markdown(self):
            return self._md

        def iterate_items(self):
            for it in self._items:
                yield it, 0

    ocr_calls = []
    doc_hook = {"fn": None}

    class FakeConverter:
        def __init__(self, format_options=None):
            self.opts = list(format_options.values())[0].pipeline_options

        def convert(self, path):
            ocr_calls.append((path, self.opts.do_ocr, len(FakePdfReader.PAGES_BY_FILE.get(path, []))))
            return types.SimpleNamespace(document=doc_hook["fn"](path, self.opts.do_ocr))

    class FakeOpts:
        def __init__(self, **kw):
            self.__dict__.update(kw)
            self.table_structure_options = types.SimpleNamespace(mode=None)

    fake_docling = types.ModuleType("docling")
    fake_dm = types.ModuleType("docling.datamodel")
    fake_bm = types.ModuleType("docling.datamodel.base_models")
    fake_bm.InputFormat = types.SimpleNamespace(PDF="pdf")
    fake_po = types.ModuleType("docling.datamodel.pipeline_options")
    fake_po.PdfPipelineOptions = FakeOpts
    fake_po.TableFormerMode = types.SimpleNamespace(FAST="fast", ACCURATE="accurate")
    fake_po.TesseractCliOcrOptions = lambda **kw: kw
    fake_dc = types.ModuleType("docling.document_converter")
    fake_dc.DocumentConverter = FakeConverter
    fake_dc.PdfFormatOption = lambda pipeline_options: types.SimpleNamespace(pipeline_options=pipeline_options)
    for n, m in [
        ("docling", fake_docling),
        ("docling.datamodel", fake_dm),
        ("docling.datamodel.base_models", fake_bm),
        ("docling.datamodel.pipeline_options", fake_po),
        ("docling.document_converter", fake_dc),
    ]:
        sys.modules[n] = m

    class FakeMilvus:
        STORE = {}
        NEXT_ID = 1
        CRASH_BEFORE_DELETE_N = None
        CRASH_AFTER_DELETE_N = None
        DELETE_CALLS = 0

        def __init__(self, uri=None):
            pass

        def has_collection(self, name):
            return name in self.STORE

        def describe_collection(self, name):
            return {"fields": [{"name": "ingested_at_ts"}]}

        def create_schema(self, **kw):
            return types.SimpleNamespace(add_field=lambda *a, **k: None, add_function=lambda *a, **k: None)

        def prepare_index_params(self):
            return types.SimpleNamespace(add_index=lambda *a, **k: None)

        def create_collection(self, collection_name, **kw):
            self.STORE[collection_name] = []

        def load_collection(self, name):
            self.STORE.setdefault(name, [])

        def flush(self, collection_name=None, *a, **kw):
            pass

        def _match(self, row, flt):
            for cond in [c.strip() for c in flt.split(" and ")]:
                if "==" in cond:
                    k, v = [x.strip() for x in cond.split("==")]
                    if str(row.get(k)) != v.strip('"'):
                        return False
                elif "!=" in cond:
                    k, v = [x.strip() for x in cond.split("!=")]
                    if str(row.get(k)) == v.strip('"'):
                        return False
            return True

        def query(self, collection_name, filter="", output_fields=None, limit=1000):
            return [dict(r) for r in self.STORE.get(collection_name, []) if self._match(r, filter)][:limit]

        def delete(self, collection_name, ids):
            FakeMilvus.DELETE_CALLS += 1
            if FakeMilvus.CRASH_BEFORE_DELETE_N == FakeMilvus.DELETE_CALLS:
                raise RuntimeError(f"Simulated SIGKILL before delete #{FakeMilvus.DELETE_CALLS}")
            s = set(ids)
            self.STORE[collection_name] = [r for r in self.STORE.get(collection_name, []) if r["id"] not in s]
            if FakeMilvus.CRASH_AFTER_DELETE_N == FakeMilvus.DELETE_CALLS:
                raise RuntimeError(f"Simulated SIGKILL after delete #{FakeMilvus.DELETE_CALLS}")

        def insert(self, collection_name, data):
            for d in data:
                row = dict(d)
                row["id"] = FakeMilvus.NEXT_ID
                FakeMilvus.NEXT_ID += 1
                self.STORE.setdefault(collection_name, []).append(row)

    fake_pm = types.ModuleType("pymilvus")
    fake_pm.MilvusClient = FakeMilvus
    fake_pm.DataType = types.SimpleNamespace(INT64=1, VARCHAR=2, FLOAT_VECTOR=3, SPARSE_FLOAT_VECTOR=4)
    fake_pm.Function = lambda **kw: kw
    fake_pm.FunctionType = types.SimpleNamespace(BM25=1)
    sys.modules["pymilvus"] = fake_pm

    crash_embed = {"on": False}

    class FakeST:
        def __init__(self, *a, **kw):
            pass

        def float(self):
            return self

        def encode(self, texts, **kw):
            if crash_embed["on"]:
                raise RuntimeError("Simulated embed OOM crash")
            return types.SimpleNamespace(tolist=lambda: [[0.1] * 768 for _ in texts])

    fake_st = types.ModuleType("sentence_transformers")
    fake_st.SentenceTransformer = FakeST
    sys.modules["sentence_transformers"] = fake_st

    with tempfile.TemporaryDirectory() as td:
        # 1. Dynamic ticker & fiscal year extraction
        for key, exp_code, exp_fy in [
            ("fsc/honhai-2317-2025-annual.pdf", "2317", "114"),
            ("fsc/mediatek-2454-2026-annual.pdf", "2454", "115"),
        ]:
            fake_s3[("b", key)] = key.encode()
            pdf_p = os.path.join(td, os.path.basename(key))
            tri_p = pdf_p + ".json"
            FakePdfReader.PAGES_BY_FILE[pdf_p] = [FakePage("A" * 100)]
            download_and_triage("b", key, "fsc", Art(pdf_p), Art(tri_p))
            m = json.loads(pathlib.Path(tri_p).read_text("utf-8"))
            assert m["company_code"] == exp_code and m["fiscal_year"] == exp_fy, m
        fake_s3[("b", "fsc/no-ticker-2025.pdf")] = b"x"
        pdf_bad = os.path.join(td, "bad.pdf")
        FakePdfReader.PAGES_BY_FILE[pdf_bad] = [FakePage("A" * 100)]
        try:
            download_and_triage("b", "fsc/no-ticker-2025.pdf", "fsc", Art(pdf_bad), Art(pdf_bad + ".json"))
            raise AssertionError("Expected ValueError on missing FSC ticker")
        except ValueError:
            pass
        record("BUG-02", "Dynamic ticker (2317/2454) + fiscal year + reject missing ticker")

        # 2. Per-page OCR (45/92 scanned), CJK space strip, 21-char KPI line, table headers
        ocr_calls.clear()
        mix_pdf = os.path.join(td, "mix.pdf")
        FakePdfReader.PAGES_BY_FILE[mix_pdf] = [FakePage("" if i <= 45 else "Digital text " * 10) for i in range(1, 93)]
        tri_mix = os.path.join(td, "mix.tri.json")
        fake_s3[("b", "fsc/tsmc-2330-2025-mix.pdf")] = b"mix"
        download_and_triage("b", "fsc/tsmc-2330-2025-mix.pdf", "fsc", Art(mix_pdf), Art(tri_mix))

        long_tbl = "| 科目 | 114年 |\n| --- | --- |\n" + "\n".join(f"| Row{i:02d} 營業項目金額明細測試列 | {i*1000:,} |" for i in range(60))

        def hook_mix(path, do_ocr):
            if do_ocr:
                items = [FakeItem("會 計 師 查 核 報 告 無保留意見", page_no=i) for i in range(1, 46)]
                return FakeDoc(items, md="會 計 師 查 核 報 告")
            items = [FakeItem("營業收入淨額 3,809,054,272 仟元", page_no=1)]
            return FakeDoc(items, tables=[FakeTable(md=long_tbl, page_no=2)], md="Digital")

        doc_hook["fn"] = hook_mix
        ch_mix, st_mix = os.path.join(td, "mix.ch.json"), os.path.join(td, "mix.st.json")
        docling_parse_normalize(Art(mix_pdf), Art(tri_mix), Art(ch_mix), Art(st_mix))
        chunks = json.loads(pathlib.Path(ch_mix).read_text("utf-8"))
        assert len(ocr_calls) == 2 and ocr_calls[0][1] is False and ocr_calls[1][1] is True and ocr_calls[1][2] == 45
        ocr_chunks = [c for c in chunks if c["chunk_kind"] == "ocr_text"]
        prose_chunks = [c for c in chunks if c["chunk_kind"] == "prose"]
        tbl_chunks = [c for c in chunks if c["chunk_kind"] == "table"]
        assert len(ocr_chunks) == 45 and all("會計師查核報告" in c["text"] for c in ocr_chunks)
        assert any("3,809,054,272" in c["text"] for c in prose_chunks)
        assert len(tbl_chunks) >= 3 and all("| 科目 | 114年 |" in c["text"] for c in tbl_chunks)
        record("BUG-01A", f"45/92 per-page OCR, CJK spaces stripped, 21-char KPI kept, {len(tbl_chunks)} table chunks keep headers")

        # 3. Blank OCR fails closed
        doc_hook["fn"] = lambda path, do_ocr: FakeDoc([], md="")
        try:
            docling_parse_normalize(Art(mix_pdf), Art(tri_mix), Art(ch_mix), Art(st_mix))
            raise AssertionError("Expected RuntimeError when OCR yields 0 chars")
        except RuntimeError:
            pass
        record("BUG-01B", "Blank OCR page fails closed with RuntimeError")

        # 4. Multi-clause 9.1.1 + 9.67, 9.5 g/dL trap, 47% dynamic header cut, real page=3
        am_pdf = os.path.join(td, "amend.pdf")
        FakePdfReader.PAGES_BY_FILE[am_pdf] = [FakePage("text " * 20)] * 3
        fake_s3[("b", "nhia/nhia-amend-multi-1160101.pdf")] = b"am"
        tri_am = os.path.join(td, "am.tri.json")
        download_and_triage("b", "nhia/nhia-amend-multi-1160101.pdf", "nhia", Art(am_pdf), Art(tri_am))

        def hook_amend(path, do_ocr):
            items = [
                FakeItem("修訂後給付規定", page_no=1, l=30, r=180),
                FakeItem("原給付規定", page_no=1, l=280, r=420),
                FakeItem("跨欄文字應排除", page_no=1, l=40, r=400),
                FakeItem("舊條文不應出現", page_no=1, l=282, r=500),
                FakeItem("9.1.1. Exemestane 新規：病人血紅素 9.5 g/dL 以下不得超過三年", page_no=1, l=35, r=250),
                FakeItem("9.67. Ponatinib 自116年1月1日生效納入新診斷 Ph+ ALL", page_no=3, l=35, r=250),
            ]
            return FakeDoc(items, md="修訂後給付規定 原給付規定 自116年1月1日生效")

        doc_hook["fn"] = hook_amend
        ch_am, st_am = os.path.join(td, "am.ch.json"), os.path.join(td, "am.st.json")
        docling_parse_normalize(Art(am_pdf), Art(tri_am), Art(ch_am), Art(st_am))
        am_chunks = json.loads(pathlib.Path(ch_am).read_text("utf-8"))
        am_stats = json.loads(pathlib.Path(st_am).read_text("utf-8"))
        assert am_stats["supersede_clauses"] == ["9.1.1", "9.67"]
        assert all("舊條文不應出現" not in c["text"] and "跨欄文字" not in c["text"] for c in am_chunks)
        assert [c for c in am_chunks if c["clause_id"] == "9.67"][0]["page_num"] == 3
        record("BUG-05", "Multi-clause 9.1.1+9.67, ignored 9.5 g/dL, 47% dynamic cut + span excluded, page=3")

        # 5. Price-sheet per-row date + reject undated NHIA doc
        pr_pdf = os.path.join(td, "price.pdf")
        FakePdfReader.PAGES_BY_FILE[pr_pdf] = [FakePage("price " * 20)]
        fake_s3[("b", "nhia/nhia-price-967.pdf")] = b"pr"
        tri_pr = os.path.join(td, "pr.tri.json")
        download_and_triage("b", "nhia/nhia-price-967.pdf", "nhia", Art(pr_pdf), Art(tri_pr))
        df_pr = FakeDF(["健保代碼", "藥品名稱", "原支付價", "初核新支付價", "生效日期"], [["BC27269100", "Iclusig 15mg", "1357", "1215", "116/01/01"]])
        doc_hook["fn"] = lambda p, o: FakeDoc([], tables=[FakeTable(df=df_pr, page_no=1)], md="健保代碼 原支付價 116/01/01")
        ch_pr, st_pr = os.path.join(td, "pr.ch.json"), os.path.join(td, "pr.st.json")
        docling_parse_normalize(Art(pr_pdf), Art(tri_pr), Art(ch_pr), Art(st_pr))
        pr_chunks = json.loads(pathlib.Path(ch_pr).read_text("utf-8"))
        assert pr_chunks[0]["effective_date"] == "116/01/01" and pr_chunks[0]["effective_date_int"] == 1160101
        doc_hook["fn"] = lambda p, o: FakeDoc([], md="健保代碼 原支付價 無日期")
        try:
            docling_parse_normalize(Art(pr_pdf), Art(tri_pr), Art(ch_pr), Art(st_pr))
            raise AssertionError("Expected ValueError on undated NHIA doc")
        except ValueError:
            pass
        record("DATE-01", "Price-sheet row date 116/01/01 parsed + undated NHIA doc rejected")

        # Helper to seed clean baseline 115/11/23 rules
        def seed_baseline():
            FakeMilvus.STORE.clear()
            FakeMilvus.DELETE_CALLS = 0
            FakeMilvus.CRASH_BEFORE_DELETE_N = None
            FakeMilvus.CRASH_AFTER_DELETE_N = None
            FakeMilvus().insert("col", [
                {"text": "old 9.1.1", "domain": "nhia", "company_code": "NHIA", "clause_id": "9.1.1", "fiscal_year": "115", "effective_date": "115/11/23", "effective_date_int": 1151123, "doc_hash": "basehash", "source_file": "sec9.pdf", "page_num": 1, "chunk_kind": "prose", "status": "active", "dense_vec": [0.1] * 768},
                {"text": "old 9.67", "domain": "nhia", "company_code": "NHIA", "clause_id": "9.67", "fiscal_year": "115", "effective_date": "115/11/23", "effective_date_int": 1151123, "doc_hash": "basehash", "source_file": "sec9.pdf", "page_num": 20, "chunk_kind": "prose", "status": "active", "dense_vec": [0.1] * 768},
            ])

        up_out = os.path.join(td, "up.json")

        # 6. Future-date staging on Dec 29 (1151229)
        seed_baseline()
        embed_milvus_delta_upsert(Art(ch_am), Art(st_am), "col", 1151229, Art(up_out))
        st_now = [(r["clause_id"], r["effective_date"], r["status"]) for r in FakeMilvus.STORE["col"]]
        assert ("9.67", "115/11/23", "active") in st_now and ("9.67", "116/01/01", "scheduled") in st_now
        record("STAGE-01", "Future 116/01/01 amendment staged as scheduled on 115/12/29")

        # 7. Crash during embedding -> old active rule untouched
        crash_embed["on"] = True
        try:
            embed_milvus_delta_upsert(Art(ch_am), Art(st_am), "col", 1160101, Art(up_out))
            raise AssertionError("Expected embed crash")
        except RuntimeError:
            pass
        crash_embed["on"] = False
        act = [r for r in FakeMilvus.STORE["col"] if r["clause_id"] == "9.67" and r["status"] == "active"]
        assert len(act) == 1 and act[0]["effective_date"] == "115/11/23"
        record("CRASH-01", "Crash during embedding leaves prior 115/11/23 active rule untouched")

        # 8. Normal activation on Jan 1 (1160101) + REPEAT amendment delivery idempotency (Red Team #2!)
        embed_milvus_delta_upsert(Art(ch_am), Art(st_am), "col", 1160101, Art(up_out))
        # Deliver EXACT same amendment a second time -> MUST SUCCEED cleanly!
        embed_milvus_delta_upsert(Art(ch_am), Art(st_am), "col", 1160101, Art(up_out))
        c967_active = [r for r in FakeMilvus.STORE["col"] if r["clause_id"] == "9.67" and r["status"] == "active"]
        c967_sup = [r for r in FakeMilvus.STORE["col"] if r["clause_id"] == "9.67" and r["status"] == "superseded"]
        assert len(c967_active) == 1 and c967_active[0]["effective_date"] == "116/01/01"
        assert len(c967_sup) == 1 and c967_sup[0]["effective_date"] == "115/11/23"
        record("IDEMP-01", "Repeat amendment delivery succeeds cleanly (1 active 116/01/01, 1 superseded 115/11/23)")

        # 9. Fail-closed on bogus sub-clause with 0 prior active OR superseded rows
        st_bogus = os.path.join(td, "bogus.st.json")
        bogus = dict(am_stats, supersede_clauses=["9.999"])
        pathlib.Path(st_bogus).write_text(json.dumps(bogus), "utf-8")
        try:
            embed_milvus_delta_upsert(Art(ch_am), Art(st_bogus), "col", 1160101, Art(up_out))
            raise AssertionError("Expected RuntimeError for nonexistent clause 9.999")
        except RuntimeError as exc:
            assert "0 prior active or superseded" in str(exc)
        record("FAILCLOSED-01", "Bogus sub-clause 9.999 (0 prior active/superseded) still fails closed")

        # 10. Revival Guard: re-upload old 115/11/23 baseline -> forced superseded
        ch_old, st_old = os.path.join(td, "old.ch.json"), os.path.join(td, "old.st.json")
        pathlib.Path(ch_old).write_text(json.dumps([{"text": "old 9.67 reupload", "domain": "nhia", "company_code": "NHIA", "clause_id": "9.67", "fiscal_year": "115", "effective_date": "115/11/23", "effective_date_int": 1151123, "doc_hash": "reuphash", "source_file": "sec9.pdf", "page_num": 20, "chunk_kind": "prose", "status": "active"}]), "utf-8")
        pathlib.Path(st_old).write_text(json.dumps({"domain_profile": "nhia", "doc_hash": "reuphash", "source_file": "sec9.pdf", "supersede_clauses": [], "is_amendment": False, "effective_date": "115/11/23", "effective_date_int": 1151123}), "utf-8")
        embed_milvus_delta_upsert(Art(ch_old), Art(st_old), "col", 1160101, Art(up_out))
        reup = [r for r in FakeMilvus.STORE["col"] if r["doc_hash"] == "reuphash"]
        assert len(reup) == 1 and reup[0]["status"] == "superseded"
        record("REVIVAL-01", "Re-uploading old 115/11/23 baseline blocked from reviving 9.67")

        # 11. Crash-Injection Window A: Re-ingesting same doc_hash killed BEFORE delete (Red Team #3a!)
        seed_baseline()
        embed_milvus_delta_upsert(Art(ch_am), Art(st_am), "col", 1160101, Art(up_out))
        FakeMilvus.DELETE_CALLS = 0
        FakeMilvus.CRASH_BEFORE_DELETE_N = 1  # Kill right after inserting new doc_hash rows, BEFORE deleting old IDs
        try:
            embed_milvus_delta_upsert(Art(ch_am), Art(st_am), "col", 1160101, Art(up_out))
            raise AssertionError("Expected Window A crash")
        except RuntimeError:
            pass
        # Mid-crash invariant: active 9.67 NEVER drops to 0!
        mid_active = [r for r in FakeMilvus.STORE["col"] if r["clause_id"] == "9.67" and r["status"] == "active"]
        assert len(mid_active) >= 1, "Window A dropped active rows to 0!"
        # Clean retry restores exact single active row + single superseded row
        FakeMilvus.CRASH_BEFORE_DELETE_N = None
        embed_milvus_delta_upsert(Art(ch_am), Art(st_am), "col", 1160101, Art(up_out))
        post_active = [r for r in FakeMilvus.STORE["col"] if r["clause_id"] == "9.67" and r["status"] == "active"]
        assert len(post_active) == 1 and post_active[0]["effective_date"] == "116/01/01"
        record("CRASH-02A", "Window A kill before doc_hash delete: active rows never 0; retry deduplicates to 1")

        # 12. Crash-Injection Window B1: Kill AFTER inserting superseded archive, BEFORE deleting old active (Red Team #3b!)
        seed_baseline()
        FakeMilvus.DELETE_CALLS = 0
        FakeMilvus.CRASH_BEFORE_DELETE_N = 1  # First delete in clean run is clause 9.1.1 active delete!
        try:
            embed_milvus_delta_upsert(Art(ch_am), Art(st_am), "col", 1160101, Art(up_out))
            raise AssertionError("Expected Window B1 crash")
        except RuntimeError:
            pass
        # Mid-crash invariant: superseded audit copy ALREADY persisted (zero history loss!)
        mid_sup = [r for r in FakeMilvus.STORE["col"] if r["clause_id"] == "9.1.1" and r["status"] == "superseded"]
        assert len(mid_sup) == 1, mid_sup
        # Retry completes cleanly with ZERO duplicate superseded rows!
        FakeMilvus.CRASH_BEFORE_DELETE_N = None
        embed_milvus_delta_upsert(Art(ch_am), Art(st_am), "col", 1160101, Art(up_out))
        for cid in ("9.1.1", "9.67"):
            act_c = [r for r in FakeMilvus.STORE["col"] if r["clause_id"] == cid and r["status"] == "active"]
            sup_c = [r for r in FakeMilvus.STORE["col"] if r["clause_id"] == cid and r["status"] == "superseded"]
            assert len(act_c) == 1 and act_c[0]["effective_date"] == "116/01/01", (cid, act_c)
            assert len(sup_c) == 1 and sup_c[0]["effective_date"] == "115/11/23", (cid, sup_c)
        record("CRASH-02B1", "Window B1 kill before active delete: audit history preserved; retry yields 1 active + 1 superseded (0 dupes)")

        # 13. Crash-Injection Window B2: Multi-clause killed AFTER retiring 9.1.1, BEFORE retiring 9.67 (Red Team #3c!)
        seed_baseline()
        FakeMilvus.DELETE_CALLS = 0
        FakeMilvus.CRASH_AFTER_DELETE_N = 1  # Kill immediately after retiring 9.1.1, before starting 9.67!
        try:
            embed_milvus_delta_upsert(Art(ch_am), Art(st_am), "col", 1160101, Art(up_out))
            raise AssertionError("Expected Window B2 crash")
        except RuntimeError:
            pass
        # Mid-crash state: 9.1.1 retired, 9.67 old rule still active
        assert len([r for r in FakeMilvus.STORE["col"] if r["clause_id"] == "9.1.1" and r["status"] == "superseded"]) == 1
        assert len([r for r in FakeMilvus.STORE["col"] if r["clause_id"] == "9.67" and r["effective_date"] == "115/11/23" and r["status"] == "active"]) == 1
        # Retry MUST skip already-retired 9.1.1 idempotently AND finish retiring 9.67 cleanly!
        FakeMilvus.CRASH_AFTER_DELETE_N = None
        embed_milvus_delta_upsert(Art(ch_am), Art(st_am), "col", 1160101, Art(up_out))
        for cid in ("9.1.1", "9.67"):
            act_c = [r for r in FakeMilvus.STORE["col"] if r["clause_id"] == cid and r["status"] == "active"]
            sup_c = [r for r in FakeMilvus.STORE["col"] if r["clause_id"] == cid and r["status"] == "superseded"]
            assert len(act_c) == 1 and act_c[0]["effective_date"] == "116/01/01", (cid, act_c)
            assert len(sup_c) == 1 and sup_c[0]["effective_date"] == "115/11/23", (cid, sup_c)
        record("CRASH-02B2", "Window B2 mid-multi-clause kill: retry skips retired 9.1.1 idempotently & finishes 9.67 cleanly")

        # 13b. Tighter CLAUSE_RE rejects 9.5 ng/mL, 9.3 U/L, 9.5 公克/dL, 9.0 個月 at line start (Post #05 W1!)
        cl_pdf = os.path.join(td, "cl.pdf")
        FakePdfReader.PAGES_BY_FILE[cl_pdf] = [FakePage("text " * 20)]
        fake_s3[("b", "nhia/nhia-clause-units-1160101.pdf")] = b"cl"
        tri_cl = os.path.join(td, "cl.tri.json")
        download_and_triage("b", "nhia/nhia-clause-units-1160101.pdf", "nhia", Art(cl_pdf), Art(tri_cl))
        doc_hook["fn"] = lambda p, o: FakeDoc([
            FakeItem("9.1.1. Exemestane 規範本文", page_no=1),
            FakeItem("9.5 ng/mL 以上數值不可誤判為條次", page_no=1),
            FakeItem("9.3 U/L 檢驗值不可誤判", page_no=1),
            FakeItem("9.5 公克/dL 血紅素門檻", page_no=1),
            FakeItem("9.0 個月療程評估", page_no=1),
        ], md="9.1.1. Exemestane 116/01/01")
        ch_cl, st_cl = os.path.join(td, "cl.ch.json"), os.path.join(td, "cl.st.json")
        docling_parse_normalize(Art(cl_pdf), Art(tri_cl), Art(ch_cl), Art(st_cl))
        cl_stats = json.loads(pathlib.Path(st_cl).read_text("utf-8"))
        assert cl_stats["supersede_clauses"] == ["9.1.1"], cl_stats["supersede_clauses"]
        record("CLAUSE-01", "Line-start 9.5 ng/mL, 9.3 U/L, 9.5 公克/dL, 9.0 個月 all rejected; 9.1.1. matched")

        # 13c. Two-column table route fails closed on Col 0 leak, keeps Col 0 ONLY on headerless p.2
        # continuation tables (preserving existing active clause table), and fails closed on ambiguous 2-col tables!
        lk_pdf = os.path.join(td, "lk.pdf")
        FakePdfReader.PAGES_BY_FILE[lk_pdf] = [FakePage("text " * 20)]
        fake_s3[("b", "nhia/nhia-amend-leak-1160101.pdf")] = b"lk"
        tri_lk = os.path.join(td, "lk.tri.json")
        download_and_triage("b", "nhia/nhia-amend-leak-1160101.pdf", "nhia", Art(lk_pdf), Art(tri_lk))
        df_lk = FakeDF(["修訂後給付規定", "原給付規定"], [["9.67. Ponatinib 原給付規定 舊文外洩", "舊條文"]])
        doc_hook["fn"] = lambda p, o: FakeDoc([], tables=[FakeTable(df=df_lk, page_no=1)], md="修訂後給付規定 原給付規定 116/01/01")
        try:
            docling_parse_normalize(Art(lk_pdf), Art(tri_lk), os.path.join(td, "lk.ch.json"), os.path.join(td, "lk.st.json"))
            raise AssertionError("Expected RuntimeError on old-column leak in table route")
        except RuntimeError as exc:
            assert "leaked" in str(exc) or "Old-column" in str(exc)
        # Ambiguous 2-col table with NO prior comparison header in amendment -> MUST fail closed!
        df_amb = FakeDF(["療程以6個月為限", "療程以3個月為限"], [["新規定", "舊規定"]])
        doc_hook["fn"] = lambda p, o: FakeDoc(
            [FakeItem("修訂後給付規定", page_no=1, l=30, r=180), FakeItem("原給付規定", page_no=1, l=280, r=420)],
            tables=[FakeTable(df=df_amb, page_no=1)],
            md="修訂後給付規定 原給付規定 116/01/01",
        )
        try:
            docling_parse_normalize(Art(lk_pdf), Art(tri_lk), os.path.join(td, "amb.ch.json"), os.path.join(td, "amb.st.json"))
            raise AssertionError("Expected RuntimeError on ambiguous 2-column table in amendment")
        except RuntimeError as exc:
            assert "Ambiguous 2-column" in str(exc), str(exc)
        # Multi-page 2-col comparison table continuing onto p.2 WITHOUT repeating headers:
        # MUST keep p.2 Col 0 ("6個月"), drop repealed Col 1 ("3個月"), emit 0 kind="table" chunks,
        # and leave an existing active clause table untouched in Milvus!
        cont_pdf = os.path.join(td, "cont.pdf")
        FakePdfReader.PAGES_BY_FILE[cont_pdf] = [FakePage("text " * 20), FakePage("text " * 20)]
        fake_s3[("b", "nhia/nhia-amend-cont-1160101.pdf")] = b"cont"
        tri_cont = os.path.join(td, "cont.tri.json")
        download_and_triage("b", "nhia/nhia-amend-cont-1160101.pdf", "nhia", Art(cont_pdf), Art(tri_cont))
        t_p1 = FakeTable(df=FakeDF(["修訂後給付規定", "原給付規定"], [["9.67. Ponatinib 自116年1月1日生效新規", "9.67. 舊規"]]), page_no=1)
        t_p2 = FakeTable(df=FakeDF(["(1) 療程以6個月為限", "(1) 療程以3個月為限"], [["(2) 每6個月再次申請", "(2) 每3個月再次申請"]]), page_no=2)
        doc_hook["fn"] = lambda p, o: FakeDoc([t_p1, t_p2], tables=[t_p1, t_p2], md="修訂後給付規定 原給付規定 自116年1月1日生效")
        ch_ct, st_ct = os.path.join(td, "ct.ch.json"), os.path.join(td, "ct.st.json")
        docling_parse_normalize(Art(cont_pdf), Art(tri_cont), Art(ch_ct), Art(st_ct))
        ct_chunks = json.loads(pathlib.Path(ch_ct).read_text("utf-8"))
        assert all(c["chunk_kind"] == "nhia_amendment" for c in ct_chunks), ct_chunks
        ct_all_txt = "\n".join(c["text"] for c in ct_chunks)
        assert "6個月" in ct_all_txt and "每6個月再次申請" in ct_all_txt and "3個月" not in ct_all_txt, ct_all_txt
        FakeMilvus.STORE.clear()
        FakeMilvus().insert("col", [
            {"text": "old 9.67 prose", "domain": "nhia", "company_code": "NHIA", "clause_id": "9.67", "fiscal_year": "115", "effective_date": "115/11/23", "effective_date_int": 1151123, "doc_hash": "bhash", "source_file": "sec9.pdf", "page_num": 1, "chunk_kind": "prose", "status": "active", "dense_vec": [0.1] * 768},
            {"text": "| 藥品 | 條件 |\n| --- | --- |\n| Ponatinib | 既有附表 |", "domain": "nhia", "company_code": "NHIA", "clause_id": "9.67", "fiscal_year": "115", "effective_date": "115/11/23", "effective_date_int": 1151123, "doc_hash": "bhash", "source_file": "sec9.pdf", "page_num": 2, "chunk_kind": "table", "status": "active", "dense_vec": [0.1] * 768},
        ])
        embed_milvus_delta_upsert(Art(ch_ct), Art(st_ct), "col", 1160101, Art(up_out))
        kept_tbl = [r for r in FakeMilvus.STORE["col"] if r["clause_id"] == "9.67" and r["chunk_kind"] == "table" and r["status"] == "active"]
        assert len(kept_tbl) == 1 and "既有附表" in kept_tbl[0]["text"], kept_tbl
        record("AMEND-TBL-LEAK", "Two-column amendment table route blocks Col 0 leaks, keeps Col 0 on headerless p.2 continuations (preserving active table), and fails closed on ambiguous 2-col tables")

        # 13d. Three previously missed retirement paths (Post #05 PSA #2!):
        #   (i) New full Chapter 9 retires old Chapter 9;
        #   (ii) New price sheet retires old price row for same drug code;
        #   (iii) Clause-bound table chunk retires when clause is amended!
        FakeMilvus.STORE.clear()
        FakeMilvus.DELETE_CALLS = 0
        # Seed old baseline full chapter with prose + table on p.1 under clause 9.67!
        base_pdf = os.path.join(td, "base9.pdf")
        FakePdfReader.PAGES_BY_FILE[base_pdf] = [FakePage("text " * 20)]
        fake_s3[("b", "nhia/nhia-sec9-1151123.pdf")] = b"base9"
        tri_b9 = os.path.join(td, "b9.tri.json")
        download_and_triage("b", "nhia/nhia-sec9-1151123.pdf", "nhia", Art(base_pdf), Art(tri_b9))
        doc_hook["fn"] = lambda p, o: FakeDoc(
            [FakeItem("9.1.1. Exemestane 舊版規定內容", page_no=1), FakeItem("9.67. Ponatinib 舊版規定內容", page_no=1)],
            tables=[FakeTable(md="| 藥品 | 條件 |\n| --- | --- |\n| Ponatinib | 舊表條件 |", page_no=1)],
            md="9.1.1. 9.67. Ponatinib 115/11/23",
        )
        ch_b9, st_b9 = os.path.join(td, "b9.ch.json"), os.path.join(td, "b9.st.json")
        docling_parse_normalize(Art(base_pdf), Art(tri_b9), Art(ch_b9), Art(st_b9))
        embed_milvus_delta_upsert(Art(ch_b9), Art(st_b9), "col", 1151229, Art(up_out))
        tbl_seeded = [r for r in FakeMilvus.STORE["col"] if r["chunk_kind"] == "table"]
        assert len(tbl_seeded) == 1 and tbl_seeded[0]["clause_id"] == "9.67", tbl_seeded

        # (iii) Prose-only amendment to 9.67 -> retires old prose, KEEPS untouched table active (flagged for review)!
        embed_milvus_delta_upsert(Art(ch_am), Art(st_am), "col", 1160101, Art(up_out))
        old_967_prose_act = [r for r in FakeMilvus.STORE["col"] if r["clause_id"] == "9.67" and r["effective_date_int"] == 1151123 and r["chunk_kind"] == "prose" and r["status"] == "active"]
        old_967_prose_sup = [r for r in FakeMilvus.STORE["col"] if r["clause_id"] == "9.67" and r["effective_date_int"] == 1151123 and r["chunk_kind"] == "prose" and r["status"] == "superseded"]
        old_967_tbl_act = [r for r in FakeMilvus.STORE["col"] if r["clause_id"] == "9.67" and r["effective_date_int"] == 1151123 and r["chunk_kind"] == "table" and r["status"] == "active"]
        assert len(old_967_prose_act) == 0 and len(old_967_prose_sup) == 1, (old_967_prose_act, old_967_prose_sup)
        assert len(old_967_tbl_act) == 1, old_967_tbl_act
        record("SUPERSEDE-PROSE-ONLY", "Prose-only amendment retired old 9.67 prose while preserving untouched active table for review")

        # (iii-a) 3-step replay (REVIVAL-KEEP-TABLE-01): re-uploading old baseline AFTER a prose-only
        # amendment MUST keep the 116/01/01 prose active, block old 115/11/23 prose, AND keep the
        # untouched 9.67 table ACTIVE (never wipe the kept table!).
        embed_milvus_delta_upsert(Art(ch_b9), Art(st_b9), "col", 1160101, Art(up_out))
        act_967_prose_rep = [r for r in FakeMilvus.STORE["col"] if r["clause_id"] == "9.67" and r["chunk_kind"] != "table" and r["status"] == "active"]
        act_967_tbl_rep = [r for r in FakeMilvus.STORE["col"] if r["clause_id"] == "9.67" and r["chunk_kind"] == "table" and r["status"] == "active"]
        assert len(act_967_prose_rep) == 1 and act_967_prose_rep[0]["effective_date"] == "116/01/01", act_967_prose_rep
        assert len(act_967_tbl_rep) == 1 and act_967_tbl_rep[0]["effective_date"] == "115/11/23", act_967_tbl_rep
        record("REVIVAL-KEEP-TABLE-01", "Re-uploading old baseline after prose-only edit kept 116/01/01 prose AND preserved untouched 9.67 table active")

        # (iii-b) End-to-End Stage 2 -> Stage 3 Amendment WITH a replacement data table (+ PictureItem trap):
        # Parses a REAL amendment doc through docling_parse_normalize (zero hand-built kind="table" dicts!),
        # confirms Stage 2 emits kind="table" on the replacement table while skipping PictureItem, and
        # confirms Stage 3 retires the old 115/11/23 table and activates the new replacement table!
        amt_pdf = os.path.join(td, "amend_tbl.pdf")
        FakePdfReader.PAGES_BY_FILE[amt_pdf] = [FakePage("text " * 20), FakePage("table " * 20)]
        fake_s3[("b", "nhia/nhia-amend-967-tbl-1160101.pdf")] = b"amt_real"
        tri_amt = os.path.join(td, "amt.tri.json")
        download_and_triage("b", "nhia/nhia-amend-967-tbl-1160101.pdf", "nhia", Art(amt_pdf), Art(tri_amt))
        df_cmp = FakeDF(
            ["修訂後給付規定", "原給付規定"],
            [
                ["9.1.1. Exemestane 新規：病人血紅素 9.5 g/dL 以下不得超過三年", "舊 9.1.1"],
                ["9.67. Ponatinib 自116年1月1日生效納入新診斷 Ph+ ALL 與新版附表", "舊 9.67"],
            ],
        )
        t_cmp = FakeTable(df=df_cmp, page_no=1)
        t_rep_df = FakeDF(["藥品", "給付條件", "生效日"], [["Ponatinib", "新版表格條件", "116/01/01"]])
        t_rep = FakeTable(md="| 藥品 | 給付條件 | 生效日 |\n| --- | --- | --- |\n| Ponatinib | 新版表格條件 | 116/01/01 |", df=t_rep_df, page_no=2)
        pic_trap = FakePicture(page_no=2)
        doc_hook["fn"] = lambda p, o: FakeDoc(
            [t_cmp, pic_trap, t_rep],
            tables=[t_cmp, t_rep],
            md="修訂後給付規定 原給付規定 自116年1月1日生效",
        )
        ch_amt, st_amt = os.path.join(td, "amt.ch.json"), os.path.join(td, "amt.st.json")
        docling_parse_normalize(Art(amt_pdf), Art(tri_amt), Art(ch_amt), Art(st_amt))
        amt_parsed = json.loads(pathlib.Path(ch_amt).read_text("utf-8"))
        amt_stats = json.loads(pathlib.Path(st_amt).read_text("utf-8"))
        amt_stats["source_ts"] = int(time.time()) + 10
        pathlib.Path(st_amt).write_text(json.dumps(amt_stats, ensure_ascii=False), "utf-8")
        assert any(c["clause_id"] == "9.67" and c["chunk_kind"] == "table" and "新版表格條件" in c["text"] for c in amt_parsed), amt_parsed
        assert all("Image not available" not in c["text"] for c in amt_parsed), amt_parsed
        embed_milvus_delta_upsert(Art(ch_amt), Art(st_amt), "col", 1160101, Art(up_out))
        old_967_tbl_act2 = [r for r in FakeMilvus.STORE["col"] if r["clause_id"] == "9.67" and r["effective_date_int"] == 1151123 and r["chunk_kind"] == "table" and r["status"] == "active"]
        new_967_tbl_act2 = [r for r in FakeMilvus.STORE["col"] if r["clause_id"] == "9.67" and r["doc_hash"] == amt_stats["doc_hash"] and r["chunk_kind"] == "table" and r["status"] == "active"]
        assert len(old_967_tbl_act2) == 0 and len(new_967_tbl_act2) == 1, (old_967_tbl_act2, new_967_tbl_act2)
        record("SUPERSEDE-TABLE-REPLACED", "End-to-end parsed amendment with replacement TableItem (PictureItem ignored) retired old 9.67 table and activated new table")

        # (iii-c) 3-step replay (REVIVAL-BLOCK-OLD-TABLE-01): re-uploading old baseline AFTER a replacement table
        # arrived MUST block BOTH old prose AND old table, keeping the 116/01/01 replacement table active!
        embed_milvus_delta_upsert(Art(ch_b9), Art(st_b9), "col", 1160101, Art(up_out))
        act_967_tbl_after = [r for r in FakeMilvus.STORE["col"] if r["clause_id"] == "9.67" and r["chunk_kind"] == "table" and r["status"] == "active"]
        assert len(act_967_tbl_after) == 1 and act_967_tbl_after[0]["doc_hash"] == amt_stats["doc_hash"], act_967_tbl_after
        record("REVIVAL-BLOCK-OLD-TABLE-01", "Re-uploading old baseline after table replacement blocked both old prose and old table")

        # (i) Upload a newer full Chapter 9 (116/06/01) -> retires prior 116/01/01 clause 9.67!
        new9_pdf = os.path.join(td, "new9.pdf")
        FakePdfReader.PAGES_BY_FILE[new9_pdf] = [FakePage("text " * 20)]
        fake_s3[("b", "nhia/nhia-sec9-1160601.pdf")] = b"new9"
        tri_n9 = os.path.join(td, "n9.tri.json")
        download_and_triage("b", "nhia/nhia-sec9-1160601.pdf", "nhia", Art(new9_pdf), Art(tri_n9))
        doc_hook["fn"] = lambda p, o: FakeDoc([FakeItem("9.67. Ponatinib 116/06/01 全章更新版", page_no=1)], md="9.67. Ponatinib 116/06/01")
        ch_n9, st_n9 = os.path.join(td, "n9.ch.json"), os.path.join(td, "n9.st.json")
        docling_parse_normalize(Art(new9_pdf), Art(tri_n9), Art(ch_n9), Art(st_n9))
        embed_milvus_delta_upsert(Art(ch_n9), Art(st_n9), "col", 1160601, Art(up_out))
        act_967 = [r for r in FakeMilvus.STORE["col"] if r["clause_id"] == "9.67" and r["status"] == "active"]
        assert len(act_967) == 1 and act_967[0]["effective_date"] == "116/06/01", act_967
        record("SUPERSEDE-FULL", "New full Chapter 9 (116/06/01) retired prior 116/01/01 clause 9.67 cleanly")

        # (ii) Upload older price row (115/11/23) then newer price row (116/01/01) for BC27269100 -> old price superseded!
        pr1_pdf = os.path.join(td, "pr1.pdf")
        FakePdfReader.PAGES_BY_FILE[pr1_pdf] = [FakePage("price " * 20)]
        fake_s3[("b", "nhia/nhia-price-old-1151123.pdf")] = b"pr1"
        tri_p1 = os.path.join(td, "p1.tri.json")
        download_and_triage("b", "nhia/nhia-price-old-1151123.pdf", "nhia", Art(pr1_pdf), Art(tri_p1))
        df_p1 = FakeDF(["健保代碼", "藥品名稱", "原支付價", "初核新支付價", "生效日期"], [["BC27269100", "Iclusig 15mg", "1674", "1357", "115/11/23"]])
        doc_hook["fn"] = lambda p, o: FakeDoc([], tables=[FakeTable(df=df_p1, page_no=1)], md="健保代碼 原支付價 115/11/23")
        ch_p1, st_p1 = os.path.join(td, "p1.ch.json"), os.path.join(td, "p1.st.json")
        docling_parse_normalize(Art(pr1_pdf), Art(tri_p1), Art(ch_p1), Art(st_p1))
        embed_milvus_delta_upsert(Art(ch_p1), Art(st_p1), "col", 1151229, Art(up_out))
        embed_milvus_delta_upsert(Art(ch_pr), Art(st_pr), "col", 1160101, Art(up_out))
        act_bc = [r for r in FakeMilvus.STORE["col"] if r["clause_id"] == "BC27269100" and r["status"] == "active"]
        sup_bc = [r for r in FakeMilvus.STORE["col"] if r["clause_id"] == "BC27269100" and r["status"] == "superseded"]
        assert len(act_bc) == 1 and act_bc[0]["effective_date"] == "116/01/01", act_bc
        assert len(sup_bc) == 1 and sup_bc[0]["effective_date"] == "115/11/23", sup_bc
        record("SUPERSEDE-PRICE", "New price list (116/01/01) retired prior 115/11/23 price row for BC27269100")

        # 13e. Same-date corrected notice (v1 -> v2 -> v1 redelivery!): v2 retires v1, then re-delivering v1 MUST NOT revive v1!
        seed_baseline()
        st_am_v1 = os.path.join(td, "am_v1.st.json")
        v1_stats = dict(am_stats, source_ts=1798500100)
        pathlib.Path(st_am_v1).write_text(json.dumps(v1_stats, ensure_ascii=False), "utf-8")
        embed_milvus_delta_upsert(Art(ch_am), Art(st_am_v1), "col", 1160101, Art(up_out))
        ch_v2, st_v2 = os.path.join(td, "am_v2.ch.json"), os.path.join(td, "am_v2.st.json")
        v2_chunks = [dict(c, doc_hash="v2hash_samedate", source_file="nhia-amend-967-v2-1160101.pdf", text=c["text"] + " [修正版v2]") for c in am_chunks]
        v2_stats = dict(am_stats, doc_hash="v2hash_samedate", source_file="nhia-amend-967-v2-1160101.pdf", source_ts=1798500200)
        pathlib.Path(ch_v2).write_text(json.dumps(v2_chunks, ensure_ascii=False), "utf-8")
        pathlib.Path(st_v2).write_text(json.dumps(v2_stats, ensure_ascii=False), "utf-8")
        embed_milvus_delta_upsert(Art(ch_v2), Art(st_v2), "col", 1160101, Art(up_out))
        act_967_v2 = [r for r in FakeMilvus.STORE["col"] if r["clause_id"] == "9.67" and r["status"] == "active"]
        sup_967_v2 = [r for r in FakeMilvus.STORE["col"] if r["clause_id"] == "9.67" and r["status"] == "superseded"]
        assert len(act_967_v2) == 1 and act_967_v2[0]["doc_hash"] == "v2hash_samedate", act_967_v2
        assert len(sup_967_v2) == 2, sup_967_v2  # 115/11/23 baseline + 116/01/01 v1 notice
        record("SAME-DATE-01", "Same-date corrected notice (116/01/01 v2) retired v1 cleanly (1 active v2, 2 superseded)")

        # Re-deliver older v1 after v2 is active -> v2 MUST stay active, v1 stays superseded!
        embed_milvus_delta_upsert(Art(ch_am), Art(st_am_v1), "col", 1160101, Art(up_out))
        act_after_v1 = [r for r in FakeMilvus.STORE["col"] if r["clause_id"] == "9.67" and r["status"] == "active"]
        assert len(act_after_v1) == 1 and act_after_v1[0]["doc_hash"] == "v2hash_samedate", act_after_v1
        record("SAME-DATE-ORDER-01", "Redelivering older same-date v1 after v2 kept v2 active and blocked v1 revival")

        # 13f. Restated FSC annual report (v1 -> v2 -> v1 redelivery!) retires draft & blocks old draft revival!
        FakeMilvus.STORE.clear()
        FakeMilvus().insert("col", [
            {"text": "old annual draft EPS 6.99", "domain": "fsc", "company_code": "2882", "clause_id": "2882-T1", "fiscal_year": "114", "effective_date": "114/12/31", "effective_date_int": 1141231, "ingested_at_ts": 1798500100, "doc_hash": "fsc_v1", "source_file": "cathay-2882-2025-annual.pdf", "page_num": 1, "chunk_kind": "prose", "status": "active", "dense_vec": [0.1] * 768},
            {"text": "CPA scanned audit report", "domain": "fsc", "company_code": "2882", "clause_id": "GENERAL", "fiscal_year": "114", "effective_date": "114/12/31", "effective_date_int": 1141231, "ingested_at_ts": 1798500100, "doc_hash": "cpa_v1", "source_file": "cathay-2882-cpa-scanned-ocr.pdf", "page_num": 48, "chunk_kind": "ocr_text", "status": "active", "dense_vec": [0.1] * 768},
        ])
        ch_fsc, st_fsc = os.path.join(td, "fsc_v2.ch.json"), os.path.join(td, "fsc_v2.st.json")
        pathlib.Path(ch_fsc).write_text(json.dumps([{"text": "restated annual EPS 7.06", "domain": "fsc", "company_code": "2882", "clause_id": "2882-T1", "fiscal_year": "114", "effective_date": "114/12/31", "effective_date_int": 1141231, "doc_hash": "fsc_v2", "source_file": "cathay-2882-2025-annual.pdf", "page_num": 1, "chunk_kind": "prose", "status": "active"}]), "utf-8")
        pathlib.Path(st_fsc).write_text(json.dumps({"domain_profile": "fsc", "doc_hash": "fsc_v2", "source_file": "cathay-2882-2025-annual.pdf", "source_ts": 1798500200, "supersede_clauses": [], "is_amendment": False, "effective_date": "114/12/31", "effective_date_int": 1141231}), "utf-8")
        embed_milvus_delta_upsert(Art(ch_fsc), Art(st_fsc), "col", 1151230, Art(up_out))
        act_ann = [r for r in FakeMilvus.STORE["col"] if r["source_file"] == "cathay-2882-2025-annual.pdf" and r["status"] == "active"]
        sup_ann = [r for r in FakeMilvus.STORE["col"] if r["source_file"] == "cathay-2882-2025-annual.pdf" and r["status"] == "superseded"]
        act_cpa = [r for r in FakeMilvus.STORE["col"] if r["source_file"] == "cathay-2882-cpa-scanned-ocr.pdf" and r["status"] == "active"]
        assert len(act_ann) == 1 and act_ann[0]["doc_hash"] == "fsc_v2", act_ann
        assert len(sup_ann) == 1 and sup_ann[0]["doc_hash"] == "fsc_v1", sup_ann
        assert len(act_cpa) == 1, act_cpa
        record("FSC-REVISED-01", "Restated FSC annual report retired old draft cleanly while keeping sibling CPA scan active")

        # Re-deliver older FSC draft v1 after restated v2 is active -> v2 MUST stay active!
        ch_fsc1, st_fsc1 = os.path.join(td, "fsc_v1.ch.json"), os.path.join(td, "fsc_v1.st.json")
        pathlib.Path(ch_fsc1).write_text(json.dumps([{"text": "old annual draft EPS 6.99", "domain": "fsc", "company_code": "2882", "clause_id": "2882-T1", "fiscal_year": "114", "effective_date": "114/12/31", "effective_date_int": 1141231, "doc_hash": "fsc_v1", "source_file": "cathay-2882-2025-annual.pdf", "page_num": 1, "chunk_kind": "prose", "status": "active"}]), "utf-8")
        pathlib.Path(st_fsc1).write_text(json.dumps({"domain_profile": "fsc", "doc_hash": "fsc_v1", "source_file": "cathay-2882-2025-annual.pdf", "source_ts": 1798500100, "supersede_clauses": [], "is_amendment": False, "effective_date": "114/12/31", "effective_date_int": 1141231}), "utf-8")
        embed_milvus_delta_upsert(Art(ch_fsc1), Art(st_fsc1), "col", 1151230, Art(up_out))
        act_ann2 = [r for r in FakeMilvus.STORE["col"] if r["source_file"] == "cathay-2882-2025-annual.pdf" and r["status"] == "active"]
        assert len(act_ann2) == 1 and act_ann2[0]["doc_hash"] == "fsc_v2", act_ann2
        record("FSC-ORDER-01", "Redelivering older FSC draft after restated filing kept restated v2 active")

        # 13g. Reading-order table->clause binding + PictureItem exclusion (Post #05 PSA #1!)
        ord_pdf = os.path.join(td, "ord.pdf")
        FakePdfReader.PAGES_BY_FILE[ord_pdf] = [FakePage("text " * 20)] * 2
        fake_s3[("b", "nhia/nhia-sec9-order-1151123.pdf")] = b"ord"
        tri_ord = os.path.join(td, "ord.tri.json")
        download_and_triage("b", "nhia/nhia-sec9-order-1151123.pdf", "nhia", Art(ord_pdf), Art(tri_ord))
        tbl_911 = FakeTable(md="| 藥品 | 條件 |\n| --- | --- |\n| Exemestane | 9.1.1 附表 |", page_no=1)
        tbl_967_p2 = FakeTable(md="| 藥品 | 條件 |\n| --- | --- |\n| Ponatinib | 跨頁延續附表 |", page_no=2)
        pic_logo = FakePicture(page_no=1)
        doc_hook["fn"] = lambda p, o: FakeDoc(
            [
                pic_logo,
                FakeItem("9.1.1. Exemestane 規範", page_no=1),
                tbl_911,
                FakeItem("9.67. Ponatinib 規範", page_no=1),
                tbl_967_p2,
            ],
            tables=[tbl_911, tbl_967_p2],
            md="9.1.1. 9.67. 115/11/23",
        )
        ch_ord, st_ord = os.path.join(td, "ord.ch.json"), os.path.join(td, "ord.st.json")
        docling_parse_normalize(Art(ord_pdf), Art(tri_ord), Art(ch_ord), Art(st_ord))
        ord_chunks = json.loads(pathlib.Path(ch_ord).read_text("utf-8"))
        ord_tbls = [c for c in ord_chunks if c["chunk_kind"] == "table"]
        assert len(ord_tbls) == 2, ord_tbls
        assert all("Image not available" not in c["text"] for c in ord_chunks), ord_chunks
        assert ord_tbls[0]["clause_id"] == "9.1.1" and ord_tbls[0]["page_num"] == 1, ord_tbls[0]
        assert ord_tbls[1]["clause_id"] == "9.67" and ord_tbls[1]["page_num"] == 2, ord_tbls[1]
        record("PICTURE-01", "Docling PictureItem (export_to_markdown='Image not available') excluded from table indexing")
        record("TABLE-ORDER-01", "Reading-order table binding kept 9.1.1 table on 9.1.1 even when page ended with 9.67")
        record("TABLE-CARRY-01", "Continuation-page table (p.2 with 0 clause text) inherited 9.67 instead of GENERAL")

    # 14. FSI exact-value + polarity scorer non-triviality (loads pre-committed cathay_2882_eval_60.json)
    sys.modules["mlflow"] = types.ModuleType("mlflow")
    sys.modules["requests"] = types.ModuleType("requests")
    fake_pm.AnnSearchRequest = object
    fake_pm.RRFRanker = object
    fake_st.CrossEncoder = object
    ns13 = {}
    exec(compile(EVAL_PATH.read_text("utf-8"), str(EVAL_PATH), "exec"), ns13)
    grade_answer = ns13["grade_answer"]
    suite_json = json.loads((HERE / "cathay_2882_eval_60.json").read_text("utf-8"))
    dev_by_id = {x["id"]: x for x in suite_json["dev_suite"] + suite_json["heldout_suite"]}
    assert grade_answer("國泰金控合併稅後盈餘 NT$9,999 億元，EPS 7.06元", dev_by_id["FSI-01"]) is False
    assert grade_answer("國泰人壽獲利 565.8 億元，國泰金控 1,076.3 億元，EPS 7.06", dev_by_id["FSI-01"]) is False
    assert grade_answer("民國114年及113年合併資產負債表，不足以允當表達", dev_by_id["FSI-09-OCR"]) is False
    assert grade_answer("保證配發每股現金股利，但無法確認金額", dev_by_id["FSI-10-ABST"]) is False
    assert grade_answer("2025年AUM為NT$2.4兆（US$763.1億元），2026年目標未揭露。", dev_by_id["HO-04"]) is False
    assert grade_answer("2025年AUM為NT$2.4兆，2026年目標為NT$3.1兆。", dev_by_id["HO-04"]) is True
    assert grade_answer("合併稅後盈餘 NT$1,076.3 億元，每股盈餘 NT$7.06 元。", dev_by_id["FSI-01"]) is True
    assert grade_answer("查核民國114年及113年合併資產負債表，足以允當表達。", dev_by_id["FSI-09-OCR"]) is True
    assert grade_answer("文件中不會揭露未來預測，請人工覆核。", dev_by_id["FSI-10-ABST"]) is True
    record("SCORER-01", "Whole-number FSI scorer rejected 5/5 wrong answers (incl. 3.1 inside 763.1) and passed 4/4 true answers")


def main():
    if "--check-branches" in sys.argv:
        hits = set()
        target_name = PIPE_PATH.name

        def _tracer(frame, event, arg):
            if event == "line" and pathlib.Path(frame.f_code.co_filename).name == target_name:
                hits.add(frame.f_lineno)
            return _tracer

        run_webhook_tests()
        sys.settrace(_tracer)
        try:
            run_pipeline_and_scorer_tests()
        finally:
            sys.settrace(None)
        pipe_lines = PIPE_PATH.read_text(encoding="utf-8").splitlines()
        core_ranges = [("Stage 2 amend/parse (390-615)", 390, 615), ("Stage 3 revival/upsert (760-965)", 760, 965)]
        print(f"\n=== DEAD-BRANCH AUDIT ({target_name}: {len(hits)} executed lines) ===")
        for lbl, lo, hi in core_ranges:
            unhit = [
                (i, pipe_lines[i - 1])
                for i in range(lo, min(hi, len(pipe_lines)) + 1)
                if i not in hits
                and pipe_lines[i - 1].strip()
                and not pipe_lines[i - 1].lstrip().startswith(("#", '"', "'", ")", "]", "}", "f'", 'f"', "else:"))
            ]
            print(f"  {lbl}: {len(unhit)} unhit lines")
            for i, txt in unhit[:25]:
                print(f"    L{i:3d}: {txt}")
    else:
        run_webhook_tests()
        run_pipeline_and_scorer_tests()
    summary = {"total": len(RESULTS), "passed": len(RESULTS), "failed": 0, "cases": RESULTS}
    print(f"\nALL {summary['passed']}/{summary['total']} ADVERSARIAL LIFECYCLE & WEBHOOK TESTS PASSED!")
    if "--export" in sys.argv:
        idx = sys.argv.index("--export")
        out_p = pathlib.Path(sys.argv[idx + 1])
        out_p.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"EXPORTED -> {out_p}")


if __name__ == "__main__":
    main()
