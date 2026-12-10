"""IgeFalatok homiletical-aid prototype (phase 3). Local only.

    python -I scripts/igefalat_aid_prototype.py inspect "Jer 14,7-12"        # no API call
    python -I scripts/igefalat_aid_prototype.py generate "Jer 14,7-12" --slug jer14   # ONE API call
    python -I scripts/igefalat_aid_prototype.py estimate                      # corpus-wide size/cost
    python -I scripts/igefalat_aid_prototype.py batch [--budget 10] [--limit N]  # phase 4, resumable
    python -I scripts/igefalat_aid_prototype.py batch --redo-flagged [--max-attempts 2]  # keep the better version
    python -I scripts/igefalat_aid_prototype.py report                        # phase 4 summary

``generate`` refuses to overwrite an existing result and stops once
``MAX_GENERATIONS`` results exist, so the five-call budget cannot be exceeded
by accident. Results (input, prompt, raw + validated output, usage) are written
to the git-ignored ``data/raw/igefalat/phase3/``.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from igefalat import DATA_DIR  # noqa: E402
from igefalat.ai_input import build_input  # noqa: E402
from igefalat.aid import (PROMPT_VERSION, SYSTEM_PROMPT, build_prompt, sources_section,  # noqa: E402
                          strip_unknown_tags, validate)
from igefalat.retrieval import all_groups, connect_ro, find_textus  # noqa: E402

OUT_DIR = DATA_DIR / "phase3"
MAX_GENERATIONS = 5
# USD per 1M tokens, Gemini 2.5 Flash paid tier list price (thinking billed as output).
PRICE_IN, PRICE_OUT = 0.30, 2.50


def _group(conn, query: str):
    groups = find_textus(query, conn)
    if not groups:
        raise SystemExit(f"no textus found for {query!r}")
    return groups[0]


def cmd_inspect(args) -> None:
    conn = connect_ro()
    g = _group(conn, args.ref)
    aid_input = build_input(conn, g)
    print(json.dumps({"reference_core": g.reference_core, "document_keys": [d["doc_key"] for d in g.documents],
                      "dropped": [d["doc_key"] for d in g.dropped], "sword": [d["doc_key"] for d in g.sword],
                      **aid_input.stats()}, ensure_ascii=False, indent=1))
    if args.show:
        print(build_prompt(aid_input))


def cmd_generate(args) -> None:
    from igefalat import gemini

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"{args.slug}.json"
    if out.exists():
        raise SystemExit(f"{out.name} already exists; not spending another call")
    if len(list(OUT_DIR.glob("*.json"))) >= MAX_GENERATIONS:
        raise SystemExit(f"generation budget ({MAX_GENERATIONS}) used up")
    conn = connect_ro()
    g = _group(conn, args.ref)
    aid_input = build_input(conn, g)
    task = build_prompt(aid_input)
    result = gemini.generate(task, SYSTEM_PROMPT)
    raw = result.text.strip()
    check = validate(raw, aid_input)
    cleaned = strip_unknown_tags(raw, aid_input)
    urls = {d["doc_id"]: d["source_url"] for d in g.documents}
    final_md = f"# {aid_input.reference_label} – homiletikai segédanyag\n\n{cleaned}\n\n" + \
        sources_section([t for t in check.cited if t not in check.unknown_tags], aid_input, urls)
    usage = result.usage
    cost = (usage.get("promptTokenCount", 0) * PRICE_IN +
            (usage.get("candidatesTokenCount", 0) + usage.get("thoughtsTokenCount", 0)) * PRICE_OUT) / 1e6
    record = {
        "prompt_version": PROMPT_VERSION, "model": result.model, "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "query": args.ref, "reference_core": g.reference_core,
        "documents": [d["doc_key"] for d in g.documents], "dropped_limitalt": [d["doc_key"] for d in g.dropped],
        "input_stats": aid_input.stats(), "excerpt_tags": {t: e.label for t, e in aid_input.excerpts.items()},
        "prompt_chars": len(SYSTEM_PROMPT) + len(task), "usage": usage, "finish_reason": result.finish_reason,
        "latency_ms": result.latency_ms, "cost_usd": round(cost, 5),
        "validation": check.__dict__, "raw_output": raw, "final_markdown": final_md,
    }
    out.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT_DIR / f"{args.slug}.md").write_text(final_md, encoding="utf-8")
    print(json.dumps({k: record[k] for k in ("reference_core", "usage", "finish_reason", "latency_ms", "cost_usd")},
                     ensure_ascii=False))
    print("validation:", check.problems or "ok", "| words:", check.words, "| tags:", check.tag_counts)


def cmd_estimate(args) -> None:
    """Corpus-wide estimate: input chars per group -> tokens via the measured chars/token ratio."""
    runs = [json.loads(p.read_text(encoding="utf-8")) for p in OUT_DIR.glob("*.json")]
    if not runs:
        raise SystemExit("no measured runs yet")
    ratio = statistics.mean(r["prompt_chars"] / r["usage"]["promptTokenCount"] for r in runs)
    out_tok = statistics.mean(r["usage"].get("candidatesTokenCount", 0) for r in runs)
    think_tok = statistics.mean(r["usage"].get("thoughtsTokenCount", 0) for r in runs)
    conn = connect_ro()
    groups = [g for g in all_groups(conn) if g.documents]
    sizes, skipped = [], 0
    fixed = len(SYSTEM_PROMPT) + 900  # task template around the material
    for g in groups:
        aid_input = build_input(conn, g)
        if not aid_input.own:
            skipped += 1
            continue
        sizes.append(fixed + aid_input.stats()["input_chars"])
    in_tok = [s / ratio for s in sizes]
    total_in, n = sum(in_tok), len(sizes)
    total_out = n * (out_tok + think_tok)
    print(json.dumps({
        "measured_runs": len(runs), "chars_per_token": round(ratio, 2),
        "avg_output_tokens": round(out_tok), "avg_thinking_tokens": round(think_tok),
        "groups_total": len(groups), "groups_without_own_material": skipped, "groups_to_generate": n,
        "input_tokens_avg": round(total_in / n), "input_tokens_total": round(total_in),
        "output_tokens_total": round(total_out),
        "cost_usd_flash": round((total_in * PRICE_IN + total_out * PRICE_OUT) / 1e6, 2),
    }, ensure_ascii=False, indent=1))


def cmd_batch(args) -> None:
    """Resumable full run: one call per textus group, successes are never regenerated."""
    import concurrent.futures as cf

    from igefalat import aid_store, gemini

    raw = connect_ro()
    store = aid_store.connect(Path(args.db) if args.db else aid_store.AIDS_DB_PATH)
    aid_store.set_meta(store, prompt_version=PROMPT_VERSION, system_prompt=SYSTEM_PROMPT, model=gemini.MODEL,
                       price_usd_per_1m={"input": PRICE_IN, "output_incl_thinking": PRICE_OUT})
    done = aid_store.done_ids(store, PROMPT_VERSION)
    redo = aid_store.flagged_ids(store, PROMPT_VERSION, args.max_attempts) if args.redo_flagged else set()
    todo, without_own = [], 0
    for g in sorted((g for g in all_groups(raw) if g.documents), key=lambda g: (g.book_id, g.reference_core)):
        aid_input = build_input(raw, g)
        if not aid_input.own:
            without_own += 1
        elif aid_store.group_id(g) in redo or aid_store.group_id(g) not in done:
            todo.append((g, aid_input))
    if args.limit:
        todo = todo[: args.limit]
    print(f"groups done={len(done)} redo={len(redo)} todo={len(todo)} without_own={without_own} "
          f"spent=${aid_store.spent_usd(store):.4f} budget=${args.budget}", flush=True)

    def call(item):
        g, aid_input = item
        return gemini.generate(build_prompt(aid_input), SYSTEM_PROMPT)

    reserve = 0.01  # USD held back per in-flight call
    pending, queue, n, kept_old = {}, list(todo), 0, 0
    with cf.ThreadPoolExecutor(max_workers=args.workers) as pool:
        try:
            while queue or pending:
                while queue and len(pending) < args.workers and \
                        aid_store.spent_usd(store) + reserve * (len(pending) + 1) <= args.budget:
                    item = queue.pop(0)
                    pending[pool.submit(call, item)] = item
                if not pending:
                    print("budget limit reached; stopping", flush=True)
                    break
                finished, _ = cf.wait(pending, return_when=cf.FIRST_COMPLETED)
                for fut in finished:
                    g, aid_input = pending.pop(fut)
                    base = {"aid_id": aid_store.group_id(g), "reference_label": aid_input.reference_label,
                            "reference_core": g.reference_core, "book_id": g.book_id,
                            "prompt_version": PROMPT_VERSION, "model": gemini.MODEL}
                    n += 1
                    try:
                        rec = aid_store.build_record(raw, g, aid_input, fut.result(), prompt_version=PROMPT_VERSION,
                                                     price_in=PRICE_IN, price_out=PRICE_OUT)
                        row = rec[0]
                        if base["aid_id"] in redo:
                            replaced = aid_store.store_retry(store, *rec)
                            kept_old += not replaced
                            mark = "new" if replaced else "kept-old"
                        else:
                            aid_store.store_result(store, *rec)
                            mark = ""
                        print(f"[{n}/{len(todo)}] {row['status']:7} {mark:8} {row['reference_label']} words={row['words']} "
                              f"${row['cost_usd']:.4f} {json.loads(row['problems']) or ''}", flush=True)
                    except Exception as exc:  # noqa: BLE001 - recorded, retried next run
                        aid_store.store_error(store, base, f"{type(exc).__name__}: {exc}")
                        print(f"[{n}/{len(todo)}] error   {base['reference_label']} {exc}", flush=True)
        except KeyboardInterrupt:
            for fut in pending:
                fut.cancel()
            print("interrupted; finished records are saved, rerun to continue", flush=True)
    print(f"spent=${aid_store.spent_usd(store):.4f} kept_old={kept_old}", flush=True)


def cmd_report(args) -> None:
    from igefalat import aid_store

    path = Path(args.db) if args.db else aid_store.AIDS_DB_PATH
    conn = aid_store.connect(path)
    q = lambda sql, *a: conn.execute(sql, a).fetchall()  # noqa: E731
    problems: dict[str, int] = {}
    for (p,) in q("SELECT problems FROM aids WHERE status = 'flagged'"):
        for item in json.loads(p):
            key = item.split(":")[0].split(" ")[0] if not item.startswith("terjedelem") else "terjedelem"
            problems[key] = problems.get(key, 0) + 1
    words = [w for (w,) in q("SELECT words FROM aids WHERE status != 'error'")]
    print(json.dumps({
        "status": dict(q("SELECT status, COUNT(*) FROM aids GROUP BY status")),
        "prompt_versions": dict(q("SELECT prompt_version, COUNT(*) FROM aids GROUP BY prompt_version")),
        "model_versions": dict(q("SELECT COALESCE(model_version, '?'), COUNT(*) FROM aids GROUP BY 1")),
        "flag_reasons": problems,
        "no_ai_tag": q("SELECT COUNT(*) FROM aids WHERE warnings LIKE '%MI%'")[0][0],
        "words": {"min": min(words, default=0), "median": statistics.median(words) if words else 0,
                  "max": max(words, default=0)},
        "tokens": dict(zip(("prompt", "output", "thinking"), q(
            "SELECT SUM(prompt_tokens), SUM(output_tokens), SUM(thinking_tokens) FROM aids")[0])),
        "cost_usd": round(aid_store.spent_usd(conn), 4),
        "rows": {t: q(f"SELECT COUNT(*) FROM {t}")[0][0] for t in ("aid_passages", "aid_documents", "aid_sources")},
        "db_bytes": path.stat().st_size,
    }, ensure_ascii=False, indent=1))


def cmd_revalidate(args) -> None:
    """Re-run the bullet-tag check on stored aids (no API call); other problems are kept as recorded."""
    import re as _re

    from igefalat import aid_store
    from igefalat.aid import _TAG_GROUP, bullet_items

    conn = aid_store.connect(Path(args.db) if args.db else aid_store.AIDS_DB_PATH)
    changed = 0
    with conn:
        for aid_id, problems, markdown in conn.execute(
                "SELECT aid_id, problems, markdown FROM aids WHERE status IN ('ok', 'flagged')").fetchall():
            body = markdown.split("\n## Források", 1)[0]
            untagged = [i for i in bullet_items(body) if not _TAG_GROUP.search(i)]
            kept = [x for x in json.loads(problems) if not _re.match(r"^\d+ jelöletlen pont$", x)]
            if untagged:
                kept.append(f"{len(untagged)} jelöletlen pont")
            new_problems = json.dumps(kept, ensure_ascii=False)
            if new_problems != problems:
                changed += 1
                conn.execute("UPDATE aids SET problems = ?, status = ? WHERE aid_id = ?",
                             (new_problems, "flagged" if kept else "ok", aid_id))
    print(f"revalidated; {changed} records changed")


def cmd_finalize(args) -> None:
    """Phase 5: fix minor form errors without API calls, then export the distribution artifact."""
    import sqlite3

    from igefalat import aid_store
    from textus_kb import igefalat_runtime

    src = Path(args.db) if args.db else aid_store.AIDS_DB_PATH
    conn = aid_store.connect(src)
    stats = aid_store.finalize(conn)
    out = Path(args.out) if args.out else igefalat_runtime.DEFAULT_DATABASE_PATH
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".part")
    if tmp.exists():
        tmp.unlink()
    dst = sqlite3.connect(tmp)
    conn.backup(dst)
    with dst:
        dst.execute("DELETE FROM aids WHERE status = 'error'")
    dst.execute("VACUUM")
    dst.close()
    conn.close()
    tmp.replace(out)
    status = igefalat_runtime.get_status(out)
    print(json.dumps({**stats, "artifact": str(out), "artifact_bytes": out.stat().st_size,
                      "artifact_sha256": igefalat_runtime.sha256_file(out), "runtime_status": status.reason},
                     ensure_ascii=False, indent=1))


def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("inspect")
    a.add_argument("ref")
    a.add_argument("--show", action="store_true")
    b = sub.add_parser("generate")
    b.add_argument("ref")
    b.add_argument("--slug", required=True)
    sub.add_parser("estimate")
    c = sub.add_parser("batch")
    c.add_argument("--budget", type=float, default=10.0)
    c.add_argument("--workers", type=int, default=4)
    c.add_argument("--limit", type=int, default=0)
    c.add_argument("--db")
    c.add_argument("--redo-flagged", action="store_true", help="regenerate flagged aids, keep the better version")
    c.add_argument("--max-attempts", type=int, default=2, help="with --redo-flagged: stop after this many calls")
    r = sub.add_parser("report")
    r.add_argument("--db")
    v = sub.add_parser("revalidate")
    v.add_argument("--db")
    f = sub.add_parser("finalize")
    f.add_argument("--db")
    f.add_argument("--out")
    args = p.parse_args()
    {"inspect": cmd_inspect, "generate": cmd_generate, "estimate": cmd_estimate, "batch": cmd_batch,
     "report": cmd_report, "revalidate": cmd_revalidate, "finalize": cmd_finalize}[args.cmd](args)


if __name__ == "__main__":
    main()
