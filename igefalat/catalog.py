"""Crawl the Apache/nginx directory listing, pick one file per document and
download it resumably.

One *document* is a listing path without its extension; the same document is
often published as doc+odt or rtf+sxw. We keep the single best format
(``FORMAT_PRIORITY``) so the corpus has no format duplicates.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

from igefalat import BASE_URL, CORPUS_DIR, MANIFEST_PATH

FORMAT_PRIORITY = ("odt", "docx", "sxw", "doc", "rtf", "htm", "txt")
USER_AGENT = "TextusCorpusFetcher/1.0"
_ROW = re.compile(r'<a href="([^"]+)">[^<]*</a>\s+(\d\d-\w{3}-\d{4} \d\d:\d\d)\s+(\d+|-)')


def _get(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def parse_listing(html: str) -> list[tuple[str, str, int | None]]:
    """Return (href, modified, size) rows; size is None for directories."""
    rows = []
    for href, modified, size in _ROW.findall(html):
        if href == "../":
            continue
        rows.append((href, modified, None if size == "-" else int(size)))
    return rows


def crawl(base_url: str = BASE_URL) -> list[dict]:
    files: list[dict] = []
    pending = [""]
    while pending:
        rel = pending.pop()
        html = _get(base_url + rel).decode("utf-8", "replace")
        for href, modified, size in parse_listing(html):
            if href.endswith("/"):
                pending.append(rel + href)
            else:
                files.append(
                    {
                        "path": urllib.parse.unquote(rel + href),
                        "url": base_url + rel + href,
                        "modified": modified,
                        "size": size,
                    }
                )
    return sorted(files, key=lambda f: f["path"])


def doc_id_for(doc_key: str) -> str:
    return hashlib.sha1(doc_key.encode("utf-8")).hexdigest()[:16]


def select_documents(files: list[dict]) -> list[dict]:
    """Group listing files into documents and keep the best format of each.

    Top-level files (the collection's own description, ``Ismerteto.*``) are
    not sermon-aid documents and are skipped.
    """
    groups: dict[str, list[dict]] = {}
    for f in files:
        if "/" not in f["path"]:
            continue
        stem, _, ext = f["path"].rpartition(".")
        if ext.lower() not in FORMAT_PRIORITY:
            continue
        groups.setdefault(stem, []).append(f)
    docs = []
    for key, variants in sorted(groups.items()):
        variants.sort(key=lambda f: FORMAT_PRIORITY.index(f["path"].rpartition(".")[2].lower()))
        best = variants[0]
        ext = best["path"].rpartition(".")[2].lower()
        doc_id = doc_id_for(key)
        docs.append(
            {
                "doc_id": doc_id,
                "doc_key": key,
                "format": ext,
                "url": best["url"],
                "listing_path": best["path"],
                "modified": best["modified"],
                "size": best["size"],
                "local_file": f"{doc_id}.{ext}",
                "available_formats": [v["path"].rpartition(".")[2].lower() for v in variants],
            }
        )
    return docs


def build_manifest(path: Path = MANIFEST_PATH) -> dict:
    files = crawl()
    docs = select_documents(files)
    manifest = {
        "source": BASE_URL,
        "crawled_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "listing_files": len(files),
        "documents": docs,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    return manifest


def load_manifest(path: Path = MANIFEST_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def download(manifest: dict, corpus_dir: Path = CORPUS_DIR, delay: float = 0.2, log=print) -> dict:
    """Download every manifest document; skips files already complete.

    Writes to ``.part`` first, so an interrupted run never leaves a truncated
    file under the final name.
    """
    corpus_dir.mkdir(parents=True, exist_ok=True)
    stats = {"downloaded": 0, "skipped": 0, "failed": []}
    for i, doc in enumerate(manifest["documents"], 1):
        target = corpus_dir / doc["local_file"]
        if target.exists() and target.stat().st_size == doc["size"]:
            stats["skipped"] += 1
            continue
        try:
            data = _get(doc["url"], timeout=120)
            if len(data) != doc["size"]:
                raise IOError(f"size mismatch {len(data)} != {doc['size']}")
            part = target.with_suffix(target.suffix + ".part")
            part.write_bytes(data)
            part.replace(target)
            stats["downloaded"] += 1
        except Exception as exc:  # keep going; failures are reported
            stats["failed"].append({"doc_id": doc["doc_id"], "error": str(exc)})
        if i % 100 == 0:
            log(f"{i}/{len(manifest['documents'])} {stats['downloaded']} new, {stats['skipped']} skipped")
        time.sleep(delay)
    return stats
