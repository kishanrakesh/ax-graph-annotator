"""Freeze completed database labels in the JSON format existing model tools read.

Example: python app/export_annotations.py --data data --output /tmp/stage2-labels
Use --sites page1 page2 to require those pages; each must have three completions.
Output must not exist. No source capture, legacy JSON or database is overwritten.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import hashlib

from flask import g
import annotation_store as store
import web_annotator as wa
import optional_review


def shown_states(record, shown):
    """A walk record with answers only for the walk's own sources (walk cap: never-asked sources stay out)."""
    return {**record, "states": {k: v for k, v in record.get("states", {}).items() if k in shown}}


def export(data_dir, output, sites=None):
    store.require_exports_open()
    data_dir, output = Path(data_dir), Path(output)
    if output.exists():
        raise ValueError("Export output already exists; choose a new directory.")
    if not os.environ.get("DATABASE_URL") and not (data_dir / "annotations.sqlite3").exists():
        raise ValueError("No live SQLite database to export.")
    wa.DATA_DIR = data_dir
    with wa.app.app_context(), store.transaction(data_dir) as db:
        g.annotation_db = db
        store.withdrawn_codes(db)
        candidates = sites if sites is not None else [
            p.name for p in sorted(data_dir.iterdir()) if p.is_dir() and (p / "page.graph.json").exists()]
        pages = {}
        for site in candidates:
            if wa.is_practice(site):
                if sites is not None:
                    raise ValueError('Practice pages cannot be exported.')
                continue
            codes = wa.completed_codes(site)[:wa.ANNOTATORS_PER_PAGE]
            if len(codes) < wa.ANNOTATORS_PER_PAGE:
                if sites is not None:
                    raise ValueError(f"{site}: needs {wa.ANNOTATORS_PER_PAGE} valid completions.")
                continue
            shown = wa.shown_source_ids(site)  # the walk's sources: a capped page's shown 50
            pages[site] = {"annotations": wa.counted_annotations(site),
                           "reviews": {code: shown_states(wa.current_walk(site, code), shown) for code in codes},
                           "optional_reviews": {code: optional_review.answered_pairs(db, site, code, wa.fingerprints(site))
                                                for code in codes},
                           **wa.fingerprints(site)}
        if not pages:
            raise ValueError("No pages have enough valid completions.")
        # Gather everything before writing so an incomplete requested page cannot
        # leave a plausible partial export. On I/O failure remove only our new output.
        output.mkdir(parents=True)
        try:
            for site, records in pages.items():
                dest = output / site
                dest.mkdir()
                for name in ("page.graph.json", "snapshot.html"):
                    shutil.copy2(data_dir / site / name, dest / name)
                    key = "graph_sha256" if name == "page.graph.json" else "snapshot_sha256"
                    if hashlib.sha256((dest / name).read_bytes()).hexdigest() != records[key]:
                        raise ValueError(f"{site}: capture changed during export; freeze it and retry.")
                for name in ("annotations", "reviews", "optional_reviews"):
                    (dest / f"{name}.json").write_text(json.dumps(records[name], indent=2), encoding="utf-8")
            manifest = {"selection": "first three current valid completions", "pages": {
                site: {key: value for key, value in records.items() if key not in {"annotations", "reviews", "optional_reviews"}}
                for site, records in pages.items()}}
            (output / "export.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        except BaseException:
            shutil.rmtree(output)
            raise
    return list(pages)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--sites", nargs="+")
    args = parser.parse_args()
    print("Exported:", ", ".join(export(args.data, args.output, args.sites)))
