#!/usr/bin/env python3
"""Lab A2 — Controlled MaaS Streaming, Early-Disconnect, & Noisy-Neighbor Suite.

Verifies over OpenShift Ingress CA (--cacert, strict TLS verification):
  1. Streaming token accounting (`stream: true`, NO client stream_options)
     on local 3B backend (`200 -> 429`).
  2. Early client disconnect probe (10x Free streams closed after 20 SSE chunks)
     testing whether trailing-edge token accounting catches mid-stream aborts.
  3. Access control (`403`) & non-empty external reasoning-model reply (`content`
     + `finish_reason`).
  4. 3-Arm Noisy-Neighbor Isolation (persistent keep-alive TLS, timestamped,
     Free flood isolated in a separate OS subprocess to remove Python GIL bias):
       - Arm 1: Gold Solo baseline (n=15, max_tokens=40)
       - Arm 2: Gold vs Pre-Exhausted Free Flood (0 Free 200s, 100% 429 edge)
       - Arm 3: Gold vs Window-Reset Free Flood (timestamped 200 overshoot)
  5. `--verify`: Live cluster proof (IPP label, CVE-2026-13717 Gateway Selector,
     live Secret/maas-db-config sslmode, pg_stat_ssl, and pg_hba hostnossl).
"""
import argparse
import base64
import concurrent.futures
import http.client
import json
import math
import os
import ssl
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.parse

DEFAULT_URL = "https://maas.apps.ai.lab.local/v1/chat/completions"
DEFAULT_LOCAL = "publishers/sr-a2-evalhub-maas/models/llama-32-3b-instruct"
DEFAULT_CLOUD = "nvidia-llama-33-70b"
DEFAULT_CA = "/tmp/ocp-a2-ingress-ca.crt"

GOLD_PROMPTS = [
    "Explain why token rate limits protect shared GPUs in 2 sentences.",
    "Summarize Kubernetes Gateway API vs OpenShift Route in 2 sentences.",
    "Describe why trailing-edge token accounting can overshoot under bursts.",
    "Explain how ExternalModel aliases decouple apps from vendor retirements.",
    "State two benefits of OpenShift Service CA TLS for internal Postgres.",
]


def ensure_ca_bundle(ca_path: str) -> str:
    if os.path.exists(ca_path) and os.path.getsize(ca_path) > 0:
        return ca_path
    out = subprocess.check_output(
        [
            "oc", "get", "cm", "default-ingress-cert",
            "-n", "openshift-config-managed", "-o", "json",
        ],
        text=True,
    )
    bundle = json.loads(out)["data"]["ca-bundle.crt"]
    with open(ca_path, "w", encoding="utf-8") as fh:
        fh.write(bundle)
    return ca_path


def make_ctx(ca_path: str, url: str = "https://") -> ssl.SSLContext:
    if url.startswith("http://"):
        return None
    return ssl.create_default_context(cafile=ca_path)


def open_conn(url: str, ctx: ssl.SSLContext, timeout: float = 90.0):
    parsed = urllib.parse.urlparse(url)
    host = parsed.hostname
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if parsed.scheme == "https":
        return http.client.HTTPSConnection(host, port, context=ctx, timeout=timeout), parsed.path or "/"
    return http.client.HTTPConnection(host, port, timeout=timeout), parsed.path or "/"


