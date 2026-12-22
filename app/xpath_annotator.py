"""
Run XPath-based annotation on a snapshot and map annotations to graph nodes.

Usage:
    python app/xpath_annotator.py --manifest data/google_page/manifest.json
    python app/xpath_annotator.py --snapshot data/google_page/snapshot.html --output data/google_page/annotations.json

Arguments:
    --manifest  Path to manifest.json (recommended — paths are resolved automatically)
    --snapshot  Path to snapshot.html (fallback if no manifest)
    --output    Output path for annotations.json (fallback if no manifest)
    --graph     Optional: path to graph.json for annotation-to-node mapping
"""

#app/xpath_annotator.py
import json
from pathlib import Path
import argparse

import yaml

REPO = Path(__file__).resolve().parents[1]
_WRAPPER_ROLES = {"generic", "none", "presentation", "", None}


def interactive_widget_roles() -> set:
    """Frozen source-candidate (interactive widget) role set from experiment.yaml."""
    cfg = yaml.safe_load((REPO / "configs" / "experiment.yaml").read_text(encoding="utf-8"))
    return set(cfg["inclusion"]["interactive_widget_roles"])

# ---------------------------------------------------------------------
# XPath Normalization & Matching Helpers
# ---------------------------------------------------------------------

def normalize_xpath(xpath: str) -> str:
    """Normalize XPath for consistent comparison."""
    if not xpath:
        return ""
    return xpath.strip().replace("//", "/").replace("HTML", "html").replace("BODY", "body")


def nearest_graph_node(xpath: str, graph_xpaths: dict, node_roles: dict = None, widget_roles=None):
    """
    Climb up the XPath until a matching ancestor appears in the graph.
    Returns (closest_xpath, node_id) or (None, None).

    When ``node_roles`` (id -> role) and ``widget_roles`` are given and the nearest match is a
    non-semantic wrapper (generic/none/presentation), prefer the nearest enclosing interactive-
    widget ancestor instead — fixes the icon-link off-by-one where a click on ``a/div/svg/image``
    resolves to the link's inner wrapper ``div`` rather than the ``<a>`` itself.
    """
    xpath = normalize_xpath(xpath)
    matches = []  # (xpath, node_id), nearest first
    if xpath in graph_xpaths:
        matches.append((xpath, graph_xpaths[xpath]))
    parts = xpath.strip("/").split("/")
    while parts:
        parts.pop()
        if not parts:
            break
        test_xpath = "/" + "/".join(parts)
        if test_xpath in graph_xpaths:
            matches.append((test_xpath, graph_xpaths[test_xpath]))
    if not matches:
        return None, None

    if node_roles and widget_roles:
        first_role = node_roles.get(matches[0][1], "")
        if first_role not in widget_roles and first_role in _WRAPPER_ROLES:
            for xp, nid in matches:  # nearest enclosing widget, if any
                if node_roles.get(nid, "") in widget_roles:
                    return xp, nid
    return matches[0]


# ---------------------------------------------------------------------
# Manual Annotation Logic
# ---------------------------------------------------------------------

def run_annotation(snapshot_html: Path, annotations_out: Path):
    """
    Opens a static HTML snapshot and lets the user click element pairs to create labeled relationships.
    Returns the list of collected annotations.
    """
    if not snapshot_html.exists():
        raise FileNotFoundError(
            f"❌ Snapshot not found: {snapshot_html}\n"
            f"Run ax_tree_fetcher.py first to generate it."
        )

    html_content = snapshot_html.read_text(encoding="utf-8")
    annotations = []

    from playwright.sync_api import sync_playwright  # lazy import (only the live annotator needs it)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=False)
        context = browser.new_context()
        page = context.new_page()

        # 🕒 Disable all Playwright timeouts (set to 0 = infinite)
        page.set_default_timeout(0)
        page.set_default_navigation_timeout(0)

        # Load saved snapshot instead of live URL
        page.set_content(html_content)
        print(f"✅ Loaded static snapshot: {snapshot_html}")

        # Expose Python callback to store annotations from JS
        def store_pair(src, tgt, *_text):
            annotations.append({"source": src, "target": tgt})
            return {"success": True}
        page.expose_function("storeAnnotation", store_pair)

        def delete_pair(src, tgt):
            annotations.append({"_delete": True, "source": src, "target": tgt})
            return {"success": True}
        page.expose_function("deleteAnnotation", delete_pair)
        # 🟢 Expose existing annotations
        if annotations_out.exists():
            existing = json.loads(annotations_out.read_text(encoding="utf-8"))
            print(f"🟢 Loaded {len(existing)} existing annotations — will overlay them.")
        else:
            existing = []
        page.expose_function("getExistingAnnotations", lambda: existing)

        # Inject JavaScript annotation logic
        page.add_script_tag(path="app/annotator.js")
        page.evaluate("window.startSnapshotAnnotator(window)")

        print("✅ Ready to annotate. Click elements as instructed in annotator.js.")
        print("🔴 Close the browser window when finished.")

        # 🕓 This will now wait indefinitely for you to close the window
        page.wait_for_event("close")

        browser.close()

    # Save raw annotations
    annotations_out.parent.mkdir(parents=True, exist_ok=True)

    # 🧩 Merge with old ones if any
    if annotations_out.exists():
        old = json.loads(annotations_out.read_text(encoding="utf-8"))
    else:
        old = []

    # 🪄 Apply deletions first
    for ann in annotations:
        if ann.get("_delete"):
            src = ann.get("source", "")
            tgt = ann.get("target", "")
            if not src or not tgt:
                continue
            old = [o for o in old if not (o.get("source") == src and o.get("target") == tgt)]

    # Then add new (non-delete) annotations
    new_anns = [{"source": a["source"], "target": a["target"]} for a in annotations if not a.get("_delete")]
    merged = old + new_anns

    annotations_out.write_text(json.dumps(merged, indent=2), encoding="utf-8")
    print(f"✅ Saved {len(new_anns)} new annotations (total {len(merged)}) to {annotations_out}")



    return annotations



