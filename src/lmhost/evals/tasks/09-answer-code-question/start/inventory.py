import json


def load_items(text):
    return json.loads(text)


def count_by_kind(items):
    counts = {}
    for item in items:
        counts[item["kind"]] = counts.get(item["kind"], 0) + 1
    return counts


def save_snapshot(items, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(items, f)


def low_stock(items, limit=3):
    return [i["name"] for i in items if i["qty"] < limit]
