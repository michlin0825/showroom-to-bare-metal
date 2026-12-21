#!/usr/bin/env python3
"""Lab A3 Helper — Upload PDFs to MinIO (firing live S3 webhook -> KFP v2) & verify Milvus 2.5."""
import json
import os
import ssl
import sys
import urllib.request
import boto3
from pymilvus import MilvusClient

S3_URL = os.environ.get("S3_ENDPOINT", "http://minio.minio.svc.cluster.local:9000")
BUCKET = "s3-a3-rag-docs"
MILVUS_URI = os.environ.get("MILVUS_URI", "http://milvus.sr-a3-rag-zhtw.svc.cluster.local:19530")
DSPA = os.environ.get("KFP_ENDPOINT", "https://ds-pipeline-dspa.sr-a3-rag-zhtw.svc.cluster.local:8443")
COL = "taiwan_sovereign_rag"


def cmd_upload(rel_path: str):
    local = os.path.join("/tmp/work/corpus", rel_path)
    s3 = boto3.client("s3", endpoint_url=S3_URL)
    s3.upload_file(local, BUCKET, rel_path)
    print(f"[S3-UPLOADED] {local} -> s3://{BUCKET}/{rel_path} (webhook event fired!)")


def cmd_runs():
    tok = open("/var/run/secrets/kubernetes.io/serviceaccount/token").read().strip()
    ca = "/var/run/secrets/kubernetes.io/serviceaccount/service-ca.crt"
    ctx = ssl.create_default_context(cafile=ca)
    req = urllib.request.Request(
        f"{DSPA}/apis/v2beta1/runs?page_size=15&sort_by=created_at%20desc",
        headers={"Authorization": f"Bearer {tok}"},
    )
    with urllib.request.urlopen(req, context=ctx, timeout=20) as r:
        runs = json.loads(r.read().decode()).get("runs", [])
    print(f"{'RUN_NAME':<40s} {'STATE':<12s} {'CREATED_AT'}")
    for x in runs:
        print(f"{x.get('display_name','')[:39]:<40s} {x.get('state',''):<12s} {x.get('created_at','')[:19]}")


def cmd_milvus():
    c = MilvusClient(uri=MILVUS_URI)
    if not c.has_collection(COL):
        print(f"[MILVUS] Collection '{COL}' does not exist yet.")
        return
    c.load_collection(COL)
    rows = c.query(
        COL,
        filter='id >= 0',
        output_fields=["domain", "company_code", "clause_id", "source_file", "effective_date", "status", "chunk_kind"],
        limit=16000,
    )
    print(f"\n=== Milvus 2.5 Collection '{COL}' Verification (Total Chunks = {len(rows)}) ===")
    summary = {}
    for r in rows:
        k = (r["domain"], r["company_code"], r["source_file"], r["effective_date"], r["status"])
        summary[k] = summary.get(k, 0) + 1
    for (dom, comp, src, eff, st), cnt in sorted(summary.items()):
        print(f"  [{st.upper():10s}] {dom:4s} | {comp:4s} | {eff:10s} | {cnt:3d} chunks | {src}")
    # Also show 2 sample chunk texts for visual proof
    samples = c.query(COL, filter='status == "active"', output_fields=["source_file", "page_num", "clause_id", "text"], limit=2)
    for i, s in enumerate(samples, 1):
        print(f"\n--- Sample Chunk #{i} ({s['source_file']} p.{s['page_num']} clause={s['clause_id']}) ---")
        print(s["text"][:280].replace("\n", " "))


if __name__ == "__main__":
    action = sys.argv[1]
    if action == "upload":
        for p in sys.argv[2:]:
            cmd_upload(p)
    elif action == "runs":
        cmd_runs()
    elif action == "milvus":
        cmd_milvus()