def post_json(
    url: str,
    ctx: ssl.SSLContext,
    api_key: str,
    payload: dict,
    timeout: float = 90.0,
    conn=None,
    abort_after_chunks: int = 0,
) -> dict:
    own_conn = conn is None
    if own_conn:
        conn, path = open_conn(url, ctx, timeout=timeout)
    else:
        path = urllib.parse.urlparse(url).path or "/"
    body = json.dumps(payload).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Connection": "close" if (own_conn or abort_after_chunks > 0) else "keep-alive",
    }
    t0 = time.perf_counter()
    try:
        conn.request("POST", path, body=body, headers=headers)
        resp = conn.getresponse()
        status = resp.status
        if not payload.get("stream"):
            raw = resp.read().decode("utf-8", errors="replace")
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            data = {}
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                pass
            return {
                "http": status,
                "elapsed_ms": round(elapsed_ms, 1),
                "ttft_ms": round(elapsed_ms, 1),
                "data": data,
                "raw": raw[:200],
            }

        if status != 200:
            raw = resp.read().decode("utf-8", errors="replace")
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            return {
                "http": status,
                "elapsed_ms": round(elapsed_ms, 1),
                "ttft_ms": None,
                "usage": None,
                "finish_reason": None,
                "content": "",
                "chunks": 0,
                "raw": raw[:200],
            }

        ttft_ms = None
        usage = None
        finish_reason = None
        chunks = []
        aborted = False
        while True:
            raw_line = resp.readline()
            if not raw_line:
                break
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line.startswith("data: "):
                continue
            item = line[6:]
            if item == "[DONE]":
                resp.read()
                break
            try:
                obj = json.loads(item)
            except json.JSONDecodeError:
                continue
            if obj.get("usage"):
                usage = obj["usage"]
            choices = obj.get("choices") or []
            if choices:
                delta = choices[0].get("delta") or {}
                piece = delta.get("content")
                if piece:
                    if ttft_ms is None:
                        ttft_ms = (time.perf_counter() - t0) * 1000.0
                    chunks.append(piece)
                    if abort_after_chunks > 0 and len(chunks) >= abort_after_chunks:
                        aborted = True
                        break
                if choices[0].get("finish_reason"):
                    finish_reason = choices[0]["finish_reason"]
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return {
            "http": status,
            "elapsed_ms": round(elapsed_ms, 1),
            "ttft_ms": round(ttft_ms, 1) if ttft_ms is not None else None,
            "usage": usage,
            "finish_reason": finish_reason,
            "content": "".join(chunks),
            "chunks": len(chunks),
            "aborted": aborted,
        }
    finally:
        if own_conn or abort_after_chunks > 0:
            conn.close()


def pct(vals: list, p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, math.ceil((p / 100.0) * len(s)) - 1))
    return round(s[idx], 1)


def run_gold_series(
    url: str,
    ctx: ssl.SSLContext,
    gold_key: str,
    local_model: str,
    runs: int,
    max_tokens: int,
    t_origin: float,
) -> dict:
    ttfts = []
    e2es = []
    events = []
    conn, _ = open_conn(url, ctx, timeout=90.0)
    try:
        for i in range(runs):
            payload = {
                "model": local_model,
                "max_tokens": max_tokens,
                "temperature": 0.0,
                "stream": True,
                "messages": [
                    {"role": "user", "content": GOLD_PROMPTS[i % len(GOLD_PROMPTS)]}
                ],
            }
            t_start = round(time.perf_counter() - t_origin, 2)
            try:
                res = post_json(url, ctx, gold_key, payload, conn=conn)
            except (http.client.HTTPException, OSError):
                conn.close()
                conn, _ = open_conn(url, ctx, timeout=90.0)
                res = post_json(url, ctx, gold_key, payload, conn=conn)
            events.append({
                "idx": i + 1,
                "t_rel_s": t_start,
                "http": res["http"],
                "ttft_ms": res["ttft_ms"],
                "e2e_ms": res["elapsed_ms"],
            })
            if res["http"] == 200 and res["ttft_ms"] is not None:
                ttfts.append(res["ttft_ms"])
                e2es.append(res["elapsed_ms"])
    finally:
        conn.close()
    ok = sum(1 for e in events if e["http"] == 200)
    return {
        "runs": runs,
        "http_200": ok,
        "ttft_p50_ms": round(statistics.median(ttfts), 1) if ttfts else 0.0,
        "ttft_p95_ms": pct(ttfts, 95),
        "ttft_max_ms": round(max(ttfts), 1) if ttfts else 0.0,
        "e2e_p50_ms": round(statistics.median(e2es), 1) if e2es else 0.0,
        "events": events,
    }


