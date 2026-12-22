"""Check publication freshness without depending on a local refresh process."""
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .scheduled_refresh import SITE, TAIPEI, get_json

MAX_AGE = timedelta(hours=24)
LISTINGS = {"data.json": "動畫", "movies-data.json": "電影"}


def published_at(name):
    for attempt in range(2):
        try:
            updated = datetime.fromisoformat(get_json(SITE + name)["updatedAt"])
            if updated.tzinfo is None or updated > datetime.now(timezone.utc):
                raise ValueError("expected a timezone-aware timestamp in the past")
            return updated
        except (OSError, KeyError, TypeError, ValueError) as error:
            if attempt == 1:
                print(f"::warning::Unable to verify {name} after two attempts: {error}")
                return None
            time.sleep(5)


def alert_key(timestamps, now):
    oldest = min(timestamps).astimezone(timezone.utc)
    if now - oldest >= MAX_AGE:
        return f"cinema-stale-v1-{oldest:%Y%m%dT%H%M%S%fZ}"
    return ""


def main():
    timestamps = {name: published_at(name) for name in LISTINGS}
    now = datetime.now(TAIPEI)
    results = []
    for name, label in LISTINGS.items():
        updated = timestamps[name]
        if updated is None:
            results.append(f"- {label}（{name}）無法確認擷取時間")
            continue
        status = "已滿 24 小時" if now - updated >= MAX_AGE else "未滿 24 小時"
        results.append(f"- {label}（{name}）{updated.astimezone(TAIPEI):%Y-%m-%d %H:%M:%S}（{status}）")

    summary = f"台北時間 {now:%Y-%m-%d %H:%M:%S} 核對公開場次資料\n\n" + "\n".join(results) + "\n"
    print(summary)
    if "GITHUB_STEP_SUMMARY" in os.environ:
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as output:
            output.write(summary)

    verified = [updated for updated in timestamps.values() if updated is not None]
    key = alert_key(verified, now) if verified else ""
    if "GITHUB_OUTPUT" in os.environ:
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
            output.write(f"alert_key={key}\n")
    if key and "RUNNER_TEMP" in os.environ:
        (Path(os.environ["RUNNER_TEMP"]) / "cinema-freshness-alert").write_text(summary, encoding="utf-8")


if __name__ == "__main__":
    main()
