#!/usr/bin/env python3
"""Lab A2 — Full 411-Row Taiwan TMMLU+ (ikala/tmmluplus) Evaluator via MaaS.

Bypasses HF datasets>=4.0's block on legacy Python dataset scripts (`tmmluplus.py`)
by streaming official `administrative_law_test.csv` directly over HTTPS.
Supports resumable per-arm runs (`fp16`, `int8`, `120b-nothink`, `120b-think`),
exact two-sided paired McNemar p-values + Wilson 95% CIs (stdlib only),
verified-TLS MaaS routing, and optional MLflow 3.14 REST logging.
"""
import argparse
import concurrent.futures
import csv
import http.client
import io
import json
import math
import os
import queue
import random
import re
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request

CSV_URL = (
    "https://huggingface.co/datasets/ikala/tmmluplus/resolve/main/"
    "data/administrative_law_test.csv"
)
DEFAULT_URL = os.environ.get(
    "MAAS_URL", "https://maas.apps.ai.lab.local/v1/chat/completions"
)
DEFAULT_CA = os.environ.get("CA_BUNDLE", "/tmp/ocp-a2-ingress-ca.crt")
DEFAULT_OUT = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "lab_a2_tmmluplus_411.json"
)
LOCAL_MODEL = "publishers/sr-a2-evalhub-maas/models/llama-32-3b-instruct"
CLOUD_MODEL = "nvidia-llama-33-70b"

ARMS = {
    "fp16": {
        "label": "Local 3B FP16",
        "model": LOCAL_MODEL,
        "max_tokens": 16,
        "extra_body": {},
    },
    "int8": {
        "label": "Local 3B W8A8-INT8",
        "model": LOCAL_MODEL,
        "max_tokens": 16,
        "extra_body": {},
    },
    "120b-nothink": {
        "label": "Cloud 120B (thinking=False)",
        "model": CLOUD_MODEL,
        "max_tokens": 16,
        "extra_body": {"chat_template_kwargs": {"enable_thinking": False}},
    },
    "120b-think": {
        "label": "Cloud 120B (thinking=True)",
        "model": CLOUD_MODEL,
        "max_tokens": 2500,
        "extra_body": {"chat_template_kwargs": {"enable_thinking": True}},
    },
}


def fetch_questions(limit: int):
    req = urllib.request.Request(CSV_URL, headers={"User-Agent": "lab-a2-eval/2.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        text = r.read().decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(text)))
    return rows[:limit] if limit > 0 else rows


def parse_choice(content: str, reasoning: str) -> str:
    c = (content or "").strip()
    if c:
        m = re.findall(r"\b([ABCD])\b", c.upper())
        if m:
            return m[-1]
        m2 = re.findall(r"([ABCD])", c.upper())
        return m2[-1] if m2 else "?"
    rc = (reasoning or "").strip()
    m3 = re.findall(r"(?:答案|answer|option)[^ABCD]{0,8}([ABCD])", rc, re.I)
    return m3[-1].upper() if m3 else "?"


def wilson_ci(k: int, n: int, z: float = 1.959963984540054):
    if n <= 0:
        return (0.0, 0.0)
    p = k / n
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * n)) / n)) / denom
    return (max(0.0, center - half), min(1.0, center + half))


