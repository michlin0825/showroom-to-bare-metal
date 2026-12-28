#!/usr/bin/env python3
"""Lab A2 — Direct Parquet/CSV Taiwan TMMLU+ (ikala/tmmluplus) Evaluator via MaaS.
Bypasses HF datasets>=4.0's ban on legacy dataset loader scripts (`tmmluplus.py`)
by reading the raw official `administrative_law_test.csv` directly over HTTPS.
Compares Local Sovereign 3B (RTX A1000) vs. External Cloud-Burst Nemotron 3.5.
"""
import csv
import io
import json
import os
import random
import re
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request

CSV_URL = (
    "https://huggingface.co/datasets/ikala/tmmluplus/resolve/main/"
    "data/administrative_law_test.csv"
)
MAAS_URL = os.environ.get(
    "MAAS_URL", "https://maas.apps.ai.lab.local/v1/chat/completions"
)
KEY = os.environ["GOLD_KEY"]
N = int(sys.argv[1]) if len(sys.argv) > 1 else 10
CA_BUNDLE = os.environ.get("CA_BUNDLE", "/tmp/ocp-a2-ingress-ca.crt")
CTX_MAAS = ssl.create_default_context(cafile=CA_BUNDLE)

MODELS = [
    ("Local 3B (RTX A1000)", "publishers/sr-a2-evalhub-maas/models/llama-32-3b-instruct", 16),
    ("Cloud 120B (Nemotron Super)", "nvidia-llama-33-70b", 2500),
]


def fetch_questions(limit: int):
    req = urllib.request.Request(CSV_URL, headers={"User-Agent": "lab-a2-eval/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        text = r.read().decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(text)))
    return rows[:limit]


def ask(model_id: str, max_tok: int, row: dict) -> str:
    prompt = (
        "以下是台灣行政法單選題，請直接回答正確選項的單一英文字母（A、B、C 或 D），"
        "不要加多餘解釋。\n"
        f"題目：{row['question']}\n"
        f"A. {row['A']}\nB. {row['B']}\nC. {row['C']}\nD. {row['D']}\n答案："
    )
    payload = {
        "model": model_id,
        "max_tokens": max_tok,
        "temperature": 0.0,
        "messages": [{"role": "user", "content": prompt}],
    }
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        MAAS_URL,
        data=body,
        headers={
            "Authorization": f"Bearer {KEY}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    data = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, context=CTX_MAAS, timeout=120) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            break
        except urllib.error.HTTPError as e:
            if e.code in (429, 502, 503, 504) and attempt < 2:
                ra = e.headers.get("Retry-After") if e.headers else None
                wait = float(ra) if ra and ra.isdigit() else 2 * (2 ** attempt)
                time.sleep(wait + random.uniform(0.0, 1.0))
                continue
            raise
        except (socket.timeout, TimeoutError, urllib.error.URLError):
            if attempt < 2:
                time.sleep(2 * (2 ** attempt) + random.uniform(0.0, 1.0))
                continue
            return "T"
    if not data:
        return "T"
    msg = data["choices"][0]["message"]
    content = (msg.get("content") or "").strip()
    if content:
        m = re.findall(r"\b([ABCD])\b", content.upper())
        if m:
            return m[-1]
        m2 = re.findall(r"([ABCD])", content.upper())
        return m2[-1] if m2 else "?"
    # Fallback only if a reasoning model still exhausted max_tokens:
    rc = (msg.get("reasoning_content") or "").strip()
    m3 = re.findall(r"(?:答案|answer|option)[^ABCD]{0,8}([ABCD])", rc, re.I)
    return m3[-1].upper() if m3 else "?"


def main():
    qs = fetch_questions(N)
    print(f"Loaded {len(qs)} real Taiwan TMMLU+ (administrative_law) questions from ikala/tmmluplus\n")
    scores = {}
    per_q = []
    for i, row in enumerate(qs, 1):
        gold = row["answer"].strip().upper()
        entry = {"i": i, "q": row["question"], "gold": gold, "preds": {}}
        for label, mid, mtok in MODELS:
            pred = ask(mid, mtok, row)
            entry["preds"][label] = pred
            scores[label] = scores.get(label, 0) + (1 if pred == gold else 0)
        per_q.append(entry)
        p0 = entry["preds"][MODELS[0][0]]
        p1 = entry["preds"][MODELS[1][0]]
        mark0 = "OK" if p0 == gold else "XX"
        mark1 = "OK" if p1 == gold else "XX"
        max_q = 18 if os.environ.get("TMMLU_COMPACT") == "1" else 34
        qshort = entry["q"][:max_q] + ("..." if len(entry["q"]) > max_q else "")
        print(f"Q{i:02d} [Ans={gold}] | 3B={p0}({mark0}) | 120B={p1}({mark1}) | {qshort}", flush=True)

    print("\n=== TMMLU+ Taiwan Administrative Law (zh-TW) Scorecard ===")
    for label, _, _ in MODELS:
        ok = scores.get(label, 0)
        print(f"  {label:<28s}: {ok}/{len(qs)} ({ok * 100.0 / len(qs):.0f}%)")
    if os.environ.get("TMMLU_COMPACT") == "1":
        return

    # Show up to 2 full Taiwan zh-TW questions (all 4 options) where 3B missed & Cloud nailed it
    shown = 0
    for e in per_q:
        p0 = e["preds"][MODELS[0][0]]
        p1 = e["preds"][MODELS[1][0]]
        if p0 != e["gold"] and p1 == e["gold"]:
            r = qs[e["i"] - 1]
            print(f"\n=== Sample #{shown+1} (Q{e['i']:02d}: Ans={e['gold']} | 3B={p0} XX vs 120B={p1} OK) ===")
            print(f"Q: {r['question']}")
            for opt in ("A", "B", "C", "D"):
                tag = " <-- CORRECT" if opt == e["gold"] else ""
                print(f"  {opt}. {r[opt]}{tag}")
            shown += 1
            if shown >= 2:
                break


if __name__ == "__main__":
    main()
