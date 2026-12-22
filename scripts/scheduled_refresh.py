"""Check the current Taipei refresh slot or dispatch a missed refresh from Windows."""
import argparse
import json
import logging
import os
import ssl
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen

if os.name == 'nt':
    from certifi import where

    TLS = ssl.create_default_context(cafile=where())
else:
    TLS = ssl.create_default_context()

TAIPEI = timezone(timedelta(hours=8))
REPOSITORY = "Tachibakakeru/Animovieinfo-site"
WORKFLOW = f"https://api.github.com/repos/{REPOSITORY}/actions/workflows/pages.yml"
SITE = "https://tachibakakeru.github.io/Animovieinfo-site/"


def slot(now):
    # Taipei starts a new slot at 02:07, 05:07, ..., 23:07.
    offset = timedelta(hours=2, minutes=7)
    shifted = now.astimezone(TAIPEI) - offset
    return shifted.replace(hour=shifted.hour // 3 * 3, minute=0, second=0, microsecond=0) + offset


def get_json(url, token=None):
    separator = "&" if "?" in url else "?"
    headers = {"User-Agent": "Animovieinfo-schedule"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with urlopen(Request(f"{url}{separator}_={time.time_ns()}", headers=headers), timeout=15, context=TLS) as response:
        return json.load(response)


def fresh(start):
    return all(
        datetime.fromisoformat(get_json(SITE + name)["updatedAt"]) >= start
        for name in ("data.json", "movies-data.json")
    )


def local_shin_kong_snapshot():
    try:
        if __package__:
            from . import update_data
        else:
            import update_data

        checked_at = datetime.now(TAIPEI).isoformat(timespec="seconds")
        cinema_names = {name: name for name in update_data.SHIN_KONG_BRANCHES}
        branches = {}
        for title, name, day, clock, label, _ in update_data.shin_kong_sessions(cinema_names, set()):
            branches.setdefault(name, []).append([title, day, clock, label])
    except (ImportError, OSError, KeyError, ValueError, AttributeError) as error:
        logging.warning("Local Shin Kong schedules unavailable: %s", error)
        return ""
    if not branches:
        return ""
    snapshot = json.dumps({"checkedAt": checked_at, "branches": branches}, ensure_ascii=False, separators=(",", ":"))
    if len(json.dumps(snapshot, ensure_ascii=False).encode("utf-8")) > 60_000:
        logging.warning("Local Shin Kong schedules exceeded the dispatch input size")
        return ""
    return snapshot


def backup(start, dry_run):
    if fresh(start):
        return "Current slot already published"
    if datetime.now(TAIPEI) < start + timedelta(minutes=15):
        return "Main schedule is within its 15-minute window"
    helper = subprocess.run(
        ["git", "credential", "fill"], input="protocol=https\nhost=github.com\n\n",
        cwd=Path(__file__).resolve().parents[1], text=True, capture_output=True, check=True, timeout=15,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "Never"},
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    token = dict(line.split("=", 1) for line in helper.stdout.splitlines() if "=" in line)["password"]
    runs = get_json(WORKFLOW + "/runs?per_page=15", token)["workflow_runs"]
    active = [run["id"] for run in runs if run["status"] != "completed"]
    if active or fresh(start):
        return f"Refresh already active or published. Active run IDs: {active}"
    dispatched = sum(
        run["event"] == "workflow_dispatch"
        and datetime.fromisoformat(run["created_at"].replace("Z", "+00:00")) >= start
        for run in runs
    )
    if dispatched >= 2:
        return "Two dispatch attempts already recorded for this slot"
    if dry_run:
        return "Would dispatch missing slot"
    inputs = {"refresh": True, "catchup": True}
    shin_kong = local_shin_kong_snapshot()
    if shin_kong:
        inputs["shin_kong_snapshot"] = shin_kong
    request = Request(
        WORKFLOW + "/dispatches",
        data=json.dumps({"ref": "main", "inputs": inputs}, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                 "User-Agent": "Animovieinfo-schedule"},
        method="POST",
    )
    with urlopen(request, timeout=20, context=TLS) as response:
        return f"Dispatched missing slot (HTTP {response.status})"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    start = slot(datetime.now(TAIPEI))
    if args.check:
        try:
            required = not fresh(start)
        except (OSError, KeyError, ValueError):
            required = True
        print(f"refresh={'true' if required else 'false'}")
        return
    directory = Path(os.environ["LOCALAPPDATA"]) / "Animovieinfo"
    directory.mkdir(exist_ok=True)
    logging.basicConfig(filename=directory / "refresh.log", encoding="utf-8", level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    try:
        result = backup(start, args.dry_run)
    except (OSError, KeyError, ValueError, subprocess.SubprocessError) as error:
        logging.error("Slot %s failed: %s", start.isoformat(), error)
        raise SystemExit(1)
    logging.info("Slot %s: %s", start.isoformat(), result)
    print(result)


if __name__ == "__main__":
    main()
