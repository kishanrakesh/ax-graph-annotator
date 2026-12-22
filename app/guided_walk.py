"""The guided walk visits a page's visible graph widgets, including unnamed ones: all of them, or,
on a page with more than the walk cap, a fixed random sample (Kishan, 17 Dec 2026; docs/DEVIATIONS.md)."""
import random
from pathlib import Path

import yaml

CONFIG = Path(__file__).resolve().parents[1] / "configs" / "experiment.yaml"
DEFAULT_WALK_CAP = 50


def walk_settings(config=CONFIG):
    """(cap, seed) from the frozen study config: annotation.walk_cap (default 50) and the study seed."""
    cfg = yaml.safe_load(Path(config).read_text(encoding="utf-8"))
    cap = int((cfg.get("annotation") or {}).get("walk_cap", DEFAULT_WALK_CAP))
    if cap < 1:
        raise ValueError("annotation.walk_cap must be at least 1.")
    return cap, int(cfg["seed"])


WALK_CAP, STUDY_SEED = walk_settings()


def sources(graph, widget_roles):
    """Every walk-eligible widget. Page order = captured top to bottom, then left to right; no score."""
    roles = {v: k for k, v in graph.get("vocabs", {}).get("role", {}).items()}
    result = []
    for node in graph.get("nodes", []):
        role = roles.get(node.get("role_id"), "")
        num = node.get("num", {})
        if (role not in widget_roles or not node.get("xpath")
                or not node.get("bin", {}).get("is_visible")
                or num.get("w_norm", 0) <= 0 or num.get("h_norm", 0) <= 0):
            continue
        result.append({"node_id": node["id"], "xpath": node["xpath"],
                       "role": role, "name": node.get("text", "") or "",
                       "x": num.get("x_norm", 0), "y": num.get("y_norm", 0)})
    return sorted(result, key=lambda n: (n["y"], n["x"], n["xpath"]))


def capped(sources, page_id, cap=None, seed=None):
    """The walk: every source on a page with at most `cap`; otherwise a uniformly random `cap`
    of them, kept in page order. The draw depends only on the study seed and the page id, never
    on the volunteer, the session or the time, so every process (Heroku included) shows the same."""
    cap = WALK_CAP if cap is None else cap
    seed = STUDY_SEED if seed is None else seed
    if len(sources) <= cap:
        return list(sources)
    # A str seed is hashed with SHA-512, not hash(), so PYTHONHASHSEED cannot change it.
    rng = random.Random(f"{seed}:walk-cap:{page_id}")
    # Python promises only random()'s sequence for a given seed across versions (sample() and
    # shuffle() may change), so give every source one random key and keep the `cap` smallest.
    keys = [rng.random() for _ in sources]
    keep = sorted(sorted(range(len(sources)), key=lambda i: (keys[i], i))[:cap])
    return [sources[i] for i in keep]


def walk(graph, widget_roles, page_id):
    """The page's walk as the tool, its exports and the selection record all see it."""
    return capped(sources(graph, widget_roles), page_id)


def is_reviewed(sources, states, counts):
    """None/unsure have no pairs; reviewed targets have at least one pair."""
    if not sources:
        return False
    for source in sources:
        state = states.get(str(source["node_id"]), "unfinished")
        if state not in {"targets", "none", "unsure"}:
            return False
        if (state == "targets") != bool(counts.get(source["node_id"], 0)):
            return False
    return True
