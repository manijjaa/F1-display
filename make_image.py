#!/usr/bin/env python3
"""Build the card: fetch data, render, write the files the frame and you look at.

    python make_image.py                          live data -> site/
    python make_image.py --offline                cached data only (no network)
    python make_image.py --now "2027-03-13 19:30" pretend it is this Vilnius time

Output folder
    f1.epdgz          what the frame downloads (exact pixels, no dithering on the device)
    f1.png            the same image as a normal PNG
    f1_preview.png    2x preview with muted "real panel" colours, for checking on a phone
    status.json       what was drawn, whether any data came from the cache, and any error

If the card can't be built, the files from the last good run are left as they are and
status.json gets an "error". The run turns red (GitHub emails you) when it first breaks,
then at most once a day until it recovers.
"""
import argparse
import datetime as dt
import json
import os
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import f1data  # noqa: E402
import render  # noqa: E402
from PIL import Image  # noqa: E402


def write_outputs(img, out):
    out.mkdir(parents=True, exist_ok=True)
    img.save(out / "f1.png", optimize=True)
    (out / "f1.epdgz").write_bytes(render.epdgz_bytes(img))
    prev = img.copy()
    pal = [v for rgb in render.PREVIEW_RGB for v in rgb]
    prev.putpalette(pal + [0] * (768 - len(pal)))
    prev.convert("RGB").resize((render.W * 2, render.H * 2), Image.NEAREST).save(out / "f1_preview.png")


def summary_markdown(info, generated):
    lines = [f"### {info['race']}",
             f"- {info['days_to_race']} days to go (season {info['season']}, round {info['round']})",
             f"- map: `{info['circuit_file']}`, grid: {'yes' if info['grid'] else 'not yet'}, "
             f"weather: {'yes' if info['weather'] else 'not yet'}, standings: {info['standings_season']}",
             f"- generated {generated}"]
    if info["stale"]:
        lines.append(f"- **from cache (API down):** {', '.join(info['stale'])}")
    for note in info["notes"]:
        lines.append(f"- note: {note}")
    return "\n".join(lines) + "\n"


ALERT_EVERY = dt.timedelta(hours=23)     # at most one red run (one GitHub email) a day
STAMP = "%Y-%m-%d %H:%M UTC"


def read_status(out):
    try:
        return json.loads((out / "status.json").read_text())
    except (OSError, ValueError):
        return {}


def report_failure(out, prev, now, err):
    """Keep the last good card up and record the error in status.json.

    Returns the exit code: 1 (red run, so GitHub sends an email) when it first breaks and then
    at most once a day; 0 in between, so a long outage doesn't send an email every 30 minutes.
    """
    stamp = now.astimezone(f1data.UTC).strftime(STAMP)
    failing = bool(prev.get("error"))
    last_alert = prev.get("last_alert") if failing else None
    alert = last_alert is None or now - dt.datetime.strptime(last_alert, STAMP).replace(
        tzinfo=f1data.UTC) >= ALERT_EVERY
    status = dict(prev)                   # still describes the card on the screen
    status.update(error=f"{type(err).__name__}: {err}",
                  error_since=prev.get("error_since", stamp) if failing else stamp,
                  last_alert=stamp if alert else last_alert,
                  generated=stamp)
    out.mkdir(parents=True, exist_ok=True)
    (out / "status.json").write_text(json.dumps(status, indent=2, ensure_ascii=False) + "\n")
    traceback.print_exception(err)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as fh:
            fh.write(f"### Card not updated\n- error: {status['error']}\n"
                     f"- failing since {status['error_since']}; the frame keeps the last good card\n")
    return 1 if alert else 0


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--out", default="site")
    p.add_argument("--cache", default="cache")
    p.add_argument("--offline", action="store_true")
    p.add_argument("--now", help='Vilnius time, "YYYY-MM-DD HH:MM"')
    a = p.parse_args(argv)

    if a.now:
        now = dt.datetime.strptime(a.now, "%Y-%m-%d %H:%M").replace(tzinfo=f1data.TZ)
    else:
        now = dt.datetime.now(f1data.UTC)

    out = Path(a.out)
    prev = read_status(out)
    fetcher = f1data.Fetcher(a.cache, offline=a.offline)
    try:
        card = f1data.build_card(fetcher, now)
        img = render.render(card["race"], card["today"], grid=card["grid"], standings=card["standings"])
    except Exception as e:  # anything at all: keep the old card up and report it
        return report_failure(out, prev, now, e)

    write_outputs(img, out)

    generated = now.astimezone(f1data.UTC).strftime(STAMP)
    status = dict(card["info"], generated=generated)
    (out / "status.json").write_text(json.dumps(status, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(status, ensure_ascii=False))

    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as fh:
            fh.write(summary_markdown(card["info"], generated))
    return 0


if __name__ == "__main__":
    sys.exit(main())