def run_flood_subprocess(args):
    """Separate OS process executing concurrent Free flood (zero GIL share with Gold)."""
    free_key = os.environ["FREE_KEY"]
    ctx = make_ctx(args.ca, args.url)
    t_origin = float(args.t_origin)
    payload = {
        "model": args.local_model,
        "max_tokens": 60,
        "temperature": 0.0,
        "stream": True,
        "messages": [
            {"role": "user", "content": "Define Model-as-a-Service in 2 short sentences."}
        ],
    }
    stats = {"http_200": 0, "http_429": 0, "http_5xx": 0, "http_other": 0,
             "reject_ms": [], "admitted_200_t_rel_s": []}
    import threading
    lock = threading.Lock()
    stop_file = args.stop_file

    def worker():
        while not os.path.exists(stop_file):
            t_req = round(time.perf_counter() - t_origin, 2)
            r = post_json(args.url, ctx, free_key, payload, timeout=30.0)
            with lock:
                c = r["http"]
                if c == 200:
                    stats["http_200"] += 1
                    stats["admitted_200_t_rel_s"].append(t_req)
                elif c == 429:
                    stats["http_429"] += 1
                    stats["reject_ms"].append(r["elapsed_ms"])
                elif 500 <= c <= 599:
                    stats["http_5xx"] += 1
                else:
                    stats["http_other"] += 1
            time.sleep(0.05)

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.free_workers) as pool:
        futs = [pool.submit(worker) for _ in range(args.free_workers)]
        for f in futs:
            f.result()

    rej_p50 = round(statistics.median(stats["reject_ms"]), 1) if stats["reject_ms"] else 0.0
    out = {
        "total_reqs": stats["http_200"] + stats["http_429"] + stats["http_5xx"] + stats["http_other"],
        "http_200": stats["http_200"],
        "http_429": stats["http_429"],
        "http_5xx": stats["http_5xx"],
        "http_other": stats["http_other"],
        "reject_429_p50_ms": rej_p50,
        "admitted_200_t_rel_s": sorted(stats["admitted_200_t_rel_s"]),
    }
    with open(args.flood_out, "w", encoding="utf-8") as fh:
        json.dump(out, fh)


def run_isolated_flood_arm(args, ctx, gold_key: str, t_origin: float) -> tuple:
    with tempfile.TemporaryDirectory() as td:
        stop_file = os.path.join(td, "stop")
        flood_out = os.path.join(td, "flood.json")
        cmd = [
            sys.executable, os.path.abspath(__file__),
            "--flood-worker",
            "--url", args.url,
            "--local-model", args.local_model,
            "--ca", args.ca,
            "--free-workers", str(args.free_workers),
            "--stop-file", stop_file,
            "--flood-out", flood_out,
            "--t-origin", str(t_origin),
        ]
        proc = subprocess.Popen(cmd)
        time.sleep(0.6)
        gold = run_gold_series(
            args.url, ctx, gold_key, args.local_model, args.gold_runs, args.max_tokens, t_origin
        )
        with open(stop_file, "w", encoding="utf-8") as fh:
            fh.write("1")
        proc.wait(timeout=45)
        with open(flood_out, encoding="utf-8") as fh:
            flood = json.load(fh)
    return gold, flood


def wait_for_clean_free_window(url, ctx, free_key, local_model, wait_bucket: bool):
    probe = {
        "model": local_model, "max_tokens": 5, "stream": False,
        "messages": [{"role": "user", "content": "Hi"}],
    }
    r = post_json(url, ctx, free_key, probe)
    if r["http"] == 429 and wait_bucket:
        print("  Waiting 62s for clean 1-minute Free window...")
        time.sleep(62)
        return True
    return r["http"] == 200


