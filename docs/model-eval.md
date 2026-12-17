# Vision model bake-off (planned, not built yet)

Goal: pick the model that gives the best camera-setting suggestions for a
single photo from the Canon EOS R50. Cost doesn't matter, only quality.
Models are called through OpenRouter.

## Why we need our own eval

Public evals cover only part of what we need (as of 2026-12-13):

- **Judging image quality** (blur, noise, exposure): GPT-6 Astra leads the only
  frontier comparison on Q-Bench2/UniPercept, at 86.2, ahead of Kimi K3 (83.1),
  Qwen 3.8 Max (81.1) and Gemini 3.1 Pro (79.5). Claude wasn't scored.
  <https://arxiv.org/html/2609.35718v1>
- **General vision**: on Roboflow's leaderboard, GPT-6.2 Astra and Gemini 4 Carbon
  tie for first (78.0%). Claude Fable 5.2 is 8th and Claude Opus 5.5 is 13th.
  <https://playground.roboflow.com/evals>
- **Suggesting camera settings**: no current benchmark tests this. In CameraBench,
  most of the older models it tested were near chance at working out aperture, ISO
  or shutter speed from a photo. <https://arxiv.org/html/2504.10090>

Starting choice: GPT-6.3 Astra (`~openai/gpt-astra-latest` on OpenRouter). This
eval checks that choice.

## Candidates

| Model | OpenRouter id |
|---|---|
| GPT-6.3 Astra | `~openai/gpt-astra-latest` (pin the dated id once one is listed) |
| Gemini 4 Carbon | `google/gemini-4-carbon` |
| Claude Fable 5.2 | check the id on openrouter.ai |
| Claude Opus 5.5 (current baseline) | check the id on openrouter.ai |

Use each model's highest reasoning setting.

## Dataset (needs the camera)

Shoot about 10 scenes on the R50 in **M** mode, on a tripod where possible. Mix
the conditions: daylight, tungsten indoors, low light, something moving, and a
portrait.

For each scene, shoot one **reference** frame with good settings, then frames
that are deliberately wrong in one way each:

| Fault | How to make it |
|---|---|
| Overexposed | +2 EV (slower shutter or higher ISO) |
| Underexposed | -2 EV |
| Wrong white balance | Tungsten WB in daylight, or daylight WB under tungsten |
| Motion blur | A shutter speed of 1/15 or slower on a moving subject |
| Noise | ISO 12800 with a faster shutter to keep the exposure the same |
| Missed focus or shallow depth | f/4.5 or wider, focused off the subject |

That's about 60 frames. For each frame, save the display JPEG from CCAPI
(`?kind=display`) plus a JSON record holding:

- the current `tv`, `av`, `iso`, `exposure`, `wb` and `colortemperature`;
- each setting's `ability` list (the values the camera accepts);
- the fault label and the reference settings, which serve as ground truth.

Layout: `eval/data/<scene>/<frame>.jpg` + `<frame>.json`.

## Running it

- Give the model the same prompt and JSON output schema the app uses, so the eval
  tests the real path.
- Send each frame to each model 3 times, to measure consistency.
  About 4 models × 60 frames × 3 runs ≈ 720 calls.
- Save the raw responses, so the results can be scored again later.

## Scoring (per response)

1. **Diagnosis**: does it name the injected fault? (0/1)
2. **Direction**: does each changed setting move toward the reference? (count
   right/wrong)
3. **Magnitude**: does the total exposure change land within 1 stop of the
   reference? (0/1)
4. **Valid values**: is every suggested value in the camera's `ability` list?
   (0/1; an invalid value fails the response)
5. **No collateral damage**: are settings unrelated to the fault left alone,
   unless the change is justified? (0/1)
6. **Reference frames**: for a reference frame, does it say "no change" or suggest
   only small changes? This guards against over-tuning.

Report each model's mean score per fault type and overall, plus how much its 3
runs disagree. If the top two are within noise, pick the more consistent one.

## Open items

- The OpenRouter key goes in an environment variable (`OPENROUTER_API_KEY`). Never
  commit it or paste it into chat.
- Optionally, add a second round where the suggested settings are applied over
  CCAPI and the shot is retaken. Then score the new frame against the reference.
