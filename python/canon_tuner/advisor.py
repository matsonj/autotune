"""Ask the AI model for setting changes, constrained to values the camera will accept.

Providers: OpenRouter (default, GPT-6.3 Astra) or Anthropic (Claude direct); see config.py.

The JSON schema is built per request from the camera's current 'ability' lists, so the
model physically cannot return a value the camera would reject. We still re-validate
on our side before anything is sent to the camera.
"""

from __future__ import annotations

import base64
import io
import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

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
            provider: str = config.PROVIDER, model: str | None = None, effort: str = config.EFFORT,
            fallback: bool = True) -> Advice:
    """Send photo + settings to the chosen provider and return validated suggestions."""
    options = tunable_options(settings)
    if not options:
        return Advice(assessment="", notes="No adjustable settings in the current mode. "
                      "Turn the mode dial to M (or Av/Tv/P) and try again.")
    image_b64 = base64.standard_b64encode(shrink_jpeg(photo_jpeg)).decode()
    text = build_context(settings, options, photo_info, goal)
    schema = build_schema(options)
    model = model or config.MODELS[provider]

    if provider == "openrouter":
        data, served_by = _call_openrouter(model, effort, image_b64, text, schema)
    elif provider == "anthropic":
        data, served_by = _call_anthropic(model, effort, image_b64, text, schema, fallback)
    else:
        raise RuntimeError(f"Unknown provider {provider!r} (use openrouter or anthropic).")
    return parse_advice(data, settings, options, model=served_by)


def _call_openrouter(model: str, effort: str, image_b64: str, text: str, schema: dict) -> tuple[dict, str]:
    """OpenAI-style chat completions on OpenRouter, with strict JSON-schema output."""
    key = load_key("OPENROUTER_API_KEY")
    if not key:
        raise RuntimeError("Set OPENROUTER_API_KEY (environment variable or a .env file next to README.md).")
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
                {"type": "text", "text": text},
            ]},
        ],
        "reasoning": {"effort": effort if effort in ("low", "medium", "high") else "high"},
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "camera_settings_advice", "strict": True, "schema": schema},
        },
        # Only route to endpoints that honour response_format, so the schema is enforced.
        "provider": {"require_parameters": True},
    }
    req = urllib.request.Request(
        config.OPENROUTER_URL, data=json.dumps(body).encode(), method="POST",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                 "X-Title": "Canon auto tuning"},
    )
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            out = json.loads(resp.read())
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")
        try:
            detail = json.loads(detail)["error"]["message"]
        except Exception:
            pass
        raise RuntimeError(f"OpenRouter error {e.code}: {detail}") from None
    except urllib.error.URLError as e:
        raise RuntimeError(f"Can't reach OpenRouter: {e.reason}") from None

    if "error" in out:
        raise RuntimeError(f"OpenRouter error: {out['error'].get('message', out['error'])}")
    choice = out["choices"][0]
    if choice.get("finish_reason") == "length":
        raise RuntimeError("The model's answer was cut off. Try a lower effort.")
    content = choice["message"].get("content")
    if not content:
        refusal = choice["message"].get("refusal")
        raise RuntimeError(f"The model returned no answer{': ' + refusal if refusal else ''}.")
    return json.loads(content), out.get("model", model)


def _call_anthropic(model: str, effort: str, image_b64: str, text: str, schema: dict,
                    fallback: bool) -> tuple[dict, str]:
    import anthropic  # only needed for this provider

    client = anthropic.Anthropic()  # ANTHROPIC_API_KEY or `ant auth login` profile
    kwargs = dict(
        model=model,
        max_tokens=16000,
        system=SYSTEM_PROMPT,
        output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
        messages=[{
            "role": "user",
            "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": image_b64}},
                {"type": "text", "text": text},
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
    text_out = next(b.text for b in response.content if b.type == "text")
    return json.loads(text_out), response.model


def load_key(name: str) -> str:
    """Environment variable first, then a git-ignored .env in the repo root or python/ folder."""
    if os.environ.get(name):
        return os.environ[name].strip()
    here = Path(__file__).resolve().parent
    for env_file in (Path.cwd() / ".env", here.parent / ".env", here.parent.parent / ".env"):
        if env_file.is_file():
            for line in env_file.read_text().splitlines():
                k, sep, v = line.partition("=")
                if sep and k.strip() == name:
                    return v.strip().strip('"').strip("'")
    return ""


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
