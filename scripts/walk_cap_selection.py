#!/usr/bin/env python3
"""Put the walk cap's selection on record before launch (Kishan, 17 Dec 2026; docs/DEVIATIONS.md).

For every page in the study's page set (a folder in --data with page.graph.json and snapshot.html,
practice_ pages excluded, as the tool counts them), prints the page's walk sources and how many the
walk shows, and writes the shown node ids per page, in page order, and each page's chance of being
drawn (shown / walk_sources, the same for every walk source on the page; the approved application says
the tool saves "each element's chance of being drawn") to --output:

    python scripts/walk_cap_selection.py --data data --output docs/WALK_CAP_SELECTION.json

A page's sample depends on the study seed, the cap, the page's folder name and its graph, so run it
again after the final pages are loaded and after any recapture or rename; the file then holds what
volunteers see. graph_sha256 equals the fingerprint every annotation of that capture carries. The
file has no timestamp: an unchanged selection rewrites identical bytes, so `git diff` shows changes.
Reads files only; no database, no network.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import guided_walk  # noqa: E402
from xpath_annotator import interactive_widget_roles  # noqa: E402

RULE = ("A page with more walk sources than `cap` shows `cap` of them: each source, in page order, gets "
        "one random.Random(f'{seed}:walk-cap:{page}').random() key and the `cap` smallest keys are shown, "
        "in page order (app/guided_walk.py capped). Pages with `cap` or fewer show every source.")
CHANCE_RULE = ("The draw is uniform, so every walk source on a page has the same chance of being drawn: that "
               "page's `chance`, shown / walk_sources (1.0 when every source is shown).")


def study_pages(data_dir):
    return [p for p in sorted(Path(data_dir).iterdir()) if p.is_dir() and not p.name.startswith("practice_")
            and (p / "page.graph.json").exists() and (p / "snapshot.html").exists()]


def selection(data_dir):
    roles = interactive_widget_roles()
    pages = {}
    for page in study_pages(data_dir):
        raw = (page / "page.graph.json").read_bytes()
        every = guided_walk.sources(json.loads(raw), roles)
        shown = guided_walk.capped(every, page.name)
        pages[page.name] = {"graph_sha256": hashlib.sha256(raw).hexdigest(), "walk_sources": len(every),
                            "shown": len(shown), "chance": len(shown) / len(every) if every else 1.0,
                            "node_ids": [source["node_id"] for source in shown]}
    return {"cap": guided_walk.WALK_CAP, "seed": guided_walk.STUDY_SEED, "rule": RULE, "chance_rule": CHANCE_RULE,
            "pages": pages}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--output", type=Path, default=ROOT / "docs" / "WALK_CAP_SELECTION.json")
    args = parser.parse_args(argv)
    record = selection(args.data)
    print(f"Walk cap {record['cap']}, study seed {record['seed']}: walk sources -> shown")
    for name, page in record["pages"].items():
        print(f"{name}\t{page['walk_sources']} -> {page['shown']}")
    capped = sum(page["shown"] < page["walk_sources"] for page in record["pages"].values())
    args.output.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(f"{len(record['pages'])} pages, {capped} capped. Written: {args.output}")
    return record


if __name__ == "__main__":
    main()
