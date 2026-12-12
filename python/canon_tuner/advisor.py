"""Ask Claude for setting changes, constrained to values the camera will accept.

The JSON schema is built per request from the camera's current 'ability' lists, so the
model physically cannot return a value the camera would reject. We still re-validate
on our side before anything is sent to the camera.
"""

from __future__ import annotations

import base64
import io
import json
from dataclasses import dataclass, field

from . import config
from .ccapi import allowed_values

SYSTEM_PROMPT = """You are an expert photographer helping someone tune the exposure settings of their Canon EOS R50 between shots.

You get the most recent photo from the camera, the settings it was shot with, the camera's current settings, and for each adjustable setting the exact values the camera will accept right now.

Look at the photo the way a skilled photographer would: exposure (clipped highlights, crushed shadows, histogram balance), motion blur or camera shake, depth of field, noise, and colour cast. Then recommend changes for the NEXT shot of a similar scene.

Guidelines:
- Change only what would clearly improve the next shot. If the photo is already good, recommend no changes and say so.
- Keep exposure balanced: when you change one of shutter, aperture or ISO, consider whether another needs to move to compensate.
- Prefer the lowest ISO that still allows a safe shutter speed; for handheld shots keep the shutter at least about 1/(2 x focal length), and faster for moving subjects.
- colortemperature only has an effect when wb is "colortemp". Only change it if you also set wb to "colortemp" or it already is.
- If the mode dial is in a mode where a setting is fixed by the camera, that setting will not be offered; mention in notes if switching the dial (e.g. to M or Av) would help.
- If the user stated a goal, prioritise it.
- Write reasons in one short plain sentence each, for a hobbyist."""


@dataclass
class Change:
    setting: str
    current: object
    value: object
    reason: str


@dataclass
class Advice:
    assessment: str
    changes: list[Change] = field(default_factory=list)
    notes: str = ""
    model: str = ""
    raw: dict = field(default_factory=dict)


def tunable_options(settings: dict) -> dict[str, list]:
    """{setting: allowed values} for the settings we let the model change."""
    out = {}
    for key in config.TUNABLE_SETTINGS:
        values = allowed_values(settings.get(key))
        if values:
            out[key] = values
    return out


def build_schema(options: dict[str, list]) -> dict:
    """One required object per tunable setting: {change: bool, value: <enum>, reason: str}.
    Avoids optional/nullable fields so it works with strict structured outputs."""
    props = {}
    for key, values in options.items():
        value_type = "integer" if all(isinstance(v, int) for v in values) else "string"
        enum = values if value_type == "integer" else [str(v) for v in values]
        props[key] = {
            "type": "object",
            "properties": {
                "change": {"type": "boolean"},
                "value": {"type": value_type, "enum": enum},
                "reason": {"type": "string"},
            },
            "required": ["change", "value", "reason"],
            "additionalProperties": False,
        }
    return {
        "type": "object",
        "properties": {
            "assessment": {"type": "string"},
            "settings": {
                "type": "object",
                "properties": props,
                "required": list(props),
                "additionalProperties": False,
            },
            "notes": {"type": "string"},
        },
        "required": ["assessment", "settings", "notes"],
        "additionalProperties": False,
    }


def build_context(settings: dict, options: dict[str, list], photo_info: dict | None, goal: str | None) -> str:
    current = {k: (settings.get(k) or {}).get("value") for k in config.TUNABLE_SETTINGS + config.CONTEXT_SETTINGS
               if k in settings}
    payload = {
        "current_camera_settings": current,
        "photo_shot_with": photo_info or "unknown (camera did not report it)",
        "allowed_values_now": options,
        "user_goal": goal or "none given; aim for a well-exposed, sharp, natural-looking photo",
    }
    return (
        "Here is the latest photo and the camera state.\n\n"
        + json.dumps(payload, indent=2, default=str)
        + "\n\nFor every setting in the schema, set change=true with a new value only if it should change; "
        "otherwise set change=false and repeat the current value."
    )


