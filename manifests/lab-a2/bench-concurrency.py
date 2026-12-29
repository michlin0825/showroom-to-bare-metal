#!/usr/bin/env python3
"""Lab A2 — Statistically Powered MaaS Concurrency, Quota-Collision, & Thermal Soak Suite.

Stdlib-only Python 3.9+ harness (zero pip dependencies):
- Persistent keep-alive verified-TLS connections per worker (no per-call TLS handshake in TTFT)
- Unique non-repeating prompts (prevents vLLM Automatic Prefix Caching from masking prefill)
- Nearest-rank percentiles via math.ceil (p50/p95/p99/max)
- Live vLLM /metrics delta scraper (queue_time vs prefill_time vs kv_cache_usage_perc)
- Modes: sweep (n=200/level), quota-collision (5-min Gold 20K tok/min test), thermal-soak (15-min)
"""
import argparse
import concurrent.futures
import http.client
import json
import math
import os
import queue
import re
import ssl
import subprocess
import sys
import threading
import time
import urllib.parse

DEFAULT_URL = os.environ.get(
    "MAAS_URL", "https://maas.apps.ai.lab.local/v1/chat/completions"
)
DEFAULT_MODEL = os.environ.get(
    "MAAS_MODEL", "publishers/sr-a2-evalhub-maas/models/llama-32-3b-instruct"
)
DEFAULT_CA = os.environ.get("CA_BUNDLE", "/tmp/ocp-a2-ingress-ca.crt")
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

TOPICS = [
    "multi-tenant API key revocation", "OpenShift Service CA rotation",
    "vLLM PagedAttention block allocation", "Gateway API HTTPRoute scoping",
    "Limitador sliding token windows", "Authorino CEL policy latency",
    "ModelCar OCI digest pinning", "PostgreSQL hostssl enforcement",
    "KServe RawDeployment Recreate strategy", "EvalHub two-CA trust split",
    "MLflow experiment lineage tracking", "KEDA queue-depth autoscaling",
    "KV-cache quantization trade-offs", "non-root restricted-v2 SCC limits",
    "Envoy upstream connection pooling", "prefill versus decode rooflines",
    "continuous batching fairness", "thermal SM clock throttling",
    "shared service-account quota collisions", "hybrid local-and-cloud routing",
]
DOMAINS = [
    "core banking", "national health insurance", "telecom billing",
    "semiconductor fab ops", "rail dispatch", "clearinghouse risk",
    "clinical triage", "regulatory filing", "claims adjudication", "grid telemetry",
]