def run_suite(args) -> dict:
    free_key = os.environ["FREE_KEY"]
    gold_key = os.environ["GOLD_KEY"]
    ca_path = ensure_ca_bundle(args.ca) if args.url.startswith("https://") else args.ca
    args.ca = ca_path
    ctx = make_ctx(ca_path, args.url)

    stream_payload = {
        "model": args.local_model,
        "max_tokens": 60,
        "temperature": 0.0,
        "stream": True,
        "messages": [
            {"role": "user", "content": "Define Model-as-a-Service in 2 short sentences."}
        ],
    }

    print("=== [1/5] Early Client Disconnect Probe (10x Free streams cut at 20 chunks) ===")
    r0 = post_json(args.url, ctx, free_key, stream_payload, abort_after_chunks=20)
    if r0["http"] == 429 and args.wait_bucket:
        print("  Free bucket currently hot (HTTP 429); waiting 62s for clean 1m window...")
        time.sleep(62)
        r0 = post_json(args.url, ctx, free_key, stream_payload, abort_after_chunks=20)
    abort_runs = [{"idx": 1, "http": r0["http"], "chunks": r0["chunks"], "ms": r0["elapsed_ms"]}]
    for i in range(1, 10):
        time.sleep(0.2)
        r = post_json(args.url, ctx, free_key, stream_payload, abort_after_chunks=20)
        abort_runs.append({"idx": i + 1, "http": r["http"], "chunks": r["chunks"], "ms": r["elapsed_ms"]})
    abort_200 = sum(1 for x in abort_runs if x["http"] == 200)
    abort_429 = sum(1 for x in abort_runs if x["http"] == 429)
    print(f"  Early-abort 10x20 chunks : 200={abort_200} | 429={abort_429} | total_chunks={sum(x['chunks'] for x in abort_runs)}")

    print("\n=== [2/5] Normal Streaming Token Cap (stream=true, NO stream_options) ===")
    s1 = post_json(args.url, ctx, free_key, stream_payload)
    if s1["http"] == 429 and args.wait_bucket:
        print("  Bucket hot; waiting 62s for clean 1m window...")
        time.sleep(62)
        s1 = post_json(args.url, ctx, free_key, stream_payload)
    t_exhaust = time.perf_counter()
    time.sleep(1.0)
    s2 = post_json(args.url, ctx, free_key, stream_payload)
    s1_tot = (s1.get("usage") or {}).get("total_tokens", 0)
    stream_pass = s1["http"] == 200 and s1_tot > 100 and s2["http"] == 429
    print(f"  Stream #1 : HTTP {s1['http']} | usage.total_tokens={s1_tot} | finish={s1.get('finish_reason')}")
    print(f"  Stream #2 : HTTP {s2['http']} | edge reject={s2['elapsed_ms']} ms | PASS={stream_pass}")

    print("\n=== [3/5] Access Control & External 120B Non-Empty Reasoning Check ===")
    cloud_payload = {
        "model": args.cloud_model,
        "max_tokens": 1500,
        "temperature": 0.0,
        "messages": [
            {"role": "user", "content": "Reply with one concise sentence defining Model-as-a-Service."}
        ],
    }
    p3 = post_json(args.url, ctx, free_key, cloud_payload)
    p4 = post_json(args.url, ctx, "sk-oai-invalid-test-key", stream_payload)
    p6 = post_json(args.url, ctx, gold_key, cloud_payload)
    p6_choice = ((p6.get("data") or {}).get("choices") or [{}])[0]
    p6_msg = p6_choice.get("message") or {}
    p6_content = (p6_msg.get("content") or "").strip()
    p6_finish = p6_choice.get("finish_reason")
    p6_model = (p6.get("data") or {}).get("model", "")
    p6_usage = (p6.get("data") or {}).get("usage") or {}
    cloud_pass = p6["http"] == 200 and bool(p6_content) and p6_finish == "stop"
    print(f"  FREE -> 120B / BAD KEY : HTTP {p3['http']} / HTTP {p4['http']}")
    print(f"  GOLD -> 120B           : HTTP {p6['http']} | finish={p6_finish} | tok={p6_usage.get('total_tokens')} | model={p6_model}")

    print(f"\n=== [4/5] 3-Arm TTFT Isolation (n={args.gold_runs}, max_tokens={args.max_tokens}, separate-proc flood) ===")
    for _ in range(2):
        post_json(
            args.url, ctx, gold_key,
            {"model": args.local_model, "max_tokens": 16, "stream": True,
             "messages": [{"role": "user", "content": "Say ready."}]},
        )
    t_arm1 = time.perf_counter()
    gold_solo = run_gold_series(
        args.url, ctx, gold_key, args.local_model, args.gold_runs, args.max_tokens, t_arm1
    )
    print(f"  Arm 1 (Gold Solo)          : {gold_solo['http_200']}/{gold_solo['runs']} 200 | TTFT p50={gold_solo['ttft_p50_ms']}ms | max={gold_solo['ttft_max_ms']}ms")

    # Arm 2: Ensure Free bucket is freshly exhausted right now so ALL 15 Gold calls (~20s) stay inside 1 window (0 Free 200s!)
    if args.wait_bucket:
        rem = 62.0 - (time.perf_counter() - t_exhaust)
        if rem > 0 and rem < 40:
            print(f"  Waiting {rem:.0f}s for fresh window before Arm 2 pre-exhaust...")
            time.sleep(rem + 1.0)
        r_ex = post_json(args.url, ctx, free_key, stream_payload)
        if r_ex["http"] == 429:
            print("  Waiting 62s for clean window to pre-exhaust Arm 2 cleanly...")
            time.sleep(62)
            r_ex = post_json(args.url, ctx, free_key, stream_payload)
        t_arm2_exhaust = time.perf_counter()
        time.sleep(0.5)
    else:
        t_arm2_exhaust = time.perf_counter()

    t_arm2 = time.perf_counter()
    gold_edge, flood_edge = run_isolated_flood_arm(args, ctx, gold_key, t_arm2)
    edge_delta = round(gold_edge["ttft_p50_ms"] - gold_solo["ttft_p50_ms"], 1)
    print(
        f"  Arm 2 (Edge-Only 429 Flood): Free 200={flood_edge['http_200']} 429={flood_edge['http_429']} (p50={flood_edge['reject_429_p50_ms']}ms) 5xx={flood_edge['http_5xx']} | "
        f"Gold {gold_edge['http_200']}/{gold_edge['runs']} TTFT p50={gold_edge['ttft_p50_ms']}ms ({edge_delta:+.1f}ms) max={gold_edge['ttft_max_ms']}ms"
    )

    # Arm 3: Wait until the window resets cleanly, then run simultaneous Window-Reset Flood + Gold with timestamps
    if args.wait_bucket:
        rem3 = 63.0 - (time.perf_counter() - t_arm2_exhaust)
        if rem3 > 0:
            print(f"  Waiting {rem3:.0f}s for clean window reset before Arm 3...")
            time.sleep(rem3)
    t_arm3 = time.perf_counter()
    gold_reset, flood_reset = run_isolated_flood_arm(args, ctx, gold_key, t_arm3)
    reset_delta = round(gold_reset["ttft_p50_ms"] - gold_solo["ttft_p50_ms"], 1)
    print(
        f"  Arm 3 (Window-Reset Flood) : Free 200={flood_reset['http_200']} (at t={flood_reset['admitted_200_t_rel_s']}) 429={flood_reset['http_429']} 5xx={flood_reset['http_5xx']} | "
        f"Gold {gold_reset['http_200']}/{gold_reset['runs']} TTFT p50={gold_reset['ttft_p50_ms']}ms ({reset_delta:+.1f}ms) max={gold_reset['ttft_max_ms']}ms"
    )

    result = {
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "endpoint": args.url,
        "tls_verified": True,
        "early_disconnect": {
            "attempts": 10,
            "abort_chunks": 20,
            "http_200": abort_200,
            "http_429": abort_429,
            "runs": abort_runs,
        },
        "streaming_cap": {
            "stream_1_http": s1["http"],
            "stream_1_total_tokens": s1_tot,
            "stream_1_finish_reason": s1.get("finish_reason"),
            "stream_2_http": s2["http"],
            "stream_2_reject_ms": s2["elapsed_ms"],
            "pass": stream_pass,
        },
        "authz_and_cloud": {
            "free_to_cloud_http": p3["http"],
            "bad_key_http": p4["http"],
            "gold_cloud_http": p6["http"],
            "gold_cloud_response_model": p6_model,
            "gold_cloud_finish_reason": p6_finish,
            "gold_cloud_usage": p6_usage,
            "gold_cloud_content": p6_content,
            "pass": p3["http"] == 403 and p4["http"] == 403 and cloud_pass,
        },
        "isolation_arms": {
            "free_workers": args.free_workers,
            "gold_runs": args.gold_runs,
            "max_tokens": args.max_tokens,
            "separate_flood_process": True,
            "arm1_gold_solo": gold_solo,
            "arm2_edge_only_flood": {
                "gold": gold_edge,
                "flood": flood_edge,
                "ttft_p50_delta_ms": edge_delta,
            },
            "arm3_window_reset_flood": {
                "gold": gold_reset,
                "flood": flood_reset,
                "ttft_p50_delta_ms": reset_delta,
            },
        },
    }
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=2)
    print(f"\nSaved -> {args.out}")
    return result