# ---------------------------------------------------------------------
# Graph Alignment Logic
# ---------------------------------------------------------------------

def filter_annotations_to_graph(annotations_path: Path, graph_path: Path):
    """
    Aligns annotations to graph nodes by adding/updating graph_mapping.
    Keeps ALL annotations but only populates graph_mapping for those
    whose XPaths can be resolved in the graph.
    """
    if not graph_path.exists():
        print(f"⚠️ No graph file found at {graph_path}, skipping graph alignment.")
        return

    annotations = json.loads(annotations_path.read_text(encoding="utf-8"))
    graph = json.loads(graph_path.read_text(encoding="utf-8"))

    # Build lookup of normalized XPaths → node IDs
    graph_xpaths = {
        normalize_xpath(n.get("xpath", "")): n["id"]
        for n in graph.get("nodes", [])
        if n.get("xpath")
    }
    inv_role = {v: k for k, v in graph.get("vocabs", {}).get("role", {}).items()}
    node_roles = {n["id"]: inv_role.get(n.get("role_id"), "") for n in graph.get("nodes", [])}
    wr = interactive_widget_roles()

    mapped_count = 0
    missing = 0

    for ann in annotations:
        src_xp = ann.get("source", "")
        tgt_xp = ann.get("target", "")

        if not src_xp or not tgt_xp:
            missing += 1
            print(f"⚠️ Missing paths in annotation: {ann}")
            continue

        src_match = nearest_graph_node(src_xp, graph_xpaths, node_roles, wr)
        tgt_match = nearest_graph_node(tgt_xp, graph_xpaths, node_roles, wr)

        if src_match[1] and tgt_match[1]:
            ann["graph_mapping"] = {
                "source_xpath": src_match[0],
                "target_xpath": tgt_match[0],
                "source_id": src_match[1],
                "target_id": tgt_match[1],
            }
            mapped_count += 1
        else:
            ann.pop("graph_mapping", None)
            missing += 1
            print(f"⚠️ Unmapped pair: {src_xp} → {tgt_xp}")

    # Write back
    annotations_path.write_text(json.dumps(annotations, indent=2), encoding="utf-8")

    print(f"✅ Updated {annotations_path}: {mapped_count} mapped, {missing} unmapped out of {len(annotations)}.")



# ---------------------------------------------------------------------
# Entrypoint (Manifest-aware)
# ---------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Manual XPath annotation + graph alignment tool.")
    parser.add_argument("--manifest", help="Path to manifest.json (recommended).")
    parser.add_argument("--snapshot", help="Path to snapshot.html (fallback).")
    parser.add_argument("--output", help="Output path for annotations.json (fallback).")
    parser.add_argument("--graph", help="Optional: path to graph.json (fallback).")
    args = parser.parse_args()

    if args.manifest:
        manifest_path = Path(args.manifest)
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

        snapshot_html = Path(manifest["snapshot_html"])
        annotations_out = snapshot_html.with_name("annotations.json")
        graph_path = Path(manifest.get("graph", snapshot_html.with_name("page.graph.json")))

        # Run manual annotation
        run_annotation(snapshot_html, annotations_out)

        # Align with graph
        filter_annotations_to_graph(annotations_out, graph_path)

        # Update manifest
        manifest["annotations"] = str(annotations_out)
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        print(f"📘 Manifest updated: {manifest_path}")

    else:
        if not args.snapshot or not args.output:
            parser.error("--snapshot and --output required if --manifest not given.")
        run_annotation(Path(args.snapshot), Path(args.output))
        if args.graph:
            filter_annotations_to_graph(Path(args.output), Path(args.graph))


if __name__ == "__main__":
    main()
