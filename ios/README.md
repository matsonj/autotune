# Canon Tuner iOS app (skeleton)

> **Not built yet.** This SwiftUI code was written without a Mac, so it has never been compiled or run.
> Expect a few compiler fixes the first time you open it in Xcode.

## What's here

| File | Purpose |
|---|---|
| `CanonTunerApp.swift` | App entry point |
| `ContentView.swift` | Single screen: camera IP + Connect, current settings, "Get latest photo & suggest", suggestions with toggles and **Apply to camera**, settings sheet for the API key |
| `TuningViewModel.swift` | Connect / analyze / apply flow |
| `CCAPIClient.swift` | Canon CCAPI over HTTP (same logic as `python/canon_tuner/ccapi.py`) |
| `ClaudeClient.swift` | Calls the Claude Messages API with the photo + settings, structured JSON output limited to the camera's accepted values (same as `python/canon_tuner/advisor.py`) |
| `Models.swift`, `JSONValue.swift` | Data types; `TunerConfig` holds the model, effort and the list of tunable settings |
| `KeychainStore.swift` | Keeps your Anthropic API key in the Keychain |
| `Info-additions.plist` | Keys to add to the target's Info: local network permission + plain-HTTP to local addresses |

## Create the Xcode project (once your Mac is back)

1. Xcode → File → New → Project → iOS App. Name `CanonTuner`, interface SwiftUI, language Swift. Minimum iOS 17.
2. Delete the generated `ContentView.swift` and `CanonTunerApp.swift`, then drag every `.swift` file from this folder into the project (tick "Copy items if needed" off so it references the repo files).
3. Target → Info: add the two keys from `Info-additions.plist`.
4. Build to your iPhone, open the gear icon, paste an Anthropic API key.
5. Put the camera on the same Wi-Fi in CCAPI mode, enter its IP, tap Connect.

## Things to verify on the device

- **Camera access point mode:** while the phone is joined to the camera's Wi-Fi, iOS may have no internet on Wi-Fi. The Claude call then needs cellular data. If it fails, test on home Wi-Fi first (both camera and phone joined to the router).
- The local network permission prompt appears on the first Connect.
- An API key in an app is fine for personal use on your own phone; don't ship this to others without a small backend in front of the API.
