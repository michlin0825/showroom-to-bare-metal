#!/usr/bin/env python3
"""Assemble MkDocs `docs/` staging directory from single-source-of-truth repo files.
Strips Dev.to YAML frontmatter, promotes `title:` to H1, rewrites raw GitHub image URLs
to local relative `assets/` paths (full uncompressed Retina PNGs + glightbox zoom),
links the Home roadmap table directly to local Retina articles alongside Dev.to,
and keeps intra-series links inside GitHub Pages.
"""
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
RAW_PREFIX = "https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/"

# (source_blog_rel, pages_rel, devto_url, manifest_label_in_readme, manifest_pages_rel)
POSTS = [
    (
        "blog/01-rhoai35-rtx-a1000-battle-scars.md",
        "track-a/01-rhoai35-rtx-a1000.md",
        "https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5",
        "[manifests/lab-a1](manifests/lab-a1/) · [Dev.to Post #01]",
        "manifests/lab-a1.md",
    ),
    (
        "blog/02-rhoai35-maas-hybrid-governance.md",
        "track-a/02-maas-hybrid-governance.md",
        "https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i",
        "[manifests/lab-a2](manifests/lab-a2/) · [Dev.to Post #02]",
        "manifests/lab-a2.md",
    ),
    (
        "blog/03-rhoai35-evalhub-tmmluplus-sla.md",
        "track-a/03-evalhub-tmmluplus-sla.md",
        "https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel",
        "[manifests/lab-a2](manifests/lab-a2/) · [Dev.to Post #03]",
        "manifests/lab-a2.md",
    ),
    (
        "blog/04-rhoai35-sovereign-zhtw-rag-platform-scars.md",
        "track-a/04-sovereign-zhtw-rag-platform.md",
        "https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k",
        "[manifests/lab-a3](manifests/lab-a3/) · [Dev.to Post #04]",
        "manifests/lab-a3.md",
    ),
    (
        "blog/05-rhoai35-taiwan-pdf-docling-nhia-delta.md",
        "track-a/05-taiwan-pdf-docling-nhia-delta.md",
        "https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402",
        "[manifests/lab-a3](manifests/lab-a3/) · [Dev.to Post #05]",
        "manifests/lab-a3.md",
    ),
    (
        "blog/06-rhoai35-milvus-icu-8gb-gpu-tmmlu-rag.md",
        "track-a/06-milvus-icu-8gb-gpu-tmmlu-rag.md",
        "https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4",
        "[manifests/lab-a3](manifests/lab-a3/) · [Dev.to Post #06]",
        "manifests/lab-a3.md",
    ),
    (
        "blog/07-rhoai35-nemo-guardrails-taiwan-pdpa.md",
        "track-a/07-nemo-guardrails-taiwan-pdpa.md",
        "https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7",
        "[manifests/lab-a4](manifests/lab-a4/) · [Dev.to Post #07]",
        "manifests/lab-a4.md",
    ),
    (
        "blog/08-rhoai35-agentops-mlflow-tracing-mcp.md",
        "track-a/08-agentops-mlflow-tracing-mcp.md",
        "https://dev.to/michlin0825/debugging-silent-http-200-failures-in-enterprise-ai-agents-mlflow-314-tracing-langgraph-mcp-4pmp",
        "[manifests/lab-a5](manifests/lab-a5/) · [Dev.to Post #08]",
        "manifests/lab-a5.md",
    ),
    (
        "blog/h1-rosa-hcp-day1-baseline-tco.md",
        "track-h/h1-rosa-hcp-day1-baseline-tco.md",
        "https://dev.to/michlin0825/from-bare-metal-to-managed-cloud-without-starting-over-designing-your-rosa-hcp-baseline-pgo",
        "",
        "",
    ),
    (
        "blog/h2-rosa-hcp-regulated-perimeter.md",
        "track-h/h2-rosa-hcp-regulated-perimeter.md",
        "https://dev.to/michlin0825/the-only-version-regulated-enterprises-accept-private-rosa-hcp-inside-an-aws-sra-multi-account-3pkk",
        "",
        "",
    ),
    (
        "blog/h3-rosa-hcp-karpenter-autonode-finops.md",
        "track-h/h3-rosa-hcp-karpenter-autonode-finops.md",
        "https://dev.to/michlin0825/rosa-hcp-karpenter-autonode-vs-cluster-autoscaler-cutting-compute-40-44k6",
        "",
        "",
    ),
    (
        "blog/h4-rosa-hcp-rhoai-keda-karpenter-gpu.md",
        "track-h/h4-rosa-hcp-rhoai-keda-karpenter-gpu.md",
        "https://dev.to/michlin0825/elastic-ai-on-rosa-hcp-rhoai-35-keda-karpenter-gpus-zero-drop-sse-375k",
        "",
        "",
    ),
]

MANIFEST_READMES = [
    ("manifests/lab-a1/README.md", "manifests/lab-a1.md"),
    ("manifests/lab-a2/README.md", "manifests/lab-a2.md"),
    ("manifests/lab-a3/README.md", "manifests/lab-a3.md"),
    ("manifests/lab-a4/README.md", "manifests/lab-a4.md"),
    ("manifests/lab-a5/README.md", "manifests/lab-a5.md"),
]

TRACK_HUBS = [
    ("tracks/track-a.md", "track-a/index.md"),
    ("tracks/track-h.md", "track-h/index.md"),
]

DEVTO_TO_DST = {
    devto_url: dst_rel
    for _, dst_rel, devto_url, _, _ in POSTS
    if devto_url
}


