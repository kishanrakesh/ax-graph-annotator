"""Saved, blind draws; answers never enter first-pass annotation records.

Aim for 15 other-selected + 15 never-selected directed pairs, filling shortages
from the other pool. Seed includes page and code; saved order is authoritative.
Only current counted annotators supply positives; negatives exclude selections
by ANY current annotator, including the reviewer's own and surplus work.
"""
import hashlib
import json
import random

import click_resolution

RETURN_NOTICE = ("The optional review opens after the page's other annotators finish. "
                 "While the study is open, you can come back with your study code to see whether it is available. "
                 "We will not send a notification.")


def draw(page, code, graph, index, sources, annotations, counted, hashes, widget_roles):
    targets = []
    for node in graph.get('nodes', []):
        num = node.get('num', {})
        if (not node.get('bin', {}).get('is_visible') or num.get('w_norm', 0) <= 0
                or num.get('h_norm', 0) <= 0 or not node.get('xpath')):
            continue
        resolved = click_resolution.resolve(index, node['xpath'], 'target', widget_roles=widget_roles)
        if resolved.get('ok') and resolved['node_id'] == node['id']:
            targets.append(node['id'])
    source_ids = [s['node_id'] for s in sources]
    source_pos = {nid: i for i, nid in enumerate(source_ids)}
    target_pos = {nid: i for i, nid in enumerate(targets)}
    width = len(targets)
    chosen, excluded = set(), set()
    for nid in set(source_ids) & set(targets):
        excluded.add(source_pos[nid] * width + target_pos[nid])
    for record in annotations:
        if not all(record.get(k) == v for k, v in hashes.items()):
            continue
        mapping = record.get('graph_mapping') or {}
        s, t = mapping.get('source_id'), mapping.get('target_id')
        if s not in source_pos or t not in target_pos or s == t:
            continue
        ordinal = source_pos[s] * width + target_pos[t]
        excluded.add(ordinal)
        if record.get('annotator') in counted and record.get('annotator') != code:
            chosen.add(ordinal)
    rng = random.Random(hashlib.sha256(json.dumps([page, code]).encode()).digest())
    positives = sorted(chosen)
    rng.shuffle(positives)
    n_negative = len(source_ids) * width - len(excluded)
    take_positive = min(len(positives), 15)
    take_negative = min(n_negative, 30 - take_positive)
    take_positive = min(len(positives), 30 - take_negative)
    # Sample integer positions, avoiding a potentially huge source x target list.
    candidates = rng.sample(range(len(source_ids) * width), min(
        len(source_ids) * width, take_negative + len(excluded))) if take_negative else []
    negatives = [i for i in candidates if i not in excluded][:take_negative]
    selected = positives[:take_positive] + negatives
    rng.shuffle(selected)
    return [{'source_id': source_ids[i // width], 'target_id': targets[i % width]} for i in selected]


def saved_draw(db, page, code):
    row = db.execute('SELECT record FROM optional_review_draws WHERE snapshot = ? AND code = ?', (page, code)).fetchone()
    return json.loads(row[0]) if row else None


def answered_pairs(db, page, code, hashes):
    saved = saved_draw(db, page, code)
    if not saved or any(saved.get(k) != v for k, v in hashes.items()):
        return []
    answers = dict(db.execute('SELECT pair_index, answer FROM optional_review_answers WHERE snapshot = ? AND code = ?', (page, code)))
    return [{**pair, 'answer': answers[i]} for i, pair in enumerate(saved['pairs']) if i in answers]
