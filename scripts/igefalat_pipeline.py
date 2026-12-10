"""IgeFalatok local pipeline CLI.

    python -I scripts/igefalat_pipeline.py download        # crawl + resumable download
    python -I scripts/igefalat_pipeline.py build [--sample] [--only N] [--ids a,b] [--rebuild] [--db PATH]

Run with ``-I``: the corpus is untrusted downloaded data, so the interpreter
must not pick up modules from the current directory.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from igefalat import DB_PATH, MANIFEST_PATH  # noqa: E402
from igefalat import catalog  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    dl = sub.add_parser("download")
    dl.add_argument("--recrawl", action="store_true")
    b = sub.add_parser("build")
    b.add_argument("--db", default=str(DB_PATH))
    b.add_argument("--ids", default="", help="comma-separated doc_ids")
    b.add_argument("--only", type=int, default=0, help="process the first N docs")
    b.add_argument("--rebuild", action="store_true", help="reprocess even if up to date")
    b.add_argument("--sample", action="store_true", help="only the deterministic 30-document QA sample")
    args = parser.parse_args(argv)

    if args.cmd == "download":
        if args.recrawl or not MANIFEST_PATH.exists():
            manifest = catalog.build_manifest()
            print(f"listing files: {manifest['listing_files']}, documents: {len(manifest['documents'])}")
        manifest = catalog.load_manifest()
        stats = catalog.download(manifest)
        print(json.dumps(stats, ensure_ascii=False))
        return 1 if stats["failed"] else 0

    from igefalat import pipeline

    manifest = catalog.load_manifest()
    docs = manifest["documents"]
    if args.ids:
        wanted = set(args.ids.split(","))
        docs = [d for d in docs if d["doc_id"] in wanted]
    if args.sample:
        from igefalat.sample import pick_sample

        docs = pick_sample(docs)
    if args.only:
        docs = docs[: args.only]
    stats = pipeline.build(docs, Path(args.db), rebuild=args.rebuild)
    print(json.dumps(stats, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
