"""canon-tuner: pull the latest photo + settings from the camera, ask an AI model, apply changes.

Examples
    python -m canon_tuner 192.168.1.50 --dry-run          # look but don't touch the camera
    python -m canon_tuner 192.168.1.50                    # asks before applying
    python -m canon_tuner 192.168.1.50 --yes --goal "freeze my dog running"
    python -m canon_tuner 192.168.1.50 --watch            # repeat each time you take a new photo
    python -m canon_tuner 127.0.0.1 --port 8090 --fake-ai # against tests/mock_camera.py, no API key
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

from . import advisor, config
from .ccapi import Camera, CameraError, allowed_values


def show_settings(settings: dict) -> None:
    print("\nCamera settings")
    print("-" * 64)
    for key in config.CONTEXT_SETTINGS[:1] + config.TUNABLE_SETTINGS:
        if key not in settings:
            continue
        entry = settings[key] or {}
        vals = allowed_values(entry)
        if vals is None:
            accepts = "read-only now"
        elif len(vals) <= 6:
            accepts = "accepts " + ", ".join(map(str, vals))
        else:
            accepts = f"{len(vals)} values ({vals[0]} .. {vals[-1]})"
        print(f"  {config.LABELS.get(key, key):<16} {str(entry.get('value')):<12} {accepts}")


def show_advice(adv: advisor.Advice) -> None:
    print(f"\nAI assessment ({adv.model}):\n  {adv.assessment}")
    if adv.changes:
        print("\nSuggested changes")
        print("-" * 64)
        for c in adv.changes:
            print(f"  {config.LABELS.get(c.setting, c.setting):<16} {str(c.current):>8} -> {str(c.value):<8}  {c.reason}")
    else:
        print("\nNo changes suggested.")
    if adv.notes:
        print(f"\nNotes: {adv.notes}")


def apply_changes(cam: Camera, adv: advisor.Advice) -> list[dict]:
    results = []
    for c in adv.changes:
        try:
            cam.set_setting(c.setting, c.value)
            now = cam.get_setting(c.setting)
            ok = str(now) == str(c.value)
            print(f"  {c.setting}: {c.current} -> {now}  {'OK' if ok else '(camera reports something else)'}")
            results.append({"setting": c.setting, "requested": c.value, "now": now, "ok": ok})
        except CameraError as e:
            print(f"  {c.setting}: FAILED  {e}")
            results.append({"setting": c.setting, "requested": c.value, "error": str(e), "ok": False})
    return results


def run_once(cam: Camera, args, out_dir: Path, last_path: str | None = None) -> str | None:
    settings = cam.settings()
    show_settings(settings)

    photo = cam.latest_photo()
    if photo.path == last_path:
        return last_path
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    img_file = out_dir / f"{stamp}_{photo.path.rsplit('/', 1)[-1].rsplit('.', 1)[0]}.jpg"
    img_file.write_bytes(photo.jpeg)
    print(f"\nLatest photo: {photo.path} ({len(photo.jpeg)/1024:.0f} KB) saved to {img_file}")

    suggest = advisor.fake_suggest if args.fake_ai else advisor.suggest
    print(f"Asking {args.model or config.MODELS[args.provider]} via {args.provider} ..."
          if not args.fake_ai else "Using fake AI (no API call) ...")
    adv = suggest(settings, photo.jpeg, photo.info, goal=args.goal, provider=args.provider,
                  model=args.model, effort=args.effort, fallback=not args.no_fallback)
    show_advice(adv)

    applied = []
    if adv.changes:
        if args.dry_run:
            print("\nDry run: nothing sent to the camera.")
        elif args.yes or input("\nApply these changes to the camera? [y/N] ").strip().lower() == "y":
            print("\nApplying ...")
            applied = apply_changes(cam, adv)
        else:
            print("Skipped.")

    # Keep a record of every run: handy for tuning the prompt later.
    log = {
        "time": stamp, "photo": photo.path, "photo_info": photo.info, "goal": args.goal,
        "settings_before": settings, "advice": adv.raw, "model": adv.model,
        "applied": applied, "dry_run": args.dry_run,
    }
    (out_dir / f"{stamp}_run.json").write_text(json.dumps(log, indent=2, default=str))
    return photo.path


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="canon-tuner", description=__doc__.split("\n")[0])
    p.add_argument("host", help="camera IP shown on its CCAPI screen, e.g. 192.168.1.50")
    p.add_argument("--port", type=int, default=config.DEFAULT_PORT)
    p.add_argument("--goal", help='what you are trying to shoot, e.g. "sharp action, kids playing"')
    p.add_argument("--dry-run", action="store_true", help="show suggestions but never change the camera")
    p.add_argument("--yes", "-y", action="store_true", help="apply without asking")
    p.add_argument("--watch", action="store_true", help="keep running; re-tune whenever a new photo appears")
    p.add_argument("--interval", type=float, default=3.0, help="seconds between checks in --watch mode")
    p.add_argument("--fake-ai", action="store_true", help="skip Claude; make a dummy ISO change (offline testing)")
    p.add_argument("--provider", default=config.PROVIDER, choices=["openrouter", "anthropic"],
                   help=f"AI service (default {config.PROVIDER})")
    p.add_argument("--model", help="override the provider's default model from config.py")
    p.add_argument("--effort", default=config.EFFORT, choices=["low", "medium", "high", "xhigh", "max"])
    p.add_argument("--no-fallback", action="store_true", help="anthropic only: no server-side refusal fallback")
    p.add_argument("--out", default="runs", help="folder for downloaded photos and run logs")
    args = p.parse_args(argv)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    cam = Camera(args.host, args.port)
    try:
        cam.discover()
        info = cam.device_info()
        print(f"Connected: {info.get('productname')} (firmware {info.get('firmwareversion')})")
        last = run_once(cam, args, out_dir)
        while args.watch:
            print(f"\nWatching for a new photo (Ctrl+C to stop) ...")
            while True:
                time.sleep(args.interval)
                try:
                    if cam.latest_image_path() != last:
                        break
                except CameraError:
                    pass  # camera busy while writing the file; try again
            last = run_once(cam, args, out_dir, last)
        return 0
    except KeyboardInterrupt:
        return 0
    except (CameraError, RuntimeError) as e:
        print(f"\nERROR: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
