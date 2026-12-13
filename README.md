# Canon auto tuning

Pull the latest photo and current settings from a **Canon EOS R50** over Wi-Fi (Canon CCAPI), ask a vision model what to change, and apply the changes back to the camera.

Default model: **GPT-6.3 Astra via [OpenRouter](https://openrouter.ai/~openai/gpt-astra-latest)** (`~openai/gpt-astra-latest`), chosen for photo-quality judging. Claude (`claude-opus-5-5`, Anthropic API) is still available with `--provider anthropic`. Both get the same prompt and the same JSON schema.

```
camera ──CCAPI (HTTP :8080)──▶ latest photo + settings + accepted values
                                   │
                                   ▼
                    AI model: photo + settings → JSON suggestions
                    (schema built from the camera's own "ability" lists,
                     so it can only suggest values the camera accepts)
                                   │
                                   ▼
camera ◀──PUT shooting/settings/<key>── apply (or dry run), then read back
```

## Status

| Part | State |
|---|---|
| `docs/R50_CCAPI_setup_guide.md`, `python/tools/ccapi_test.py` | Step 1: activate CCAPI and smoke-test the camera. **Not run on the real R50 yet.** |
| `python/` | Working prototype of the AI loop. Tested against a mock camera and fake OpenRouter/Anthropic endpoints only; no real model call yet. |
| `ios/` | SwiftUI skeleton. **Never compiled**: written while the Mac was offline. See `ios/README.md`. |

Nothing here has touched the real camera yet. Response shapes and setting value formats (e.g. `"1/250"`, `"f5.6"`, `"+0_1/3"`) come from Canon's CCAPI docs. Expect small adjustments after the first real run; they should land in `python/canon_tuner/config.py` and `tests/mock_camera.py`.

## Python prototype (Linux, Windows, macOS)

Needs Python 3.10+.

```bash
cd python
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

API key for the default provider: copy `.env.example` to `.env` in the repo root and fill in `OPENROUTER_API_KEY`, or set it in your shell:

```bash
export OPENROUTER_API_KEY=sk-or-...        # Windows PowerShell: $env:OPENROUTER_API_KEY="sk-or-..."
```

For `--provider anthropic`: `pip install anthropic`, then `ant auth login` (browser sign-in, no key to copy) or set `ANTHROPIC_API_KEY`.

Never commit a key: `.env` is git-ignored, and the iOS app keeps its keys in the Keychain.

### 1. Check the camera (step 1)

Follow `docs/R50_CCAPI_setup_guide.md`, then:

```bash
python tools/ccapi_test.py 192.168.1.50 --dump
```

Please send back that output: it shows exactly how the R50 names its settings and values.

### 2. Run the tuner

Put the mode dial on **M** (or Av/Tv/P) so settings are writable, take a photo, then:

```bash
python -m canon_tuner 192.168.1.50 --dry-run                 # suggestions only, camera untouched
python -m canon_tuner 192.168.1.50                           # asks before applying
python -m canon_tuner 192.168.1.50 --goal "sharp shots of my kids running"
python -m canon_tuner 192.168.1.50 --watch --yes             # re-tune after every new shot
```

Options: `--provider openrouter|anthropic`, `--model` (any OpenRouter vision model id, e.g. `google/gemini-4-carbon`), `--effort low|medium|high` (default `high`; Claude also takes `xhigh|max`), `--no-fallback`, `--out DIR`.
Each run saves the photo and a JSON log (settings before, the model's raw answer, what was applied) under `runs/`, which is useful for tuning the prompt and comparing models.

### Try it without the camera

```bash
python tests/mock_camera.py &                                 # fake CCAPI camera on :8090
python -m canon_tuner 127.0.0.1 --port 8090 --fake-ai --yes   # no API key needed
python tests/mock_camera.py --image some_photo.jpg &          # serve a real photo...
python -m canon_tuner 127.0.0.1 --port 8090 --dry-run         # ...and get real AI advice on it
python -m unittest discover -s tests -v                       # offline test suite
```

### How it works

- `canon_tuner/ccapi.py`: CCAPI client (stdlib only). Discovers endpoints from `GET /ccapi`, reads `shooting/settings`, finds the newest file on the card, downloads the `?kind=display` JPEG (also works for RAW), and writes settings with `PUT`.
- `canon_tuner/advisor.py`: builds a JSON schema whose `enum`s are the camera's current accepted values and sends photo + settings to the model with strict structured output. On OpenRouter that's `response_format: json_schema` with `provider.require_parameters` so only endpoints that enforce the schema are used; on Anthropic it's `output_config.format` plus server-side refusal fallback. Either way the answer is re-validated before anything is applied.
- `canon_tuner/config.py`: provider, models, effort, which settings may be tuned and in what order. **Edit this first** when the real camera disagrees.
- `canon_tuner/cli.py`: the loop: read → ask → show → confirm → apply → read back.

## Known limits

- The mode dial is read-only over CCAPI. In A+ or scene modes most settings are locked, and the tool will say so.
- In camera access point mode the phone or laptop has no internet over Wi-Fi. The planned field setup avoids this: the R50 joins the iPhone's Personal Hotspot, so the phone talks to the camera locally and to the AI service over cellular (see `ios/README.md`). At home, both on the same Wi-Fi works too.
- `colortemperature` only matters when `wb` is `colortemp`, so the tool applies `wb` first.
