"""Print the feedback / problem reports sent from the settings panel (read-only), newest first.

    .venv/bin/python scripts/list_reports.py [--user NAME] [--since YYYY-MM-DD] [--json]

Reports live in <data_dir>/reports/*.json, data_dir = $VV_DATA_DIR, else the users file's directory
($VV_USERS_FILE or data/users.json). Nothing is changed or deleted.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from vv.account import data_dir_for  # noqa: E402
from vv.config import CONFIG  # noqa: E402


def load_reports(reports_dir: Path) -> list[dict]:
    out = []
    for p in sorted(reports_dir.glob("*.json")):
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            print(f"warning: cannot read {p.name}", file=sys.stderr)
            continue
        if isinstance(rec, dict):
            out.append(rec)
    out.sort(key=lambda r: (str(r.get("created_utc", "")), str(r.get("id", ""))), reverse=True)
    return out


def parse_since(s: str) -> str:
    """YYYY-MM-DD or YYYY-MM-DDTHH:MM -> comparable created_utc prefix string."""
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            pass
    raise argparse.ArgumentTypeError("use YYYY-MM-DD or YYYY-MM-DDTHH:MM (UTC)")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="List stored reports, newest first (read-only).")
    ap.add_argument("--user", help="only this user's reports")
    ap.add_argument("--since", type=parse_since, help="only reports created at/after this UTC date/time")
    ap.add_argument("--json", action="store_true", help="print the records as a JSON list")
    args = ap.parse_args(argv)

    users_file = Path(os.environ.get("VV_USERS_FILE", str(CONFIG.users_file)))
    reports_dir = data_dir_for(users_file) / "reports"
    recs = load_reports(reports_dir) if reports_dir.is_dir() else []
    if args.user:
        recs = [r for r in recs if r.get("user") == args.user]
    if args.since:
        recs = [r for r in recs if str(r.get("created_utc", "")) >= args.since]
    if args.json:
        print(json.dumps(recs, ensure_ascii=False, indent=2))
        return 0
    if not recs:
        print(f"no reports in {reports_dir}")
        return 0
    for r in recs:
        print(f"=== {r.get('created_utc', '?')}  {r.get('kind', '?')}  user={r.get('user', '?')}  id={r.get('id', '?')}")
        meta = [f"lang={r['page_lang']}" if r.get("page_lang") else "", f"ua={r['user_agent']}" if r.get("user_agent") else ""]
        if any(meta):
            print("    " + "  ".join(m for m in meta if m))
        for line in str(r.get("text", "")).splitlines() or [""]:
            print(f"    {line}")
        for t in r.get("turns") or []:
            if isinstance(t, dict):
                print(f"    [{t.get('role', '?')}] {t.get('text', '')}")
        print()
    print(f"{len(recs)} report(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
