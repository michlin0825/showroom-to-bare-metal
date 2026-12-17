#!/usr/bin/env python3
"""Assemble MkDocs `docs/` staging directory from single-source-of-truth repo files.
Strips Dev.to YAML frontmatter, promotes `title:` to H1, and rewrites raw GitHub
image URLs to local relative `assets/` paths so GitHub Pages serves full Retina PNGs.
"""
import os
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
RAW_PREFIX = "https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/"

POSTS = [
    ("blog/01-rhoai35-rtx-a1000-battle-scars.md", "track-a/01-rhoai35-rtx-a1000.md"),
    ("blog/02-rhoai35-maas-hybrid-governance.md", "track-a/02-maas-hybrid-governance.md"),
    ("blog/03-rhoai35-evalhub-tmmluplus-sla.md", "track-a/03-evalhub-tmmluplus-sla.md"),
    ("blog/04-rhoai35-sovereign-zhtw-rag-platform-scars.md", "track-a/04-sovereign-zhtw-rag-platform.md"),
    ("blog/05-rhoai35-taiwan-pdf-docling-nhia-delta.md", "track-a/05-taiwan-pdf-docling-nhia-delta.md"),
    ("blog/06-rhoai35-milvus-icu-8gb-gpu-tmmlu-rag.md", "track-a/06-milvus-icu-8gb-gpu-tmmlu-rag.md"),
    ("blog/07-rhoai35-nemo-guardrails-taiwan-pdpa.md", "track-a/07-nemo-guardrails-taiwan-pdpa.md"),
]

MANIFEST_READMES = [
    ("manifests/lab-a1/README.md", "manifests/lab-a1.md"),
    ("manifests/lab-a2/README.md", "manifests/lab-a2.md"),
    ("manifests/lab-a3/README.md", "manifests/lab-a3.md"),
    ("manifests/lab-a4/README.md", "manifests/lab-a4.md"),
]


def convert_devto_post(src: Path, dst: Path) -> None:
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
    if title:
        text = f"# {title}\n\n{text}"
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(text, encoding="utf-8", newline="\n")


def main() -> None:
    if DOCS.exists():
        shutil.rmtree(DOCS)
    DOCS.mkdir(parents=True)

    # 1. Copy full uncompressed Retina assets
    shutil.copytree(ROOT / "assets", DOCS / "assets")

    # 2. Landing page from README.md (link relative paths to Pages or GitHub)
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    readme = readme.replace("(manifests/lab-a1/)", "(manifests/lab-a1.md)")
    readme = readme.replace("(manifests/lab-a2/)", "(manifests/lab-a2.md)")
    readme = readme.replace("(manifests/lab-a3/)", "(manifests/lab-a3.md)")
    readme = readme.replace("(manifests/lab-a4/)", "(manifests/lab-a4.md)")
    readme = readme.replace("(scripts/pre-commit-secret-guard.sh)", "(https://github.com/michlin0825/showroom-to-bare-metal/blob/main/scripts/pre-commit-secret-guard.sh)")
    (DOCS / "index.md").write_text(readme, encoding="utf-8", newline="\n")

    # 3. Convert Dev.to blog posts cleanly
    for src_rel, dst_rel in POSTS:
        convert_devto_post(ROOT / src_rel, DOCS / dst_rel)

    # 4. Copy lab manifest READMEs cleanly
    for src_rel, dst_rel in MANIFEST_READMES:
        src = ROOT / src_rel
        dst = DOCS / dst_rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        body = src.read_text(encoding="utf-8")
        body = body.replace("../../blog/01-rhoai35-rtx-a1000-battle-scars.md", "../track-a/01-rhoai35-rtx-a1000.md")
        body = body.replace("../../blog/02-rhoai35-maas-hybrid-governance.md", "../track-a/02-maas-hybrid-governance.md")
        body = body.replace("../../blog/03-rhoai35-evalhub-tmmluplus-sla.md", "../track-a/03-evalhub-tmmluplus-sla.md")
        body = body.replace("../../blog/04-rhoai35-sovereign-zhtw-rag-platform-scars.md", "../track-a/04-sovereign-zhtw-rag-platform.md")
        body = body.replace("../../blog/05-rhoai35-taiwan-pdf-docling-nhia-delta.md", "../track-a/05-taiwan-pdf-docling-nhia-delta.md")
        body = body.replace("../../blog/06-rhoai35-milvus-icu-8gb-gpu-tmmlu-rag.md", "../track-a/06-milvus-icu-8gb-gpu-tmmlu-rag.md")
        body = body.replace("../../blog/07-rhoai35-nemo-guardrails-taiwan-pdpa.md", "../track-a/07-nemo-guardrails-taiwan-pdpa.md")
        dst.write_text(body, encoding="utf-8", newline="\n")

    print(f"BUILD_DOCS_OK: generated {len(POSTS)} posts + {len(MANIFEST_READMES)} manifest guides -> {DOCS}")


if __name__ == "__main__":
    main()
