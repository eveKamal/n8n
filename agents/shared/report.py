"""Shared report utilities — write markdown reports for GitHub Actions artifacts."""
import os
import json
from datetime import datetime, timezone
from pathlib import Path


REPORTS_DIR = Path(os.environ.get("REPORTS_DIR", "reports"))


def ensure_reports_dir():
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)


def write_report(name: str, content: str) -> Path:
    ensure_reports_dir()
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = REPORTS_DIR / f"{name}_{ts}.md"
    path.write_text(content, encoding="utf-8")
    print(f"[report] Written: {path}")
    return path


def write_json(name: str, data: dict) -> Path:
    ensure_reports_dir()
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = REPORTS_DIR / f"{name}_{ts}.json"
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[report] Written: {path}")
    return path


def github_summary(content: str):
    """Append markdown to GitHub Actions step summary."""
    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with open(summary_file, "a", encoding="utf-8") as f:
            f.write(content + "\n")
    else:
        print("[summary]\n" + content)