def convert_devto_post(src: Path, dst: Path, devto_url: str) -> None:
    text = src.read_text(encoding="utf-8")
    title = None
    m = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n", text, re.S)
    if m:
        fm = m.group(1)
        tm = re.search(r'^title:\s*"?(.*?)"?\s*$', fm, re.M)
        if tm:
            title = tm.group(1).strip()
        text = text[m.end():].lstrip()
    # Strip optional `?v=N` cache-buster query strings when linking locally in Pages
    text = re.sub(
        re.escape(RAW_PREFIX) + r"([^\s)\"?]+)(?:\?[^\s)\"]*)?",
        r"../assets/\1",
        text,
    )
    # Keep cross-post links & Prev/Next navigation inside the full Retina Pages site (same-track & cross-track)
    src_dir = dst.parent.relative_to(DOCS).as_posix()
    for url, tgt_rel in DEVTO_TO_DST.items():
        tgt_parts = tgt_rel.split("/")
        rel_link = tgt_parts[-1] if tgt_parts[0] == src_dir else f"../{tgt_rel}"
        text = text.replace(f"({url})", f"({rel_link})")
    if devto_url:
        banner = (
            f"> *Full Retina Edition — click any diagram or terminal proof to zoom · "
            f"[Read / Discuss on Dev.to]({devto_url})*\n\n"
        )
    else:
        banner = (
            "> *Full Retina Edition — click any diagram or terminal proof to zoom · "
            "[Follow the Series on Dev.to](https://dev.to/michlin0825)*\n\n"
        )
    if title:
        text = f"# {title}\n\n{banner}{text}"
    else:
        text = f"{banner}{text}"
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(text, encoding="utf-8", newline="\n")


def main() -> None:
    if DOCS.exists():
        shutil.rmtree(DOCS)
    DOCS.mkdir(parents=True)

    # 1. Copy full uncompressed Retina assets
    shutil.copytree(ROOT / "assets", DOCS / "assets")

    # 2. Landing page from README.md — rewrite Pages article, track hub, & manifest links to local relative paths
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    pages_base = "https://michlin0825.github.io/showroom-to-bare-metal/"
    for _, dst_rel, _, _, manifest_rel in POSTS:
        pages_url = pages_base + dst_rel[:-3] + "/"
        readme = readme.replace(f"({pages_url})", f"({dst_rel})")
        if manifest_rel:
            lab_dir = manifest_rel[:-3] + "/"
            readme = readme.replace(f"({lab_dir})", f"({manifest_rel})")
    for track_src, track_dst in TRACK_HUBS:
        readme = readme.replace(f"({track_src})", f"({track_dst})")
    readme = readme.replace(
        "(scripts/pre-commit-secret-guard.sh)",
        "(https://github.com/michlin0825/showroom-to-bare-metal/blob/main/scripts/pre-commit-secret-guard.sh)",
    )
    (DOCS / "index.md").write_text(readme, encoding="utf-8", newline="\n")

    # 2b. Build dedicated per-track TOC hub pages (tracks/track-*.md -> docs/track-*/index.md)
    for track_src, track_dst in TRACK_HUBS:
        src = ROOT / track_src
        dst = DOCS / track_dst
        dst.parent.mkdir(parents=True, exist_ok=True)
        hub = src.read_text(encoding="utf-8")
        hub = hub.replace("(../README.md)", "(../index.md)")
        for other_src, other_dst in TRACK_HUBS:
            other_name = Path(other_src).name
            hub = hub.replace(f"({other_name})", f"(../{other_dst})")
        # Rewrite live article Pages URLs & manifest links inside Track A hub to local relative Pages paths
        for _, dst_rel, _, _, manifest_rel in POSTS:
            pages_url = pages_base + dst_rel[:-3] + "/"
            if Path(dst_rel).parent == Path(track_dst).parent:
                hub = hub.replace(f"({pages_url})", f"({Path(dst_rel).name})")
            else:
                hub = hub.replace(f"({pages_url})", f"(../{dst_rel})")
            if manifest_rel:
                lab_dir = "../" + manifest_rel[:-3] + "/"
                hub = hub.replace(f"({lab_dir})", f"(../{manifest_rel})")
        dst.write_text(hub, encoding="utf-8", newline="\n")

    # 3. Convert Dev.to blog posts cleanly
    for src_rel, dst_rel, devto_url, _, _ in POSTS:
        convert_devto_post(ROOT / src_rel, DOCS / dst_rel, devto_url)

    # 4. Copy lab manifest READMEs cleanly (rewrite local YAML/script links to GitHub blobs)
    gh_blob = "https://github.com/michlin0825/showroom-to-bare-metal/blob/main"
    for src_rel, dst_rel in MANIFEST_READMES:
        src = ROOT / src_rel
        dst = DOCS / dst_rel
        lab_dir_rel = Path(src_rel).parent.as_posix()
        dst.parent.mkdir(parents=True, exist_ok=True)
        body = src.read_text(encoding="utf-8")
        for blog_rel, pages_rel, devto_url, _, _ in POSTS:
            body = body.replace(f"../../{blog_rel}", f"../{pages_rel}")
            if devto_url:
                body = body.replace(f"({devto_url})", f"(../{pages_rel})")
        def _rewrite_manifest_file(match: re.Match) -> str:
            target = match.group(1)
            if target.startswith(("http://", "https://", "#", "../")):
                return match.group(0)
            if (src.parent / target).is_file():
                return f"]({gh_blob}/{lab_dir_rel}/{target})"
            return match.group(0)
        body = re.sub(r"\]\(([^)]+)\)", _rewrite_manifest_file, body)
        dst.write_text(body, encoding="utf-8", newline="\n")

    print(f"BUILD_DOCS_OK: generated {len(POSTS)} posts + {len(TRACK_HUBS)} track hubs + {len(MANIFEST_READMES)} manifest guides -> {DOCS}")


if __name__ == "__main__":
    main()
