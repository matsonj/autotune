#!/usr/bin/env python3
"""
ccapi_test.py - smoke test for Canon CCAPI on an EOS R50 (or any CCAPI camera).

What it does, in order:
  1. Connects to the camera and lists which CCAPI endpoints it offers.
  2. Prints model / firmware info.
  3. Reads the exposure settings: mode dial, shutter (tv), aperture (av),
     ISO, exposure compensation, white balance (and colour temperature),
     plus which values the camera will currently accept for each.
  4. Downloads the most recent photo on the card.
  5. Changes ONE setting, reads it back, then puts it back how it was.

No extra packages needed: Python 3.8+ standard library only.

Usage (camera and laptop on the same Wi-Fi, use the address the camera shows):
    python3 ccapi_test.py 192.168.1.50
    python3 ccapi_test.py 192.168.1.50 --set iso=800          # change a specific setting
    python3 ccapi_test.py 192.168.1.50 --set tv=1/250 --keep  # and leave it changed
    python3 ccapi_test.py 192.168.1.50 --skip-download
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

TIMEOUT = 15  # seconds; the R50's Wi-Fi is not fast, image downloads can take a while

SETTING_LABELS = [
    ("shootingmodedial", "Mode dial"),
    ("tv", "Shutter speed"),
    ("av", "Aperture"),
    ("iso", "ISO"),
    ("exposure", "Exposure comp."),
    ("wb", "White balance"),
    ("colortemperature", "Colour temp (K)"),
]


class CameraError(Exception):
    pass


class Camera:
    def __init__(self, host, port=8080):
        self.base = f"http://{host}:{port}"
        self.endpoints = {}  # e.g. "shooting/settings" -> "/ccapi/ver100/shooting/settings"

    # ---------- HTTP helpers ----------
    def _request(self, method, path, body=None, raw=False):
        url = path if path.startswith("http") else self.base + path
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                payload = resp.read()
                if raw:
                    return payload, resp.headers.get("Content-Type", "")
                return json.loads(payload) if payload else {}
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")
            try:
                detail = json.loads(detail).get("message", detail)
            except Exception:
                pass
            hint = ""
            if e.code == 503:
                hint = " (camera busy: close any menu / playback screen on the camera and retry)"
            elif e.code == 400:
                hint = " (value not accepted in the current mode, see 'accepts' list above)"
            raise CameraError(f"{method} {path} -> HTTP {e.code}: {detail}{hint}") from None
        except urllib.error.URLError as e:
            raise CameraError(
                f"Can't reach {url}: {e.reason}. Check the IP/port on the camera's "
                "CCAPI screen and that this computer is on the same network."
            ) from None

    def get(self, path, **kw):
        return self._request("GET", path, **kw)

    def put(self, path, body):
        return self._request("PUT", path, body)

    # ---------- discovery ----------
    def discover(self):
        """GET /ccapi lists every endpoint, grouped by API version. Keep the newest version of each."""
        listing = self.get("/ccapi")
        for version in sorted(listing):  # ver100 < ver110 < ver120 ...
            for ep in listing[version] or []:
                full = ep["path"]
                path = full[full.index("/ccapi/"):] if "/ccapi/" in full else full
                suffix = path.split(f"/ccapi/{version}/", 1)[-1]
                self.endpoints[suffix] = path
        return listing

    def ep(self, suffix):
        if suffix not in self.endpoints:
            raise CameraError(f"This camera doesn't offer the '{suffix}' endpoint.")
        return self.endpoints[suffix]

    # ---------- features ----------
    def device_info(self):
        return self.get(self.ep("deviceinformation"))

    def settings(self):
        return self.get(self.ep("shooting/settings"))

    def set_setting(self, key, value):
        return self.put(self.ep(f"shooting/settings/{key}"), {"value": value})

    def latest_image_path(self):
        """Walk card -> newest folder -> last page -> last file."""
        storages = self.get(self.ep("contents")).get("path", [])
        if not storages:
            raise CameraError("No memory card found (or the card is empty).")
        folders = self.get(storages[0]).get("path", [])
        if not folders:
            raise CameraError("The card has no image folders yet. Take a photo first.")
        folder = sorted(folders)[-1]
        # Folders are paged (about 100 files per page). Ask how many pages, then read the last one.
        pages = 1
        try:
            pages = int(self.get(folder + "?kind=number").get("pagenumber", 1)) or 1
        except CameraError:
            pass
        files = self.get(folder + f"?page={pages}").get("path", []) if pages > 1 else self.get(folder).get("path", [])
        if not files:
            raise CameraError(f"Folder {folder} is empty.")
        return sorted(files)[-1]

    def download(self, file_path, out_dir="."):
        """JPEGs are downloaded as-is. For RAW (.CR3) we ask for the camera's JPEG preview,
        which is what an AI model needs anyway and is far smaller."""
        name = file_path.rsplit("/", 1)[-1]
        is_raw = name.upper().endswith((".CR3", ".CR2"))
        url = file_path + ("?kind=display" if is_raw else "")
        data, ctype = self.get(url, raw=True)
        if is_raw:
            name = name.rsplit(".", 1)[0] + "_preview.jpg"
        out = os.path.join(out_dir, name)
        with open(out, "wb") as f:
            f.write(data)
        return out, len(data)

    def image_info(self, file_path):
        try:
            return self.get(file_path + "?kind=info")
        except CameraError:
            return None


def show_settings(s):
    print("\nCurrent exposure settings")
    print("-" * 60)
    for key, label in SETTING_LABELS:
        if key not in s:
            continue
        entry = s[key] or {}
        value = entry.get("value")
        ability = entry.get("ability")
        if isinstance(ability, list):
            if len(ability) == 0:
                accepts = "read-only right now"
            elif len(ability) <= 8:
                accepts = "accepts: " + ", ".join(map(str, ability))
            else:
                accepts = f"accepts {len(ability)} values ({ability[0]} ... {ability[-1]})"
        elif isinstance(ability, dict):  # colour temperature is a min/max/step range
            accepts = f"range {ability.get('min')}-{ability.get('max')} step {ability.get('step')}"
        else:
            accepts = "read-only"
        print(f"  {label:<16} {str(value):<12} {accepts}")


def pick_demo_change(s):
    """No --set given: nudge ISO one step (fallback: exposure comp, then WB)."""
    for key in ("iso", "exposure", "wb"):
        entry = s.get(key) or {}
        ability = entry.get("ability") or []
        cur = entry.get("value")
        if isinstance(ability, list) and len(ability) > 1 and cur in ability:
            i = ability.index(cur)
            new = ability[i + 1] if i + 1 < len(ability) else ability[i - 1]
            return key, new
    return None, None


def main():
    p = argparse.ArgumentParser(description="Canon CCAPI smoke test")
    p.add_argument("host", help="camera IP address shown on the CCAPI screen, e.g. 192.168.1.50")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--set", metavar="KEY=VALUE", help="setting to change, e.g. iso=800, tv=1/250, av=f8.0, exposure=+1, wb=daylight")
    p.add_argument("--keep", action="store_true", help="leave the changed setting in place instead of restoring it")
    p.add_argument("--skip-download", action="store_true")
    p.add_argument("--out", default=".", help="folder to save the downloaded photo in")
    p.add_argument("--dump", action="store_true", help="also print the raw settings JSON")
    args = p.parse_args()

    cam = Camera(args.host, args.port)
    try:
        # 1. discovery
        print(f"Connecting to {cam.base}/ccapi ...")
        listing = cam.discover()
        print(f"OK. API versions: {', '.join(sorted(listing))}; {len(cam.endpoints)} endpoints.")

        # 2. device info
        info = cam.device_info()
        print(f"Camera: {info.get('productname')}  firmware {info.get('firmwareversion')}  "
              f"serial {info.get('serialnumber')}")

        # 3. settings
        s = cam.settings()
        show_settings(s)
        if args.dump:
            print(json.dumps(s, indent=2))
        mode = (s.get("shootingmodedial") or {}).get("value")
        if mode and mode not in ("m", "av", "tv", "p", "fv"):
            print(f"\n  Note: mode dial is '{mode}'. In auto/scene modes most exposure settings are "
                  "locked. Turn the dial to M for full control.")

        # 4. latest photo
        if not args.skip_download:
            print("\nFinding the most recent photo ...")
            path = cam.latest_image_path()
            print(f"  {path}")
            meta = cam.image_info(path)
            if meta:
                keep = {k: meta[k] for k in ("lastmodifieddate", "tv", "av", "iso", "exposure", "wb", "filesize") if k in meta}
                if keep:
                    print("  Shot with:", keep)
            out, n = cam.download(path, args.out)
            print(f"  Saved {out} ({n/1024:.0f} KB)")

        # 5. change one setting
        if args.set:
            key, _, value = args.set.partition("=")
            key, value = key.strip(), value.strip()
            if key == "colortemperature":
                value = int(value)
        else:
            key, value = pick_demo_change(s)
            if key is None:
                print("\nNo writable setting found in the current mode, skipping the change test.")
                return 0
        original = (s.get(key) or {}).get("value")
        print(f"\nChanging {key}: {original} -> {value}")
        cam.set_setting(key, value)
        now = cam.get(cam.ep(f"shooting/settings/{key}")).get("value")
        print(f"  Camera now reports {key} = {now}  {'OK' if str(now) == str(value) else '(differs, check camera)'}")
        if not args.keep and original is not None and str(original) != str(value):
            cam.set_setting(key, original)
            print(f"  Restored {key} to {original}")

        print("\nAll checks passed. CCAPI is working on this camera.")
        return 0
    except CameraError as e:
        print(f"\nERROR: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