def run_verify():
    def oc_json(cmd):
        return json.loads(subprocess.check_output(["oc"] + cmd + ["-o", "json"], text=True))

    sec = oc_json(["get", "secret", "nvidia-nim-api-key", "-n", "sr-a2-evalhub-maas"])
    lbl = (sec.get("metadata") or {}).get("labels", {}).get("inference.llm-d.ai/ipp-managed", "MISSING")
    em = oc_json(["get", "externalmodel", "nvidia-llama-33-70b", "-n", "sr-a2-evalhub-maas"])
    em_spec = em.get("spec") or {}
    refs = em_spec.get("externalProviderRefs") or [{}]
    tm = em_spec.get("targetModel") or refs[0].get("targetModel", "")
    mr = oc_json(["get", "maasmodelref", "nvidia-llama-33-70b", "-n", "sr-a2-evalhub-maas"])
    cond = ((mr.get("status") or {}).get("conditions") or [{}])[0]
    gw = oc_json(["get", "gateway", "maas-default-gateway", "-n", "openshift-ingress"])
    ar = gw["spec"]["listeners"][0]["allowedRoutes"]["namespaces"]
    pg_sec = oc_json(["get", "secret", "maas-db-config", "-n", "redhat-ai-gateway-infra"])
    db_url = base64.b64decode(pg_sec["data"]["DB_CONNECTION_URL"]).decode("utf-8")
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(db_url).query)
    sslmode = (qs.get("sslmode") or ["unset"])[0]
    rootcert = os.path.basename((qs.get("sslrootcert") or ["none"])[0])
    pg_pod = subprocess.check_output(
        ["oc", "get", "pod", "-n", "redhat-ods-applications", "-l", "app=postgres", "-o", "name"],
        text=True,
    ).strip().splitlines()[0]
    ssl_rows = subprocess.check_output(
        [
            "oc", "exec", pg_pod, "-n", "redhat-ods-applications", "-c", "postgres", "--",
            "psql", "-U", "postgres", "-d", "maas", "-tAc",
            "SELECT count(*) FILTER (WHERE ssl), count(*) FROM pg_stat_ssl "
            "JOIN pg_stat_activity USING (pid) WHERE usename='maas';",
        ],
        text=True,
    ).strip()
    nossl_proc = subprocess.run(
        [
            "oc", "exec", pg_pod, "-n", "redhat-ods-applications", "-c", "postgres", "--",
            "env", "PGSSLMODE=disable", "PGPASSWORD=maas-lab-internal",
            "psql", "-h", "postgres.redhat-ods-applications.svc", "-U", "maas", "-d", "maas", "-c", "SELECT 1",
        ],
        text=True, capture_output=True,
    )
    nossl_rejected = nossl_proc.returncode != 0 and ("no encryption" in nossl_proc.stderr or "reject" in nossl_proc.stderr)

    print("=== Lab A2: IPP, CVE-2026-13717 Selector, & PG16 hostssl TLS ===")
    print("")
    print("[1] ExternalModel & IPP Secret Isolation (sr-a2-evalhub-maas)")
    print(f"  Secret Label : inference.llm-d.ai/ipp-managed={lbl}")
    print(f"  targetModel  : {tm}")
    print(f"  MaaSModelRef : {cond.get('reason')} ({cond.get('message')})")
    print("")
    print("[2] Gateway allowedRoutes Selector (CVE-2026-13717 / RHOAIENG-80360)")
    print(f"  Gateway      : openshift-ingress/maas-default-gateway")
    print(f"  allowedRoutes: from={ar.get('from')} | selector={ar.get('selector', {}).get('matchLabels')}")
    print("")
    print("[3] PostgreSQL 16 OpenShift Service CA TLS + hostssl (pg_hba.conf)")
    print(f"  Live Secret  : sslmode={sslmode} (sslrootcert={rootcert})")
    print(f"  pg_stat_ssl  : maas TLS sessions (ssl_on|total) = {ssl_rows}")
    print(f"  Plaintext TCP: PGSSLMODE=disable rejected = {nossl_rejected}")


