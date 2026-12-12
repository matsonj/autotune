"""Minimal Canon CCAPI client (standard library only).

Based on the step 1 smoke test (tools/ccapi_test.py). Endpoint paths are discovered
from GET /ccapi at runtime, so differences between camera models/firmware show up
as a clear "endpoint not offered" error rather than a silent 404.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from . import config


class CameraError(Exception):
    pass


@dataclass
class Photo:
    path: str            # CCAPI content path of the file on the card
    jpeg: bytes          # JPEG bytes to send to the model (display-size when possible)
    info: dict | None    # ?kind=info metadata (tv/av/iso/... the photo was shot with), if offered


class Camera:
    def __init__(self, host: str, port: int = config.DEFAULT_PORT, timeout: float = config.HTTP_TIMEOUT):
        self.base = f"http://{host}:{port}"
        self.timeout = timeout
        self.endpoints: dict[str, str] = {}

    # ---------- HTTP ----------
    def _request(self, method: str, path: str, body: Any = None, raw: bool = False):
        url = path if path.startswith("http") else self.base + path
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                payload = resp.read()
                if raw:
                    return payload
                return json.loads(payload) if payload else {}
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")
            try:
                detail = json.loads(detail).get("message", detail)
            except Exception:
                pass
            hint = {
                503: " (camera busy: leave menus/playback on the camera and retry)",
                400: " (value not accepted in the current mode)",
            }.get(e.code, "")
            raise CameraError(f"{method} {path} -> HTTP {e.code}: {detail}{hint}") from None
        except urllib.error.URLError as e:
            raise CameraError(
                f"Can't reach {url}: {e.reason}. Check the IP/port on the camera's CCAPI "
                "screen and that this computer is on the same network."
            ) from None

    def get(self, path: str, **kw):
        return self._request("GET", path, **kw)

    def put(self, path: str, body: Any):
        return self._request("PUT", path, body)

    # ---------- discovery ----------
    def discover(self) -> dict:
        """GET /ccapi lists endpoints per API version; keep the newest version of each."""
        listing = self.get("/ccapi")
        for version in sorted(listing):
            for ep in listing[version] or []:
                full = ep["path"]
                path = full[full.index("/ccapi/"):] if "/ccapi/" in full else full
                suffix = path.split(f"/ccapi/{version}/", 1)[-1]
                self.endpoints[suffix] = path
        return listing

    def ep(self, suffix: str) -> str:
        if not self.endpoints:
            self.discover()
        if suffix not in self.endpoints:
            raise CameraError(f"This camera doesn't offer the '{suffix}' endpoint.")
        return self.endpoints[suffix]

    # ---------- settings ----------
    def device_info(self) -> dict:
        return self.get(self.ep("deviceinformation"))

    def settings(self) -> dict:
        """All shooting settings: {key: {"value": ..., "ability": [...] | {min,max,step} | None}}."""
        return self.get(self.ep("shooting/settings"))

    def get_setting(self, key: str):
        return self.get(self.ep(f"shooting/settings/{key}")).get("value")

    def set_setting(self, key: str, value) -> None:
        self.put(self.ep(f"shooting/settings/{key}"), {"value": value})

    # ---------- photos ----------
    def latest_image_path(self) -> str:
        storages = self.get(self.ep("contents")).get("path", [])
        if not storages:
            raise CameraError("No memory card found (or the card is empty).")
        folders = self.get(storages[0]).get("path", [])
        if not folders:
            raise CameraError("The card has no image folders yet. Take a photo first.")
        folder = sorted(folders)[-1]
        pages = 1
        try:
            pages = int(self.get(folder + "?kind=number").get("pagenumber", 1)) or 1
        except CameraError:
            pass
        files = self.get(folder + (f"?page={pages}" if pages > 1 else "")).get("path", [])
        if not files:
            raise CameraError(f"Folder {folder} is empty.")
        return sorted(files)[-1]

    def latest_photo(self) -> Photo:
        path = self.latest_image_path()
        is_raw = path.upper().endswith((".CR3", ".CR2"))
        try:
            jpeg = self.get(f"{path}?kind={config.IMAGE_KIND}", raw=True)
        except CameraError:
            if is_raw:
                raise
            jpeg = self.get(path, raw=True)  # full-size JPEG; may need shrinking
        try:
            info = self.get(path + "?kind=info")
        except CameraError:
            info = None
        return Photo(path=path, jpeg=jpeg, info=info)


def allowed_values(entry: dict | None) -> list | None:
    """Turn a setting's 'ability' into a flat list of values the camera will accept now.
    Returns None when the setting is read-only in the current mode."""
    if not entry:
        return None
    ability = entry.get("ability")
    if isinstance(ability, list):
        return list(ability) or None
    if isinstance(ability, dict) and {"min", "max", "step"} <= ability.keys():
        lo, hi, step = int(ability["min"]), int(ability["max"]), int(ability["step"]) or 1
        return list(range(lo, hi + 1, step))
    return None
