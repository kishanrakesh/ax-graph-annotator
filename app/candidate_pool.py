#!/usr/bin/env python3
"""
Focused candidate pool for the hybrid annotation mode (advisor directive 2026-07-02).

The UI calls for a "focused set of elements" / "basic set" offered to annotators
alongside free clicking, to cut the variance and overwhelm of fully open-ended
annotation on large pages.

THE CONSTRAINT THAT SHAPES THIS MODULE: the pool must never come from a learned
model. If suggestions were produced by a trained link predictor — or anything
tuned on annotations — then RQ2/RQ3 become circular, because the models would be
scored against labels those models helped create. The pool is therefore a fixed,
deterministic structural rule with no learned parameters, so its bias is
characterizable and reportable at Stage 2.

For a source node s, pool(s) is the first K non-ignored nodes under one of three
ranking strategies:

    "spatial"  — centroid distance from s
    "tree"     — AX-tree hop distance from s (ties broken spatially)
    "mixed"    — half the slots from each of the above

Known and intended bias: every strategy favours structurally near targets, so all of
them under-offer long-range associations. That cost is what
`analysis/pool_miss_rate.py` measures, and it is large. Treat the pool
as an open research question, not a settled design.

Superseded (2026-07-30): the first version of this rule was
`same_landmark ∪ k_nearest`, truncated to K by distance. The landmark half was
INERT under that truncation — a distant same-section node could never survive it —
so the rule silently collapsed to plain nearest-neighbour. `same_section()` is kept
as a separate accessor for anyone who wants to compose with it deliberately.

Usage (library):
    from candidate_pool import PoolBuilder
    pb = PoolBuilder(graph)
    pool = pb.pool_for("840", strategy="tree")   # -> ordered list of node ids
"""

from __future__ import annotations

import math
import os
import sys
from collections import deque
from typing import Dict, List, Optional, Set, Tuple

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ml.graph_data import not_ignored_mask, role_tag_strings  # noqa: E402

# AX roles that delimit a page section. Nodes inside the same one are treated as
# "same section" for pool membership.
LANDMARK_ROLES: Set[str] = {
    "banner", "main", "navigation", "complementary", "contentinfo",
    "region", "form", "search", "article",
}

DEFAULT_K = 25           # pool size cap shown to the annotator
DEFAULT_K_NEAR = 25      # how many nearest neighbours feed component (b)