def run_summary(path: str):
    with open(path, encoding="utf-8") as fh:
        d = json.load(fh)
    ed = d["early_disconnect"]
    sc = d["streaming_cap"]
    ac = d["authz_and_cloud"]
    iso = d["isolation_arms"]
    a1 = iso["arm1_gold_solo"]
    a2g = iso["arm2_edge_only_flood"]["gold"]
    a2f = iso["arm2_edge_only_flood"]["flood"]
    a2d = iso["arm2_edge_only_flood"]["ttft_p50_delta_ms"]
    a3g = iso["arm3_window_reset_flood"]["gold"]
    a3f = iso["arm3_window_reset_flood"]["flood"]
    a3d = iso["arm3_window_reset_flood"]["ttft_p50_delta_ms"]
    u = ac["gold_cloud_usage"]
    r_tok = (u.get("completion_tokens_details") or {}).get("reasoning_tokens", 0)
    vis_tok = u.get("completion_tokens", 0) - r_tok
    print("=== Lab A2: Streaming, Early-Abort, & 3-Arm TTFT Isolation ===")
    print("")
    print("[1] Streaming Cap & Early-Disconnect Gap (Local 3B Free Tier)")
    print(f"  Normal Stream  : #1 HTTP {sc['stream_1_http']} ({sc['stream_1_total_tokens']} tok) -> #2 HTTP {sc['stream_2_http']} ({sc['stream_2_reject_ms']}ms)")
    print(f"  Early Abort 10x: 200={ed['http_200']}/10 | 429={ed['http_429']}/10 (closed after {ed['abort_chunks']} chunks)")
    print("")
    print("[2] Access Control & External 120B Reasoning Output")
    print(f"  FREE->120B/BAD : HTTP {ac['free_to_cloud_http']} / HTTP {ac['bad_key_http']} (Authorino)")
    print(f"  GOLD->120B     : HTTP {ac['gold_cloud_http']} | finish={ac['gold_cloud_finish_reason']} | {u['total_tokens']} tok ({r_tok} think+{vis_tok} text)")
    print("")
    print(f"[3] 3-Arm TTFT Isolation (n={iso['gold_runs']}, separate-process Free flood)")
    print(f"  Arm1 Gold Solo : {a1['http_200']}/{a1['runs']} 200 | TTFT p50={a1['ttft_p50_ms']}ms | max={a1['ttft_max_ms']}ms")
    print(f"  Arm2 Edge-Only : Free 200={a2f['http_200']} 429={a2f['http_429']} 5xx={a2f['http_5xx']} | Gold p50={a2g['ttft_p50_ms']}ms ({a2d:+.1f}ms)")
    print(f"  Arm3 Win-Reset : Free 200={a3f['http_200']} 429={a3f['http_429']} 5xx={a3f['http_5xx']} | Gold p50={a3g['ttft_p50_ms']}ms ({a3d:+.1f}ms)")


