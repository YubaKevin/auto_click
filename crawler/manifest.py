"""本次遍历目录下 screen_manifest.json：追加每屏识别/匹配记录。"""
import json
import os
from datetime import datetime, timezone


MANIFEST_FILENAME = "screen_manifest.json"


def append_manifest_entry(shot_dir: str, entry: dict) -> None:
    if not shot_dir or not os.path.isdir(shot_dir):
        return
    path = os.path.join(shot_dir, MANIFEST_FILENAME)
    entry = {**entry, "recorded_at": datetime.now(timezone.utc).isoformat()}
    rows: list = []
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                rows = data
        except (json.JSONDecodeError, OSError):
            rows = []
    rows.append(entry)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)