def make_prompt(req_idx: int, repeated: bool = False) -> str:
    if repeated:
        return (
            "Explain why token-based rate limiting matters for enterprise LLM gateways "
            "in 4 concise bullet points."
        )
    topic = TOPICS[req_idx % len(TOPICS)]
    dom = DOMAINS[(req_idx // len(TOPICS)) % len(DOMAINS)]
    salt = f"REQ-{req_idx:05d}-CTX-{(req_idx * 37) % 997:03d}"
    return (
        f"[{salt}] As a platform architect reviewing {dom} infrastructure, "
        f"summarize three operational risks of {topic} when running concurrent "
        f"interactive chat workloads on a fixed-VRAM GPU cluster. Keep it to "
        f"three short numbered lines without preamble."
    )


def pct(sorted_vals: list, p: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = math.ceil((p / 100.0) * len(sorted_vals)) - 1
    idx = max(0, min(idx, len(sorted_vals) - 1))
    return float(sorted_vals[idx])


def parse_vllm_metrics(raw: str) -> dict:
    out = {}
    for line in raw.splitlines():
        if not line or line.startswith("#"):
            continue
        for k in (
            "vllm:request_queue_time_seconds_sum",
            "vllm:request_queue_time_seconds_count",
            "vllm:request_prefill_time_seconds_sum",
            "vllm:request_prefill_time_seconds_count",
            "vllm:kv_cache_usage_perc",
            "vllm:num_requests_waiting",
        ):
            if line.startswith(k + "{") or line.startswith(k + " "):
                parts = line.rsplit(" ", 1)
                if len(parts) == 2:
                    try:
                        out[k] = float(parts[1])
                    except ValueError:
                        pass
    return out


def scrape_vllm_metrics(ns: str = "sr-a2-evalhub-maas") -> dict:
    try:
        p = subprocess.check_output(
            ["oc", "get", "pod", "-n", ns, "-o", "name"],
            stderr=subprocess.DEVNULL, text=True, timeout=15,
        ).splitlines()
        pod = next((x for x in p if "llama-32-3b" in x), "")
        if not pod:
            return {}
        raw = subprocess.check_output(
            ["oc", "exec", pod, "-n", ns, "-c", "main", "--",
             "curl", "-sk", "https://localhost:8000/metrics"],
            stderr=subprocess.DEVNULL, text=True, timeout=15,
        )
        return parse_vllm_metrics(raw)
    except Exception:
        return {}


def _sfloat(val: str):
    try:
        return float(val)
    except (ValueError, TypeError):
        return None


def scrape_nvidia_smi(gpu_ns: str = "nvidia-gpu-operator") -> dict:
    try:
        pods = subprocess.check_output(
            ["oc", "get", "pod", "-n", gpu_ns, "-l", "app.kubernetes.io/component=nvidia-driver", "-o", "name"],
            stderr=subprocess.DEVNULL, text=True, timeout=15,
        ).splitlines()
        if not pods:
            return {}
        q = "temperature.gpu,clocks.current.sm,power.draw,memory.used,utilization.gpu,clocks_throttle_reasons.active"
        raw = subprocess.check_output(
            ["oc", "exec", pods[0], "-n", gpu_ns, "-c", "nvidia-driver-ctr", "--",
             "nvidia-smi", f"--query-gpu={q}", "--format=csv,noheader,nounits"],
            stderr=subprocess.DEVNULL, text=True, timeout=15,
        ).strip()
        vals = [v.strip() for v in raw.splitlines()[0].split(",")]
        return {
            "temp_c": _sfloat(vals[0]),
            "sm_mhz": _sfloat(vals[1]),
            "power_w": _sfloat(vals[2]),
            "vram_mib": _sfloat(vals[3]),
            "gpu_util_pct": _sfloat(vals[4]) if len(vals) > 4 else None,
            "throttle_hex": vals[5] if len(vals) > 5 else "",
        }
    except Exception:
        return {}


class WorkerConn:
    def __init__(self, url: str, ca_bundle: str, api_key: str, timeout: int = 120):
        u = urllib.parse.urlparse(url)
        self.host = u.hostname
        self.port = u.port or (443 if u.scheme == "https" else 80)
        self.path = u.path or "/v1/chat/completions"
        self.ctx = ssl.create_default_context(cafile=ca_bundle)
        self.api_key = api_key
        self.timeout = timeout
        self.conn = None

    def ensure(self):
        if self.conn is None:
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

    def stream_once(self, model: str, prompt: str, max_tokens: int) -> dict:
        payload = json.dumps({
            "model": model,
            "max_tokens": max_tokens,
            "temperature": 0.1,
            "stream": True,
            "stream_options": {"include_usage": True},
            "messages": [{"role": "user", "content": prompt}],
        }).encode("utf-8")
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Connection": "keep-alive",
        }
        for retry_conn in range(2):
            self.ensure()
            t0 = time.perf_counter()
            ttft_ms = None
            chunks = 0
            comp_tok = 0
            prompt_tok = 0
            try:
                self.conn.request("POST", self.path, body=payload, headers=headers)
                resp = self.conn.getresponse()
                status = resp.status
                if status != 200:
                    _ = resp.read()
                    lat = (time.perf_counter() - t0) * 1000.0
                    if status >= 500:
                        self.close()
                    return {
                        "http": status, "ttft_ms": lat, "total_s": lat / 1000.0,
                        "tokens": 0, "prompt_tok": 0, "itl_ms": 0.0, "user_tps": 0.0,
                        "t_end": time.perf_counter(),
                    }
                while True:
                    raw = resp.readline()
                    if not raw:
                        break
                    line = raw.decode("utf-8", errors="ignore").strip()
                    if not line.startswith("data: "):
                        continue
                    data = line[6:]
                    if data == "[DONE]":
                        break
                    try:
                        obj = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    usage = obj.get("usage")
                    if usage:
                        if usage.get("completion_tokens"):
                            comp_tok = int(usage["completion_tokens"])
                        if usage.get("prompt_tokens"):
                            prompt_tok = int(usage["prompt_tokens"])
                    choices = obj.get("choices") or []
                    if choices and choices[0].get("delta", {}).get("content"):
                        if ttft_ms is None:
                            ttft_ms = (time.perf_counter() - t0) * 1000.0
                        chunks += 1
                total_s = time.perf_counter() - t0
                toks = comp_tok if comp_tok > 0 else chunks
                gen_s = max(total_s - (ttft_ms or 0.0) / 1000.0, 1e-6)
                itl_ms = (gen_s * 1000.0) / max(toks - 1, 1)
                return {
                    "http": 200,
                    "ttft_ms": ttft_ms or total_s * 1000.0,
                    "total_s": total_s,
                    "tokens": toks,
                    "prompt_tok": prompt_tok,
                    "itl_ms": itl_ms,
                    "user_tps": toks / total_s if total_s > 0 else 0.0,
                    "t_end": time.perf_counter(),
                }
            except (http.client.HTTPException, OSError):
                self.close()
                if retry_conn == 0:
                    continue
                lat = (time.perf_counter() - t0) * 1000.0
                return {
                    "http": 0, "ttft_ms": lat, "total_s": lat / 1000.0,
                    "tokens": 0, "prompt_tok": 0, "itl_ms": 0.0, "user_tps": 0.0,
                    "t_end": time.perf_counter(),
                }


def run_level(url: str, ca: str, key: str, model: str, concurrency: int,
              total_reqs: int, max_tokens: int, repeated: bool,
              scrape_k8s: bool, prompt_offset: int = 0) -> dict:
    # Pre-warm C keep-alive connections (1 request each) so TLS handshake is excluded from TTFT
    conns = [WorkerConn(url, ca, key) for _ in range(concurrency)]

    def warmup_one(w_idx: int):
        return conns[w_idx].stream_once(model, make_prompt(prompt_offset + 90000 + w_idx, repeated), 16)

    with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as ex:
        list(ex.map(warmup_one, range(concurrency)))

    m_before = scrape_vllm_metrics() if scrape_k8s else {}
    peak_kv = m_before.get("vllm:kv_cache_usage_perc", 0.0)
    peak_wait = m_before.get("vllm:num_requests_waiting", 0.0)
    stop_poll = threading.Event()

    def poll_vllm():
        nonlocal peak_kv, peak_wait
        while not stop_poll.is_set():
            m = scrape_vllm_metrics()
            peak_kv = max(peak_kv, m.get("vllm:kv_cache_usage_perc", 0.0))
            peak_wait = max(peak_wait, m.get("vllm:num_requests_waiting", 0.0))
            stop_poll.wait(2.0)

    poller = threading.Thread(target=poll_vllm, daemon=True) if scrape_k8s else None
    if poller:
        poller.start()

    work_q = queue.Queue()
    for i in range(total_reqs):
        work_q.put(prompt_offset + i)
    results = []
    lock = threading.Lock()
    t_wall0 = time.perf_counter()

    def worker(w_idx: int):
        c = conns[w_idx]
        local_res = []
        while True:
            try:
                req_id = work_q.get_nowait()
            except queue.Empty:
                break
            r = c.stream_once(model, make_prompt(req_id, repeated), max_tokens)
            local_res.append(r)
        with lock:
            results.extend(local_res)

    with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as ex:
        futs = [ex.submit(worker, i) for i in range(concurrency)]
        for f in futs:
            f.result()

    wall_s = time.perf_counter() - t_wall0
    stop_poll.set()
    if poller:
        poller.join(timeout=3)
    m_after = scrape_vllm_metrics() if scrape_k8s else {}
    gpu_now = scrape_nvidia_smi() if scrape_k8s else {}
    for c in conns:
        c.close()

    ok = [r for r in results if r["http"] == 200]
    n_429 = sum(1 for r in results if r["http"] == 429)
    n_5xx = sum(1 for r in results if r["http"] >= 500)
    n_err = sum(1 for r in results if r["http"] not in (200, 429) and r["http"] < 500)
    ttfts = sorted(r["ttft_ms"] for r in ok)
    itls = sorted(r["itl_ms"] for r in ok)
    tot_tok = sum(r["tokens"] for r in ok)
    agg_tps = tot_tok / wall_s if wall_s > 0 else 0.0
    user_tps = sum(r["user_tps"] for r in ok) / len(ok) if ok else 0.0

    # Delta vLLM internal queue vs prefill timing (ms)
    dq_cnt = m_after.get("vllm:request_queue_time_seconds_count", 0) - m_before.get("vllm:request_queue_time_seconds_count", 0)
    dq_sum = m_after.get("vllm:request_queue_time_seconds_sum", 0) - m_before.get("vllm:request_queue_time_seconds_sum", 0)
    dp_cnt = m_after.get("vllm:request_prefill_time_seconds_count", 0) - m_before.get("vllm:request_prefill_time_seconds_count", 0)
    dp_sum = m_after.get("vllm:request_prefill_time_seconds_sum", 0) - m_before.get("vllm:request_prefill_time_seconds_sum", 0)

    return {
        "concurrency": concurrency,
        "total_reqs": len(results),
        "http_200": len(ok),
        "http_429": n_429,
        "http_5xx": n_5xx,
        "http_other": n_err,
        "wall_s": round(wall_s, 2),
        "total_comp_tokens": tot_tok,
        "agg_tps": round(agg_tps, 1),
        "user_tps": round(user_tps, 1),
        "ttft_p50_ms": round(pct(ttfts, 50), 1),
        "ttft_p95_ms": round(pct(ttfts, 95), 1),
        "ttft_p99_ms": round(pct(ttfts, 99), 1),
        "ttft_max_ms": round(ttfts[-1], 1) if ttfts else 0.0,
        "itl_p50_ms": round(pct(itls, 50), 1),
        "itl_p95_ms": round(pct(itls, 95), 1),
        "vllm_queue_mean_ms": round((dq_sum / dq_cnt) * 1000.0, 1) if dq_cnt > 0 else None,
        "vllm_prefill_mean_ms": round((dp_sum / dp_cnt) * 1000.0, 1) if dp_cnt > 0 else None,
        "vllm_peak_kv_pct": round(peak_kv * 100.0, 1) if scrape_k8s else None,
        "vllm_peak_waiting": int(peak_wait) if scrape_k8s else None,
        "gpu": gpu_now,
    }


def run_sustained(mode: str, url: str, ca: str, key: str, model: str,
                  concurrency: int, duration_s: int, max_tokens: int,
                  max_temp: float, scrape_k8s: bool, out_path: str) -> dict:
    conns = [WorkerConn(url, ca, key) for _ in range(concurrency)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as ex:
        list(ex.map(lambda i: conns[i].stream_once(model, make_prompt(80000 + i), 16), range(concurrency)))

    stop = threading.Event()
    lock = threading.Lock()
    events = []
    gpu_samples = []
    counter = [0]
    t0 = time.perf_counter()
    safety_abort = {"triggered": False, "temp_c": None}

    def sampler():
        while not stop.is_set():
            el = round(time.perf_counter() - t0, 1)
            g = scrape_nvidia_smi() if scrape_k8s else {}
            m = scrape_vllm_metrics() if scrape_k8s else {}
            if g:
                rec = {"t_s": el, **g, "kv_pct": round(m.get("vllm:kv_cache_usage_perc", 0.0) * 100.0, 1)}
                with lock:
                    gpu_samples.append(rec)
                if (g.get("temp_c") or 0.0) >= max_temp:
                    safety_abort["triggered"] = True
                    safety_abort["temp_c"] = g["temp_c"]
                    stop.set()
                    break
            stop.wait(10.0)

    def worker(w_idx: int):
        c = conns[w_idx]
        while not stop.is_set():
            with lock:
                rid = counter[0]
                counter[0] += 1
            r = c.stream_once(model, make_prompt(50000 + rid), max_tokens)
            r["t_rel_s"] = round(time.perf_counter() - t0, 2)
            with lock:
                events.append(r)
            if r["http"] == 429:
                time.sleep(0.2)

    s_thr = threading.Thread(target=sampler, daemon=True)
    s_thr.start()
    print(f"=== Sustained {mode}: C={concurrency} | duration={duration_s}s | max_tokens={max_tokens} ===", flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as ex:
        futs = [ex.submit(worker, i) for i in range(concurrency)]
        while (time.perf_counter() - t0) < duration_s and not stop.is_set():
            time.sleep(min(30.0, max(1.0, duration_s - (time.perf_counter() - t0))))
            el = time.perf_counter() - t0
            with lock:
                n200 = sum(1 for e in events if e["http"] == 200)
                n429 = sum(1 for e in events if e["http"] == 429)
                last_g = gpu_samples[-1] if gpu_samples else {}
            tstr = f"{last_g.get('temp_c', '-')}C/{last_g.get('sm_mhz', '-')}MHz/{last_g.get('power_w', '-')}W" if last_g else "-"
            print(f"  t={el:5.0f}s | 200={n200} | 429={n429} | GPU={tstr}", flush=True)
        stop.set()
        for f in futs:
            f.result()
    s_thr.join(timeout=3)
    for c in conns:
        c.close()

    wall_s = time.perf_counter() - t0
    ok = [e for e in events if e["http"] == 200]
    e429 = [e for e in events if e["http"] == 429]
    e5xx = [e for e in events if e["http"] >= 500]
    first_429_s = min((e["t_rel_s"] for e in e429), default=None)
    first_breach_s = min((e["t_rel_s"] for e in ok if e["ttft_ms"] > 500.0), default=None)

    # Per-minute buckets for clean timeline charting
    n_mins = max(1, math.ceil(wall_s / 60.0))
    buckets = []
    for m_idx in range(n_mins):
        lo, hi = m_idx * 60.0, (m_idx + 1) * 60.0
        b_all = [e for e in events if lo <= e["t_rel_s"] < hi]
        b_ok = [e for e in b_all if e["http"] == 200]
        b_ttft = sorted(e["ttft_ms"] for e in b_ok)
        b_gpu = [g for g in gpu_samples if lo <= g["t_s"] < hi]
        def _avg(key):
            vs = [g[key] for g in b_gpu if g.get(key) is not None]
            return round(sum(vs) / len(vs), 1) if vs else None

        buckets.append({
            "minute": m_idx + 1,
            "http_200": len(b_ok),
            "http_429": sum(1 for e in b_all if e["http"] == 429),
            "comp_tokens": sum(e["tokens"] for e in b_ok),
            "total_tokens": sum(e["tokens"] + e["prompt_tok"] for e in b_ok),
            "agg_tps": round(sum(e["tokens"] for e in b_ok) / min(60.0, max(1.0, wall_s - lo)), 1),
            "ttft_p50_ms": round(pct(b_ttft, 50), 1),
            "ttft_p95_ms": round(pct(b_ttft, 95), 1),
            "avg_temp_c": _avg("temp_c"),
            "avg_sm_mhz": _avg("sm_mhz"),
            "avg_power_w": _avg("power_w"),
        })

    ttfts_all = sorted(e["ttft_ms"] for e in ok)
    report = {
        "mode": mode,
        "concurrency": concurrency,
        "duration_s": round(wall_s, 1),
        "max_tokens": max_tokens,
        "total_reqs": len(events),
        "http_200": len(ok),
        "http_429": len(e429),
        "http_5xx": len(e5xx),
        "first_429_s": first_429_s,
        "first_ttft_500ms_breach_s": first_breach_s,
        "ttft_p50_ms": round(pct(ttfts_all, 50), 1),
        "ttft_p95_ms": round(pct(ttfts_all, 95), 1),
        "safety_abort": safety_abort,
        "per_minute": buckets,
        "gpu_samples": gpu_samples,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    print(f"Saved -> {out_path}")
    return report


def main():
    ap = argparse.ArgumentParser(description="Lab A2 MaaS Concurrency, Quota-Collision & Thermal Soak")
    ap.add_argument("--mode", choices=["sweep", "quota-collision", "thermal-soak"], default="sweep")
    ap.add_argument("--levels", default="1,2,4,8,16,24")
    ap.add_argument("--reqs", type=int, default=200)
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--knee-levels", default="8,16,24")
    ap.add_argument("--knee-repeats", type=int, default=3)
    ap.add_argument("--concurrency", type=int, default=16)
    ap.add_argument("--duration", type=int, default=300)
    ap.add_argument("--max-tokens", type=int, default=128)
    ap.add_argument("--max-temp", type=float, default=93.0)
    ap.add_argument("--repeated-prompt", action="store_true")
    ap.add_argument("--no-k8s-scrape", action="store_true")
    ap.add_argument("--label", default="fp16")
    ap.add_argument("--url", default=DEFAULT_URL)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--ca", default=DEFAULT_CA)
    ap.add_argument("--key-env", default="GOLD_KEY")
    ap.add_argument("--out", default=os.path.join(SCRIPT_DIR, "lab_a2_concurrency_v2.json"))
    args = ap.parse_args()

    key = os.environ[args.key_env]
    scrape_k8s = not args.no_k8s_scrape

    if args.mode == "sweep":
        levels = [int(x) for x in args.levels.split(",") if x.strip()]
        knee_set = {int(x) for x in args.knee_levels.split(",") if x.strip()}
        store = {}
        if os.path.exists(args.out):
            with open(args.out, "r", encoding="utf-8") as f:
                store = json.load(f)
        runs_by_label = store.setdefault("runs", {})
        label_runs = []
        offset = 0
        for c in levels:
            reps = args.knee_repeats if c in knee_set else args.repeats
            rep_results = []
            for r_i in range(reps):
                res = run_level(
                    args.url, args.ca, key, args.model, c, args.reqs,
                    args.max_tokens, args.repeated_prompt, scrape_k8s, offset
                )
                offset += args.reqs
                res["repeat"] = r_i + 1
                rep_results.append(res)
                print(
                    f"[{args.label}] C={c:<2d} r{r_i+1}/{reps} | 200={res['http_200']}/{res['total_reqs']} "
                    f"429={res['http_429']} | TTFT p50={res['ttft_p50_ms']:5.1f} p95={res['ttft_p95_ms']:5.1f} "
                    f"p99={res['ttft_p99_ms']:5.1f}ms | Agg={res['agg_tps']:5.1f} tok/s "
                    f"| q={res['vllm_queue_mean_ms']} pre={res['vllm_prefill_mean_ms']}ms",
                    flush=True,
                )
            p95s = sorted(r["ttft_p95_ms"] for r in rep_results)
            aggs = sorted(r["agg_tps"] for r in rep_results)
            med_idx = len(rep_results) // 2
            label_runs.append({
                "concurrency": c,
                "repeats": reps,
                "median_ttft_p95_ms": p95s[med_idx],
                "median_agg_tps": aggs[med_idx],
                "min_ttft_p95_ms": p95s[0],
                "max_ttft_p95_ms": p95s[-1],
                "details": rep_results,
            })
        runs_by_label[args.label] = {
            "model": args.model,
            "reqs_per_level": args.reqs,
            "max_tokens": args.max_tokens,
            "repeated_prompt": args.repeated_prompt,
            "levels": label_runs,
        }
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(store, f, indent=2)
        print(f"Saved -> {args.out}")
    else:
        run_sustained(
            args.mode, args.url, args.ca, key, args.model,
            args.concurrency, args.duration, args.max_tokens,
            args.max_temp, scrape_k8s, args.out,
        )


if __name__ == "__main__":
    main()