def main():
    default_out = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "lab_a2_results.json"
    )
    ap = argparse.ArgumentParser(description="Lab A2 MaaS Streaming & Noisy-Neighbor Suite")
    ap.add_argument("--verify", action="store_true", help="Print live cluster verification proof")
    ap.add_argument("--summary", action="store_true", help="Print compact results summary from JSON")
    ap.add_argument("--flood-worker", action="store_true", help="Internal separate-process flood worker")
    ap.add_argument("--stop-file", default="")
    ap.add_argument("--flood-out", default="")
    ap.add_argument("--t-origin", default="0.0")
    ap.add_argument("--url", default=os.environ.get("MAAS_URL", DEFAULT_URL))
    ap.add_argument("--local-model", default=os.environ.get("MAAS_LOCAL_MODEL", DEFAULT_LOCAL))
    ap.add_argument("--cloud-model", default=os.environ.get("MAAS_CLOUD_MODEL", DEFAULT_CLOUD))
    ap.add_argument("--ca", default=os.environ.get("CA_BUNDLE", DEFAULT_CA))
    ap.add_argument("--gold-runs", type=int, default=15)
    ap.add_argument("--free-workers", type=int, default=4)
    ap.add_argument("--max-tokens", type=int, default=40)
    ap.add_argument("--wait-bucket", action="store_true", default=True)
    ap.add_argument("--no-wait-bucket", dest="wait_bucket", action="store_false")
    ap.add_argument("--out", default=default_out)
    args = ap.parse_args()
    if args.flood_worker:
        run_flood_subprocess(args)
    elif args.verify:
        run_verify()
    elif args.summary:
        run_summary(args.out)
    else:
        run_suite(args)


if __name__ == "__main__":
    main()