def shrink_jpeg(data: bytes) -> bytes:
    """Downscale big JPEGs (Pillow optional). Display-size previews are usually small already."""
    if len(data) <= config.MAX_IMAGE_BYTES:
        return data
    try:
        from PIL import Image
    except ImportError as e:
        raise RuntimeError(
            f"Photo is {len(data)/1e6:.1f} MB, over the {config.MAX_IMAGE_BYTES/1e6:.1f} MB limit. "
            "Install Pillow (pip install pillow) so it can be resized."
        ) from e
    img = Image.open(io.BytesIO(data))
    img.thumbnail((1568, 1568))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=88)
    return buf.getvalue()


def parse_advice(data: dict, settings: dict, options: dict[str, list], model: str = "") -> Advice:
    """Validate the model's JSON against the camera's ability lists and keep real changes only."""
    changes = []
    for key in config.TUNABLE_SETTINGS:  # apply order
        item = (data.get("settings") or {}).get(key)
        if not item or not item.get("change") or key not in options:
            continue
        allowed = options[key]
        value = item.get("value")
        match = next((v for v in allowed if str(v) == str(value)), None)
        if match is None:
            continue  # not acceptable to the camera: drop it rather than send it
        current = (settings.get(key) or {}).get("value")
        if str(match) == str(current):
            continue
        changes.append(Change(key, current, match, item.get("reason", "")))
    return Advice(
        assessment=data.get("assessment", ""),
        changes=changes,
        notes=data.get("notes", ""),
        model=model,
        raw=data,
    )


def suggest(settings: dict, photo_jpeg: bytes, photo_info: dict | None = None, goal: str | None = None,
            model: str = config.MODEL, effort: str = config.EFFORT, fallback: bool = True) -> Advice:
    """Call Claude with the photo + settings and return validated suggestions."""
    import anthropic  # imported here so --fake-ai works without the package

    options = tunable_options(settings)
    if not options:
        return Advice(assessment="", notes="No adjustable settings in the current mode. "
                      "Turn the mode dial to M (or Av/Tv/P) and try again.")

    image_b64 = base64.standard_b64encode(shrink_jpeg(photo_jpeg)).decode()
    client = anthropic.Anthropic()  # ANTHROPIC_API_KEY or `ant auth login` profile

    kwargs = dict(
        model=model,
        max_tokens=16000,
        system=SYSTEM_PROMPT,
        output_config={
            "effort": effort,
            "format": {"type": "json_schema", "schema": build_schema(options)},
        },
        messages=[{
            "role": "user",
            "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": image_b64}},
                {"type": "text", "text": build_context(settings, options, photo_info, goal)},
            ],
        }],
    )
    if fallback:
        # If a safety classifier wrongly declines, the API retries on a fallback model in the same call.
        kwargs.update(betas=["server-side-fallback-2026-07-01"], fallbacks="default")

    response = client.beta.messages.create(**kwargs)

    if response.stop_reason == "refusal":
        raise RuntimeError("Claude declined this request (stop_reason=refusal).")
    if response.stop_reason == "max_tokens":
        raise RuntimeError("Claude's answer was cut off (max_tokens). Try lower effort.")
    text = next(b.text for b in response.content if b.type == "text")
    return parse_advice(json.loads(text), settings, options, model=response.model)


def fake_suggest(settings: dict, *_args, **_kwargs) -> Advice:
    """Offline stand-in for suggest(): nudges ISO one step. Lets you test the loop with no API key."""
    options = tunable_options(settings)
    data = {"assessment": "[fake AI] No model was called.", "settings": {}, "notes": "Run without --fake-ai for real advice."}
    if "iso" in options:
        cur = (settings.get("iso") or {}).get("value")
        vals = options["iso"]
        i = vals.index(cur) if cur in vals else 0
        new = vals[i + 1] if i + 1 < len(vals) else vals[max(i - 1, 0)]
        data["settings"]["iso"] = {"change": True, "value": new, "reason": "Fake change to test the apply step."}
    return parse_advice(data, settings, options, model="fake")