class PoolBuilder:
    """Precomputes per-graph structure once, then answers pool_for(source) cheaply."""

    def __init__(self, graph: dict, k: int = DEFAULT_K, k_near: int = DEFAULT_K_NEAR):
        self.k = k
        self.k_near = k_near
        self.nodes: List[dict] = graph["nodes"]
        self.ids: List[str] = [str(n["id"]) for n in self.nodes]
        self.index: Dict[str, int] = {nid: i for i, nid in enumerate(self.ids)}

        roles, _ = role_tag_strings(graph)
        self.roles: List[str] = list(roles)
        self.not_ignored = not_ignored_mask(graph)

        self.parent_of: Dict[str, str] = {
            str(e["dst"]): str(e["src"])
            for e in graph.get("edges", []) if e.get("type") == "parent_child"
        }
        self.centroid: List[Tuple[float, float]] = [self._centroid(n) for n in self.nodes]
        self._landmark_cache: Dict[str, Optional[str]] = {}
        self._hop_cache: Dict[str, Dict[str, int]] = {}
        self._adj: Optional[Dict[str, Set[str]]] = None

        # Every node that may be OFFERED as a target: the protocol's candidate pool
        # is "all other non-ignored AX nodes" (main.tex Evaluation Setup).
        self.offerable: List[str] = [
            nid for i, nid in enumerate(self.ids) if self.not_ignored[i]
        ]

    # -- structure ---------------------------------------------------------

    @staticmethod
    def _centroid(node: dict) -> Tuple[float, float]:
        num = node.get("num", {}) or {}
        x = float(num.get("x_norm", 0.0)); y = float(num.get("y_norm", 0.0))
        w = float(num.get("w_norm", 0.0)); h = float(num.get("h_norm", 0.0))
        return (x + w / 2.0, y + h / 2.0)

    def landmark_of(self, node_id: str) -> Optional[str]:
        """Nearest enclosing landmark ancestor id (None if the node sits under none).

        The node itself counts if it IS a landmark, so a whole <nav> groups with its
        own contents.
        """
        if node_id in self._landmark_cache:
            return self._landmark_cache[node_id]
        chain: List[str] = []
        cur: Optional[str] = node_id
        seen: Set[str] = set()
        found: Optional[str] = None
        while cur is not None and cur not in seen:
            seen.add(cur)
            chain.append(cur)
            i = self.index.get(cur)
            if i is not None and self.roles[i] in LANDMARK_ROLES:
                found = cur
                break
            cur = self.parent_of.get(cur)
        for c in chain:
            self._landmark_cache[c] = found
        return found

    def distance(self, a: str, b: str) -> float:
        ia, ib = self.index.get(a), self.index.get(b)
        if ia is None or ib is None:
            return math.inf
        (ax, ay), (bx, by) = self.centroid[ia], self.centroid[ib]
        return math.hypot(ax - bx, ay - by)

    # -- the rule ----------------------------------------------------------

    def tree_hops(self, source_id: str) -> Dict[str, int]:
        """AX-tree hop distance from `source_id` (BFS over parent_child, undirected)."""
        source_id = str(source_id)
        if source_id in self._hop_cache:
            return self._hop_cache[source_id]
        if self._adj is None:
            adj: Dict[str, Set[str]] = {}
            for child, parent in self.parent_of.items():
                adj.setdefault(child, set()).add(parent)
                adj.setdefault(parent, set()).add(child)
            self._adj = adj
        dist = {source_id: 0}
        queue = deque([source_id])
        while queue:
            u = queue.popleft()
            for v in self._adj.get(u, ()):
                if v not in dist:
                    dist[v] = dist[u] + 1
                    queue.append(v)
        self._hop_cache[source_id] = dist
        return dist

    def pool_for(self, source_id: str, k: Optional[int] = None,
                 strategy: str = "spatial") -> List[str]:
        """Ordered focused candidate set for `source_id`.

        strategy:
          "spatial"  — nearest by centroid distance (the original reading).
          "tree"     — nearest by AX-tree hops, ties broken spatially.
          "mixed"    — half the slots by spatial rank, half by tree rank. This is the
                       reading of the advisor's "50-50" as a property of the POOL's
                       composition rather than of the annotator's channel split.

        NOTE (2026-07-30): an earlier version took `same_landmark ∪ k_nearest` and then
        truncated the union by distance. That made the landmark component INERT — a
        distant same-section node could never survive distance truncation, so the rule
        collapsed to plain nearest-neighbour. Composition is now explicit so the pilot
        can compare strategies instead of silently testing one.
        """
        source_id = str(source_id)
        k = self.k if k is None else k
        if source_id not in self.index or k <= 0:
            return []
        others = [nid for nid in self.offerable if nid != source_id]
        if not others:
            return []

        by_distance = sorted(others, key=lambda nid: self.distance(source_id, nid))
        if strategy == "spatial":
            return by_distance[:k]

        hops = self.tree_hops(source_id)
        by_tree = sorted((n for n in others if n in hops),
                         key=lambda n: (hops[n], self.distance(source_id, n)))
        if strategy == "tree":
            return by_tree[:k]
        if strategy == "mixed":
            half = k // 2
            out: List[str] = list(by_distance[:half])
            seen = set(out)
            for nid in by_tree:
                if len(out) >= k:
                    break
                if nid not in seen:
                    out.append(nid); seen.add(nid)
            return out[:k]
        raise ValueError(f"unknown strategy {strategy!r}")

    def same_section(self, source_id: str) -> Set[str]:
        """Non-ignored nodes sharing the source's nearest enclosing landmark."""
        source_id = str(source_id)
        lm = self.landmark_of(source_id)
        if lm is None:
            return set()
        return {n for n in self.offerable if n != source_id and self.landmark_of(n) == lm}

