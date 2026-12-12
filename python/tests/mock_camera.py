#!/usr/bin/env python3
"""A fake CCAPI camera for testing without the R50.

    python tests/mock_camera.py                       # serves on 127.0.0.1:8090
    python tests/mock_camera.py --image my_photo.jpg  # serve a real photo so the AI has something to judge
    python -m canon_tuner 127.0.0.1 --port 8090 --dry-run

The response shapes follow Canon's CCAPI reference as we understand it. Once the real
camera's output from tools/ccapi_test.py --dump is in, update SETTINGS below to match.
"""

import argparse
import base64
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TINY_JPEG = base64.b64decode("/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAA0JCgsKCA0LCgsODg0PEyAVExISEyccHhcgLikxMC4pLSwzOko+MzZGNywtQFdBRkxOUlNSMj5aYVpQYEpRUk//2wBDAQ4ODhMREyYVFSZPNS01T09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT0//wAARCAAwAEADASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwCaiiiuowCiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooA//Z")

V = "/ccapi/ver100"
SETTINGS = {
    "shootingmodedial": {"value": "m", "ability": []},
    "tv": {"value": "1/60", "ability": ["30\"", "1\"", "0\"5", "1/4", "1/15", "1/30", "1/60", "1/125",
                                         "1/250", "1/500", "1/1000", "1/2000", "1/4000"]},
    "av": {"value": "f5.6", "ability": ["f4.5", "f5.0", "f5.6", "f6.3", "f7.1", "f8.0", "f11", "f16", "f22"]},
    "iso": {"value": "400", "ability": ["auto", "100", "200", "400", "800", "1600", "3200", "6400", "12800"]},
    "exposure": {"value": "+0_0/3", "ability": ["-1_0/3", "-0_2/3", "-0_1/3", "+0_0/3", "+0_1/3", "+0_2/3", "+1_0/3"]},
    "wb": {"value": "auto", "ability": ["auto", "awbwhite", "daylight", "shade", "cloudy", "tungsten",
                                         "whitefluorescent", "flash", "colortemp"]},
    "colortemperature": {"value": 5200, "ability": {"min": 2500, "max": 10000, "step": 100}},
    "metering": {"value": "evaluative", "ability": ["evaluative", "partial", "center_weighted_average"]},
    "drive": {"value": "single", "ability": ["single", "highspeed", "lowspeed"]},
    "afoperation": {"value": "oneshot", "ability": ["oneshot", "servo"]},
}
FILES = ["IMG_0001.JPG", "IMG_0002.JPG"]
IMAGE = TINY_JPEG


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *a):
        print("  mock:", self.command, self.path)

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path, _, query = self.path.partition("?")
        host = f"http://{self.headers.get('Host')}"
        if path == "/ccapi":
            eps = ["deviceinformation", "shooting/settings", "contents"] + [f"shooting/settings/{k}" for k in SETTINGS]
            return self._json({"ver100": [{"path": f"{host}{V}/{e}", "get": True, "put": e.startswith("shooting/settings/")} for e in eps]})
        if path == f"{V}/deviceinformation":
            return self._json({"manufacturer": "Canon Inc.", "productname": "Mock EOS R50", "firmwareversion": "1.5.0", "serialnumber": "000000000000"})
        if path == f"{V}/shooting/settings":
            return self._json(SETTINGS)
        if path.startswith(f"{V}/shooting/settings/"):
            key = path.rsplit("/", 1)[-1]
            return self._json(SETTINGS[key]) if key in SETTINGS else self._json({"message": "Not found"}, 404)
        if path == f"{V}/contents":
            return self._json({"path": [f"{V}/contents/sd"]})
        if path == f"{V}/contents/sd":
            return self._json({"path": [f"{V}/contents/sd/100CANON"]})
        if path == f"{V}/contents/sd/100CANON":
            if query == "kind=number":
                return self._json({"contentsnumber": len(FILES), "pagenumber": 1})
            return self._json({"path": [f"{V}/contents/sd/100CANON/{f}" for f in FILES]})
        if path.startswith(f"{V}/contents/sd/100CANON/"):
            if query == "kind=info":
                return self._json({"filesize": len(IMAGE), "tv": "1/60", "av": "f5.6", "iso": "400", "exposure": "+0_0/3", "wb": "auto"})
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(IMAGE)))
            self.end_headers()
            self.wfile.write(IMAGE)
            return
        self._json({"message": "Not found"}, 404)

    def do_PUT(self):
        key = self.path.rsplit("/", 1)[-1]
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        entry = SETTINGS.get(key)
        if entry is None:
            return self._json({"message": "Not found"}, 404)
        ability = entry["ability"]
        value = body.get("value")
        ok = (isinstance(ability, list) and value in ability) or (
            isinstance(ability, dict) and isinstance(value, int) and ability["min"] <= value <= ability["max"])
        if not ok:
            return self._json({"message": "Invalid parameter"}, 400)
        entry["value"] = value
        self._json({"value": value})


def main():
    global IMAGE
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8090)
    p.add_argument("--image", help="JPEG to serve as the latest photo")
    args = p.parse_args()
    if args.image:
        IMAGE = open(args.image, "rb").read()
    print(f"Mock CCAPI camera on http://127.0.0.1:{args.port}/ccapi")
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
