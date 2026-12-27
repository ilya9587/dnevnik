import argparse
import hashlib
import json
import sys
import time
from pathlib import Path


def make_entry_key(trimester: str, subject: str, item: dict) -> str:
    """Stable key for matching grades across syncs (handles edits & deletions)."""
    if item.get("id"):
        return f"{trimester}|{subject}|id:{item['id']}"
    raw = "|".join([
        str(trimester),
        str(subject).strip(),
        str(item.get("date", "")).strip(),
        str(item.get("type", "")).strip(),
        str(item.get("lesson_num", "")).strip(),
    ])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def normalize_grade_item(trimester: str, subject: str, item: dict) -> dict:
    entry = {
        "value": item["value"],
        "date": str(item.get("date", "")).strip(),
        "type": str(item.get("type", "Оценка")).strip() or "Оценка",
    }
    if item.get("id"):
        entry["id"] = str(item["id"])
    if item.get("lesson_num") is not None:
        entry["lesson_num"] = item["lesson_num"]
    entry["_key"] = make_entry_key(trimester, subject, entry)
    return entry


def load_json(path: Path, default: dict) -> dict:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def merge_cache(existing: dict, incoming: dict, now_ts: int) -> tuple[dict, dict]:
    stats = {"added": 0, "updated": 0, "deleted": 0, "unchanged": 0}

    existing_trim = existing.get("grades_by_trimester") or {}
    incoming_trim = incoming.get("grades_by_trimester") or {}

    all_trimesters = sorted(set(["1", "2", "3"]) | set(existing_trim.keys()) | set(incoming_trim.keys()))
    merged_trim = {}

    for t in all_trimesters:
        old_subjects = existing_trim.get(t) or {}
        new_subjects = incoming_trim.get(t) or {}
        all_subjects = sorted(set(old_subjects.keys()) | set(new_subjects.keys()))
        merged_trim[t] = {}

        for subj in all_subjects:
            old_list = old_subjects.get(subj) or []
            new_list = new_subjects.get(subj) or []

            old_map = {}
            for item in old_list:
                k = item.get("_key") or make_entry_key(t, subj, item)
                old_map[k] = item

            new_map = {}
            merged_list = []
            for raw_item in new_list:
                norm = normalize_grade_item(t, subj, raw_item)
                k = norm["_key"]
                new_map[k] = norm
                merged_list.append(norm)

                if k not in old_map:
                    stats["added"] += 1
                else:
                    old_item = old_map[k]
                    if (
                        old_item.get("value") != norm.get("value")
                        or old_item.get("date") != norm.get("date")
                        or old_item.get("type") != norm.get("type")
                    ):
                        stats["updated"] += 1
                    else:
                        stats["unchanged"] += 1

            for k in old_map:
                if k not in new_map:
                    stats["deleted"] += 1

            if merged_list:
                merged_trim[t][subj] = merged_list

    # Homework: replace with incoming map if provided, otherwise keep existing
    if "homework_by_subject" in incoming and isinstance(incoming["homework_by_subject"], dict):
        merged_hw = incoming["homework_by_subject"]
    else:
        merged_hw = existing.get("homework_by_subject") or {}

    result = {
        "source": incoming.get("source", "netschool_sync"),
        "updated_at": int(incoming.get("updated_at") or now_ts),
        "stale": False,
        "grades_by_trimester": merged_trim,
        "homework_by_subject": merged_hw,
        "sync_stats": stats,
    }
    return result, stats


def main() -> int:
    parser = argparse.ArgumentParser(description="Merge incoming NetSchool grades into netschool_cache.json")
    parser.add_argument("--cache", default="netschool_cache.json", help="Path to existing cache JSON")
    parser.add_argument("--incoming", required=True, help="Path to incoming NetSchool snapshot JSON")
    parser.add_argument("--out", default=None, help="Output path (defaults to --cache)")
    args = parser.parse_args()

    cache_path = Path(args.cache)
    incoming_path = Path(args.incoming)
    out_path = Path(args.out) if args.out else cache_path

    default_cache = {
        "source": "init",
        "updated_at": 0,
        "stale": True,
        "grades_by_trimester": {"1": {}, "2": {}, "3": {}},
        "homework_by_subject": {},
    }

    existing = load_json(cache_path, default_cache)
    incoming = load_json(incoming_path, {})

    if not incoming:
        print("Incoming snapshot is empty; keeping existing cache.", file=sys.stderr)
        return 1

    merged, stats = merge_cache(existing, incoming, int(time.time()))
    out_path.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Merged -> added={stats['added']} updated={stats['updated']} deleted={stats['deleted']} unchanged={stats['unchanged']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
