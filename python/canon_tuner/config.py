"""Knobs you are most likely to change after running tools/ccapi_test.py on the real camera.

Everything camera-specific that we have NOT verified on the R50 yet lives here, so
adjusting to what the camera actually reports should mean editing this file only.
"""

# Claude model and effort. Opus 5.5 defaults to "medium" effort; we set it explicitly.
MODEL = "claude-opus-5-5"
EFFORT = "medium"  # low | medium | high | xhigh | max

# CCAPI defaults (confirmed in step 1 docs, not yet on the real camera).
DEFAULT_PORT = 8080
HTTP_TIMEOUT = 15  # seconds; R50 Wi-Fi is slow, image downloads can take a while

# Settings the AI may change, in the order they get applied.
# Keys are the names under shooting/settings. Order matters: wb before colortemperature.
TUNABLE_SETTINGS = [
    "tv",               # shutter speed, e.g. "1/250"
    "av",               # aperture, e.g. "f5.6"
    "iso",              # e.g. "800" or "auto"
    "exposure",         # exposure compensation, e.g. "+0_1/3"
    "wb",               # white balance, e.g. "daylight"
    "colortemperature", # Kelvin; only meaningful when wb == "colortemp"
]

# Read-only context we send to the model so it knows what mode the camera is in.
CONTEXT_SETTINGS = ["shootingmodedial", "metering", "drive", "afoperation"]

# Shown to the user next to each key.
LABELS = {
    "shootingmodedial": "Mode dial",
    "tv": "Shutter speed",
    "av": "Aperture",
    "iso": "ISO",
    "exposure": "Exposure comp.",
    "wb": "White balance",
    "colortemperature": "Colour temp (K)",
    "metering": "Metering",
    "drive": "Drive mode",
    "afoperation": "AF operation",
}

# Image sent to Claude: ask the camera for its display-size JPEG instead of the full file.
# Works for RAW (.CR3) per the CCAPI reference; for JPEG we try it and fall back to the original.
IMAGE_KIND = "display"
MAX_IMAGE_BYTES = 4_500_000  # stay under the API's per-image limit
