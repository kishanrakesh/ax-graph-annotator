"""
Resolve an annotator's click to exactly one page-graph node (Stage 2 tool repair, 2026-10-20).

Why: the annotator used to send the XPath of the clicked *element* and the server climbed to the nearest
graph node. Text is its own node in the graph (``.../#text[n]``), but a click can never land on a text node
as an element, so a click on a label inside a list item or table cell resolved to the unnamed container
(the "row-for-label" problem). The client now sends the text node under the pointer, and this module
decides what that click means.

Rules:
- TARGET, click on text: resolves to that text node. If the text node was collapsed into its parent during
  graph construction (identical visible text), the parent counts, but only when it carries the same text.
- TARGET, click elsewhere (icon, image, input): the nearest graph node at or above the clicked element,
  preferring an enclosing interactive widget over a bare wrapper (the icon-in-a-link case).
- A TARGET must have a computed accessible name (the graph's ``text`` field is Chrome's computed name).
  An unnamed target gives a screen-reader user nothing, so it is refused.
- SOURCE: the nearest enclosing interactive widget (the frozen source-candidate role set). Unnamed sources
  are allowed; they are the main case the study is about.
- A pair whose source and target are the same node is refused (``check_pair``).
"""

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from xpath_annotator import normalize_xpath

_WS = re.compile(r"\s+")
_WRAPPER_ROLES = {"generic", "none", "presentation", ""}

REFUSE_NO_GRAPH_MATCH = "This spot can't be saved. Try clicking directly on the part you mean."
REFUSE_UNNAMED = "This part can't be saved as a target."
REFUSE_IGNORED = "This part can't be saved as a target."
REFUSE_NOT_WIDGET = "Sources must be links, buttons or form controls. This isn't one."
REFUSE_TEXT_NOT_IN_GRAPH = "This text can't be saved on its own."
REFUSE_SELF_PAIR = "The source and the target are the same element."
REFUSE_SNAPSHOT_MISMATCH = "The saved page and its graph disagree here. Please report this page."


def norm_text(s) -> str:
    return _WS.sub(" ", s or "").strip()


def same_text(a, b) -> bool:
    """Equal after whitespace normalization, ignoring case: CSS text-transform makes the AX name differ
    in case from the DOM text (Google node 3612: DOM "Video", AX name "VIDEO"; Codex review 20 Oct)."""
    return norm_text(a).casefold() == norm_text(b).casefold()


@dataclass
class GraphIndex:
    by_xpath: dict   # unique normalized xpath -> node id
    nodes: dict      # node id -> {"role", "name", "xpath", "ignored"}
    sha256: str      # fingerprint of the graph file the ids come from
    shared_xpaths: set = field(default_factory=set)

    @property
    def shared_address_count(self) -> int:
        return len(self.shared_xpaths)


def load_graph_index(graph_path: Path):
    """Index unique addresses and count shared ones, or None if no graph exists."""
    graph_path = Path(graph_path)
    if not graph_path.exists():
        return None
    raw = graph_path.read_bytes()
    graph = json.loads(raw)
    inv_role = {v: k for k, v in graph.get("vocabs", {}).get("role", {}).items()}
    nodes, by_xpath, shared_xpaths = {}, {}, set()
    for n in graph.get("nodes", []):
        nodes[n["id"]] = {
            "role": inv_role.get(n.get("role_id"), ""),
            "name": n.get("text", "") or "",
            "xpath": n.get("xpath", "") or "",
            "ignored": bool(n.get("ignored", False)),
        }
        if n.get("xpath"):
            xp = normalize_xpath(n["xpath"])
            if xp in by_xpath or xp in shared_xpaths:
                shared_xpaths.add(xp)
                by_xpath.pop(xp, None)
            else:
                by_xpath[xp] = n["id"]
    return GraphIndex(by_xpath=by_xpath, nodes=nodes, sha256=hashlib.sha256(raw).hexdigest(),
                      shared_xpaths=shared_xpaths)


def _self_and_ancestors(xpath: str):
    parts = xpath.strip("/").split("/")
    while parts:
        yield "/" + "/".join(parts)
        parts.pop()


def _ok(index: GraphIndex, node_id) -> dict:
    n = index.nodes[node_id]
    return {"ok": True, "node_id": node_id, "xpath": n["xpath"], "role": n["role"], "name": n["name"]}


def _refuse(reason: str) -> dict:
    return {"ok": False, "reason": reason}


def resolve(index: GraphIndex, raw_xpath: str, kind: str, clicked_text: str = None,
            widget_roles=frozenset()) -> dict:
    """Resolve one click. ``kind`` is "source" or "target"; ``clicked_text`` is the text node's own text."""
    xp = normalize_xpath(raw_xpath)
    if not xp:
        return _refuse(REFUSE_NO_GRAPH_MATCH)
    # Never climb past an ambiguous address to save a different node.
    if any(p in index.shared_xpaths for p in _self_and_ancestors(xp)):
        return _refuse(REFUSE_NO_GRAPH_MATCH)
    chain = [(p, index.by_xpath[p]) for p in _self_and_ancestors(xp) if p in index.by_xpath]

    if kind == "source":
        for _, nid in chain:
            if index.nodes[nid]["role"] in widget_roles:
                return _ok(index, nid)
        return _refuse(REFUSE_NOT_WIDGET)

    if not chain:
        return _refuse(REFUSE_NO_GRAPH_MATCH)

    if xp.rsplit("/", 1)[-1].startswith("#text"):
        want = norm_text(clicked_text)
        path, nid = chain[0]
        if index.nodes[nid].get("ignored", False):
            return _refuse(REFUSE_IGNORED)
        name = norm_text(index.nodes[nid]["name"])
        if path != xp and (not want or not same_text(name, want)):
            # The text node itself is not in the graph and its nearest graph ancestor says something else:
            # taking the ancestor is exactly the old row-for-label bug.
            return _refuse(REFUSE_TEXT_NOT_IN_GRAPH)
        if not name:
            return _refuse(REFUSE_UNNAMED)
        if want and not same_text(name, want):
            # Same address, different words: the snapshot and the graph no longer describe the same page.
            return _refuse(REFUSE_SNAPSHOT_MISMATCH)
        return _ok(index, nid)

    nid = chain[0][1]
    if index.nodes[nid]["role"] in _WRAPPER_ROLES:
        for _, anc in chain:
            if index.nodes[anc]["role"] in widget_roles:
                nid = anc
                break
    if index.nodes[nid].get("ignored", False):
        return _refuse(REFUSE_IGNORED)
    if not norm_text(index.nodes[nid]["name"]):
        return _refuse(REFUSE_UNNAMED)
    return _ok(index, nid)


def check_pair(source: dict, target: dict):
    """None if the resolved pair may be saved, else the reason it may not."""
    for r in (source, target):
        if not r.get("ok"):
            return r.get("reason") or REFUSE_NO_GRAPH_MATCH
    if source["node_id"] == target["node_id"]:
        return REFUSE_SELF_PAIR
    return None