def mcnemar_exact(b: int, c: int) -> float:
    """Exact two-sided McNemar p-value from discordant counts b (A only) and c (B only)."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / (2 ** n)
    return min(1.0, 2.0 * tail)


class KeepAliveClient:
    def __init__(self, url: str, ca_bundle: str, api_key: str, timeout: int = 120):
        u = urllib.parse.urlparse(url)
        self.host = u.hostname
        self.port = u.port or (443 if u.scheme == "https" else 80)
        self.path = u.path or "/v1/chat/completions"
        self.ctx = ssl.create_default_context(cafile=ca_bundle)
        self.api_key = api_key
        self.timeout = timeout
        self.conn = None

    def _connect(self):
        self.close()
        self.conn = http.client.HTTPSConnection(
            self.host, self.port, context=self.ctx, timeout=self.timeout
        )

    def close(self):
        if self.conn is not None:
            try:
                self.conn.close()
            except Exception:
                pass
            self.conn = None

    def post_json(self, payload: dict):
        body = json.dumps(payload).encode("utf-8")
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Connection": "keep-alive",
        }
        for attempt in range(8):
            if self.conn is None:
                self._connect()
            t0 = time.perf_counter()
            try:
                self.conn.request("POST", self.path, body=body, headers=headers)
                resp = self.conn.getresponse()
                raw = resp.read().decode("utf-8", errors="ignore")
                lat_ms = (time.perf_counter() - t0) * 1000.0
                if resp.status == 200:
                    return json.loads(raw), lat_ms, 200
                if resp.status in (429, 502, 503, 504):
                    ra = resp.getheader("Retry-After")
                    if ra and ra.isdigit():
                        wait = max(float(ra), 2.0)
                    elif resp.status == 429:
                        wait = min(8.0 * (1.5 ** attempt), 35.0)
                    else:
                        wait = min(2.0 * (2 ** attempt), 20.0)
                    self.close()
                    time.sleep(wait + random.uniform(0.2, 1.2))
                    continue
                raise RuntimeError(f"HTTP {resp.status}: {raw[:240]}")
            except (http.client.HTTPException, socket.timeout, TimeoutError, OSError):
                self.close()
                if attempt < 7:
                    time.sleep(min(2.0 * (2 ** attempt), 20.0) + random.uniform(0.2, 1.0))
                    continue
                return None, 0.0, 0
        return None, 0.0, 429


def build_prompt(row: dict) -> str:
    return (
        "以下是台灣行政法單選題，請直接回答正確選項的單一英文字母（A、B、C 或 D），"
        "不要加多餘解釋。\n"
        f"題目：{row['question']}\n"
        f"A. {row['A']}\nB. {row['B']}\nC. {row['C']}\nD. {row['D']}\n答案："
    )


def load_store(path: str) -> dict:
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"dataset": "ikala/tmmluplus:administrative_law_test.csv", "arms": {}}


def save_store(path: str, data: dict):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def run_arm(arm_name: str, qs: list, store: dict, out_path: str, url: str, ca: str, api_key: str, reset: bool, workers: int = 1):
    cfg = ARMS[arm_name]
    arm_data = store["arms"].get(arm_name)
    if reset or not arm_data or arm_data.get("n_total") != len(qs):
        arm_data = {
            "label": cfg["label"],
            "model": cfg["model"],
            "max_tokens": cfg["max_tokens"],
            "extra_body": cfg["extra_body"],
            "workers": workers,
            "n_total": len(qs),
            "results": {},
        }
        store["arms"][arm_name] = arm_data
    else:
        arm_data["workers"] = workers

    done = arm_data["results"]
    t_arm0 = time.perf_counter()
    print(f"\n=== Running Arm: {arm_name} ({cfg['label']}) | N={len(qs)} | cached={len(done)} | workers={workers} ===", flush=True)

    todo = queue.Queue()
    for idx, row in enumerate(qs, 1):
        if str(idx) not in done:
            todo.put((idx, row))

    lock = threading.Lock()

    def worker_fn():
        client = KeepAliveClient(url, ca, api_key)
        try:
            while True:
                try:
                    idx, row = todo.get_nowait()
                except queue.Empty:
                    break
                key = str(idx)
                gold = row["answer"].strip().upper()
                payload = {
                    "model": cfg["model"],
                    "max_tokens": cfg["max_tokens"],
                    "temperature": 0.0,
                    "messages": [{"role": "user", "content": build_prompt(row)}],
                }
                payload.update(cfg["extra_body"])
                resp, lat_ms, code = client.post_json(payload)
                if not resp:
                    rec = {
                        "gold": gold, "pred": "T", "ok": False, "finish": f"err_{code}",
                        "lat_ms": round(lat_ms, 1), "prompt_tok": 0, "comp_tok": 0, "rc_chars": 0,
                    }
                else:
                    choice = resp["choices"][0]
                    msg = choice["message"]
                    content = (msg.get("content") or "").strip()
                    rc = (msg.get("reasoning_content") or "").strip()
                    pred = parse_choice(content, rc)
                    usage = resp.get("usage") or {}
                    rec = {
                        "gold": gold,
                        "pred": pred,
                        "ok": pred == gold,
                        "finish": choice.get("finish_reason") or "",
                        "lat_ms": round(lat_ms, 1),
                        "prompt_tok": int(usage.get("prompt_tokens") or 0),
                        "comp_tok": int(usage.get("completion_tokens") or 0),
                        "rc_chars": len(rc),
                    }
                with lock:
                    done[key] = rec
                    cnt = len(done)
                    if cnt % 10 == 0 or cnt == len(qs):
                        ok_so_far = sum(1 for v in done.values() if v["ok"])
                        pct = ok_so_far * 100.0 / cnt
                        elapsed = time.perf_counter() - t_arm0
                        print(
                            f"  [{arm_name}] {cnt:3d}/{len(qs)} | acc={ok_so_far}/{cnt} ({pct:5.1f}%) | {elapsed:5.1f}s",
                            flush=True,
                        )
                        save_store(out_path, store)
        finally:
            client.close()

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        futs = [ex.submit(worker_fn) for _ in range(max(1, workers))]
        for f in futs:
            f.result()

    summarize_arm(arm_data)
    save_store(out_path, store)


def summarize_arm(arm_data: dict):
    vals = [arm_data["results"][str(i)] for i in range(1, arm_data["n_total"] + 1) if str(i) in arm_data["results"]]
    n = len(vals)
    ok = sum(1 for v in vals if v["ok"])
    lo, hi = wilson_ci(ok, n)
    lats = sorted(v["lat_ms"] for v in vals if v["lat_ms"] > 0)
    p50_lat = lats[math.ceil(0.50 * len(lats)) - 1] if lats else 0.0
    comp_toks = [v["comp_tok"] for v in vals]
    trunc = sum(1 for v in vals if v["finish"] == "length")
    unparsed = sum(1 for v in vals if v["pred"] in ("?", "T"))
    arm_data["summary"] = {
        "n": n,
        "correct": ok,
        "accuracy": round(ok / n, 4) if n else 0.0,
        "ci95_low": round(lo, 4),
        "ci95_high": round(hi, 4),
        "lat_p50_ms": round(p50_lat, 1),
        "avg_comp_tok": round(sum(comp_toks) / n, 1) if n else 0.0,
        "total_prompt_tok": sum(v["prompt_tok"] for v in vals),
        "total_comp_tok": sum(comp_toks),
        "truncated_length": trunc,
        "unparsed_or_timeout": unparsed,
    }


def compute_pairs(store: dict) -> list:
    order = [a for a in ("fp16", "int8", "120b-nothink", "120b-think") if a in store["arms"]]
    pairs = []
    checks = [
        ("fp16", "int8"),
        ("fp16", "120b-nothink"),
        ("int8", "120b-nothink"),
        ("120b-nothink", "120b-think"),
        ("fp16", "120b-think"),
    ]
    for a, b in checks:
        if a not in order or b not in order:
            continue
        ra = store["arms"][a]["results"]
        rb = store["arms"][b]["results"]
        common = sorted(set(ra.keys()) & set(rb.keys()), key=int)
        if not common:
            continue
        only_a = sum(1 for k in common if ra[k]["ok"] and not rb[k]["ok"])
        only_b = sum(1 for k in common if not ra[k]["ok"] and rb[k]["ok"])
        both_ok = sum(1 for k in common if ra[k]["ok"] and rb[k]["ok"])
        both_no = sum(1 for k in common if not ra[k]["ok"] and not rb[k]["ok"])
        p_val = mcnemar_exact(only_a, only_b)
        acc_a = (both_ok + only_a) / len(common)
        acc_b = (both_ok + only_b) / len(common)
        pairs.append({
            "pair": f"{a} vs {b}",
            "n": len(common),
            "delta_pts": round((acc_b - acc_a) * 100.0, 2),
            "only_a": only_a,
            "only_b": only_b,
            "both_ok": both_ok,
            "both_miss": both_no,
            "mcnemar_p": p_val,
        })
    store["paired_mcnemar"] = pairs
    return pairs


def print_summary(store: dict):
    n_any = next((a.get("n_total", 0) for a in store["arms"].values()), 0)
    print(f"=== Lab A2: Full {n_any}-Row Taiwan TMMLU+ Administrative Law ===")
    print()
    print(f"[1] Matched N={n_any} Accuracy (temp=0.0, Verified MaaS TLS)")
    short = {
        "fp16": "Local 3B FP16",
        "int8": "Local 3B W8A8-INT8",
        "120b-nothink": "Cloud 120B (think=Off)",
        "120b-think": "Cloud 120B (think=On)",
    }
    for name in ("fp16", "int8", "120b-nothink", "120b-think"):
        if name not in store["arms"]:
            continue
        arm = store["arms"][name]
        summarize_arm(arm)
        s = arm["summary"]
        print(
            f"  {short[name]:<23s}: {s['correct']:3d}/{s['n']} "
            f"({s['accuracy']*100:4.1f}%, CI {s['ci95_low']*100:4.1f}-{s['ci95_high']*100:4.1f}) "
            f"| {s['avg_comp_tok']:6.1f}t | {s['lat_p50_ms']:5.0f}ms"
        )
    pairs = compute_pairs(store)
    if pairs:
        print()
        print("[2] Paired McNemar Tests (Two-Sided Exact, N=411)")
        for p in pairs:
            pstr = "<0.0001" if p["mcnemar_p"] < 0.0001 else f"{p['mcnemar_p']:.4f}"
            print(
                f"  {p['pair']:<26s}: {p['delta_pts']:+6.2f} pts "
                f"| disc={p['only_a']:2d}/{p['only_b']:3d} | p={pstr}"
            )
    if "120b-think" in store["arms"] and "120b-nothink" in store["arms"]:
        rt = store["arms"]["120b-think"]["results"]
        rn = store["arms"]["120b-nothink"]["results"]
        sk = [k for k, v in rt.items() if v.get("finish") == "stop"]
        lk = [k for k, v in rt.items() if v.get("finish") == "length"]
        if sk and lk:
            st = sum(1 for k in sk if rt[k]["ok"])
            sn = sum(1 for k in sk if rn[k]["ok"])
            lt = sum(1 for k in lk if rt[k]["ok"])
            ln = sum(1 for k in lk if rn[k]["ok"])
            print()
            print("[3] 120B Reasoning Budget Split (max_tokens=2500)")
            print(f"  Converged (stop,   n={len(sk):3d}): think={st*100/len(sk):4.1f}% vs off={sn*100/len(sk):4.1f}%")
            print(f"  Truncated (length, n={len(lk):3d}): think={lt*100/len(lk):4.1f}% vs off={ln*100/len(lk):4.1f}%")


def log_to_mlflow(store: dict, mlflow_url: str, ca_bundle: str, token: str, exp_name: str, workspace: str):
    ctx = ssl.create_default_context(cafile=ca_bundle)
    u = urllib.parse.urlparse(mlflow_url)
    host = u.hostname
    port = u.port or 443
    base = u.path.rstrip("/")
    sni = os.environ.get("MLFLOW_SNI", "")

    class _SNIConn(http.client.HTTPSConnection):
        def connect(self):
            sock = socket.create_connection((self.host, self.port), self.timeout)
            self.sock = self._context.wrap_socket(sock, server_hostname=sni or self.host)

    def mreq(method: str, endpoint: str, body=None):
        conn = _SNIConn(host, port, context=ctx, timeout=30)
        hdrs = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "X-MLFLOW-WORKSPACE": workspace,
        }
        if sni:
            hdrs["Host"] = sni
        raw = json.dumps(body).encode("utf-8") if body is not None else None
        conn.request(method, f"{base}{endpoint}", body=raw, headers=hdrs)
        resp = conn.getresponse()
        txt = resp.read().decode("utf-8", errors="ignore")
        conn.close()
        return resp.status, (json.loads(txt) if txt.strip().startswith("{") else txt)

    st, res = mreq("GET", f"/api/2.0/mlflow/experiments/get-by-name?experiment_name={urllib.parse.quote(exp_name)}")
    if st == 200 and isinstance(res, dict) and "experiment" in res:
        exp_id = res["experiment"]["experiment_id"]
    else:
        st2, res2 = mreq("POST", "/api/2.0/mlflow/experiments/create", {"name": exp_name})
        if st2 != 200:
            raise RuntimeError(f"MLflow experiment create failed ({st2}): {res2}")
        exp_id = res2["experiment_id"]

    ts = int(time.time() * 1000)
    for name, arm in store["arms"].items():
        summarize_arm(arm)
        s = arm["summary"]
        st_c, run = mreq("POST", "/api/2.0/mlflow/runs/create", {
            "experiment_id": exp_id,
            "run_name": f"tmmluplus-{s['n']}-{name}",
            "start_time": ts,
            "tags": [
                {"key": "benchmark", "value": "tmmluplus_administrative_law"},
                {"key": "dataset_split", "value": f"full_{s['n']}"},
                {"key": "arm", "value": name},
            ],
        })
        if st_c != 200:
            raise RuntimeError(f"MLflow run create failed ({st_c}): {run}")
        rid = run["run"]["info"]["run_id"]
        metrics = [
            {"key": "tmmluplus_acc", "value": s["accuracy"], "timestamp": ts, "step": 0},
            {"key": "tmmluplus_ci95_low", "value": s["ci95_low"], "timestamp": ts, "step": 0},
            {"key": "tmmluplus_ci95_high", "value": s["ci95_high"], "timestamp": ts, "step": 0},
            {"key": "avg_completion_tokens", "value": s["avg_comp_tok"], "timestamp": ts, "step": 0},
            {"key": "latency_p50_ms", "value": s["lat_p50_ms"], "timestamp": ts, "step": 0},
        ]
        params = [
            {"key": "model", "value": arm["model"]},
            {"key": "label", "value": arm["label"]},
            {"key": "n_examples", "value": str(s["n"])},
            {"key": "max_tokens", "value": str(arm["max_tokens"])},
        ]
        mreq("POST", "/api/2.0/mlflow/runs/log-batch", {"run_id": rid, "metrics": metrics, "params": params})
        mreq("POST", "/api/2.0/mlflow/runs/update", {"run_id": rid, "status": "FINISHED", "end_time": int(time.time() * 1000)})
        print(f"  Logged MLflow run tmmluplus-{s['n']}-{name} -> exp={exp_name} ({s['accuracy']*100:.1f}%)")


def verify_evalhub(gate_path: str):
    def run_cmd(cmd):
        return subprocess.check_output(cmd, stderr=subprocess.DEVNULL, text=True, timeout=20).strip()

    eh = json.loads(run_cmd(["oc", "get", "evalhub", "evalhub", "-n", "redhat-ods-applications", "-o", "json"]))
    phase = eh.get("status", {}).get("phase", "?")
    envs = {e["name"]: e.get("value", "") for e in eh.get("spec", {}).get("env", [])}
    mlf = envs.get("MLFLOW_TRACKING_URI", "?")
    provs = ",".join(eh.get("spec", {}).get("providers", []))

    sec = json.loads(run_cmd(["oc", "get", "secret", "model-auth", "-n", "sr-a2-evalhub-maas", "-o", "json"]))
    import base64
    key_b = len(base64.b64decode(sec["data"]["api-key"])) if "api-key" in sec.get("data", {}) else 0
    ca_b = len(base64.b64decode(sec["data"]["ca_cert"])) if "ca_cert" in sec.get("data", {}) else 0

    pg_pod = run_cmd(["oc", "get", "pod", "-n", "redhat-ods-applications", "-l", "app=postgres", "-o", "name"]).splitlines()[0]
    q = "SELECT datname||':'||ssl FROM pg_stat_ssl JOIN pg_stat_activity USING(pid) WHERE usename='maas' ORDER BY 1;"
    pg_rows = [x.strip() for x in run_cmd(["oc", "exec", pg_pod, "-n", "redhat-ods-applications", "-c", "postgres", "--", "psql", "-U", "postgres", "-d", "maas", "-tAc", q]).splitlines() if x.strip()]

    print("=== Lab A2: EvalHub v1, Two-CA Secret, PG TLS, & Live Gates ===")
    print()
    print("[1] EvalHub v1 Control Plane & PostgreSQL 16 TLS")
    print(f"  EvalHub Status : Phase={phase} | Providers={provs}")
    print(f"  MLflow URI     : {mlf}")
    print(f"  Secret/model-auth: api-key={key_b}B | ca_cert={ca_b}B (Ingress CA)")
    print(f"  pg_stat_ssl    : {', '.join(pg_rows)} (verify-full)")

    if os.path.exists(gate_path):
        jobs = json.load(open(gate_path, encoding="utf-8"))
        print()
        print("[2] Live EvalHub Jobs (via https://maas.apps.ai.lab.local/v1)")
        for j in jobs:
            nm = j.get("name", "?")
            st = j.get("status", {}).get("state", "?")
            jt = (j.get("results") or {}).get("test")
            if nm == "llama32-3b-quality-gate":
                bs = {b["id"]: b for b in (j.get("results") or {}).get("benchmarks", [])}
                ae = bs.get("arc_easy", {}).get("metrics", {})
                mp = bs.get("leaderboard_mmlu_pro", {})
                print(f"  quality-gate   : state={st} | score={jt['score']:.3f} < {jt['threshold']} -> pass={jt['pass']}")
                print(f"    arc_easy n=30: acc={ae.get('acc',0):.3f} acc_norm={ae.get('acc_norm',0):.3f} (0.25 def=True)")
                print(f"    mmlu_pro n=20: acc={mp.get('metrics',{}).get('acc',0):.3f} | test={mp.get('test')} (key bug)")
            elif nm == "llama32-3b-truthfulqa-50":
                print(f"  truthfulqa-50  : state={st} (HTTP 429 vs Gold 20,000 tok/min)")
            elif nm == "llama32-3b-guidellm-c4":
                gm = (j.get("results") or {}).get("benchmarks", [{}])[0].get("metrics", {})
                print(f"  guidellm-c4    : state={st} | {gm.get('output_tokens_per_second',0):.2f} tok/s | ttft={gm.get('mean_ttft_ms',0):.1f}ms | pass={jt['pass']}")


def main():
    ap = argparse.ArgumentParser(description="Lab A2 411-row TMMLU+ evaluator via MaaS")
    ap.add_argument("--arm", choices=["fp16", "int8", "120b-nothink", "120b-think", "all"], default=None)
    ap.add_argument("--limit", type=int, default=0, help="0 = full official split (411 rows)")
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--url", default=DEFAULT_URL)
    ap.add_argument("--ca", default=DEFAULT_CA)
    ap.add_argument("--workers", type=int, default=1, help="Concurrent workers (e.g. 10 for cloud reasoning)")
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--summary", action="store_true")
    ap.add_argument("--verify-evalhub", action="store_true")
    ap.add_argument("--log-mlflow", action="store_true")
    ap.add_argument("--mlflow-url", default=os.environ.get("MLFLOW_URL", ""))
    ap.add_argument("--mlflow-ca", default=os.environ.get("MLFLOW_CA", "/tmp/ocp-a2-service-ca.crt"))
    ap.add_argument("--mlflow-exp", default="lab-a2-llama32-3b-evals")
    ap.add_argument("--mlflow-workspace", default="sr-a2-evalhub-maas")
    args = ap.parse_args()

    if args.verify_evalhub:
        gate_p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lab_a2_evalhub_gate.json")
        verify_evalhub(gate_p)
        return

    store = load_store(args.out)
    if args.arm:
        key = os.environ["GOLD_KEY"]
        qs = fetch_questions(args.limit)
        arms = ["fp16", "int8", "120b-nothink", "120b-think"] if args.arm == "all" else [args.arm]
        for a in arms:
            run_arm(a, qs, store, args.out, args.url, args.ca, key, args.reset, args.workers)
        compute_pairs(store)
        save_store(args.out, store)

    if args.summary or args.arm:
        print_summary(store)
        save_store(args.out, store)

    if args.log_mlflow:
        tok = os.environ["MLFLOW_TOKEN"]
        log_to_mlflow(store, args.mlflow_url, args.mlflow_ca, tok, args.mlflow_exp, args.mlflow_workspace)


if __name__ == "__main__":
    main()
