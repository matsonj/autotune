import Foundation

/// Keep in sync with python/canon_tuner/config.py.
enum TunerConfig {
    static let defaultProvider = AIProvider.openRouter
    static let openRouterModel = "~openai/gpt-astra-latest"  // GPT-6.3 Astra as of Dec 2026
    static let openRouterURL = "https://openrouter.ai/api/v1/chat/completions"
    static let anthropicModel = "claude-opus-5-5"
    static let effort = "high"
    static let defaultPort = 8080
    /// Settings the AI may change, in apply order (wb before colortemperature).
    static let tunableSettings = ["tv", "av", "iso", "exposure", "wb", "colortemperature"]
    static let contextSettings = ["shootingmodedial", "metering", "drive", "afoperation"]
    static let labels: [String: String] = [
        "shootingmodedial": "Mode dial", "tv": "Shutter speed", "av": "Aperture", "iso": "ISO",
        "exposure": "Exposure comp.", "wb": "White balance", "colortemperature": "Colour temp (K)",
        "metering": "Metering", "drive": "Drive mode", "afoperation": "AF operation",
    ]
}

/// One entry under shooting/settings: current value + what the camera accepts right now.
struct CameraSetting: Hashable, Sendable {
    let key: String
    let value: JSONValue
    let ability: JSONValue?

    /// Values the camera will accept now, or nil if read-only in the current mode.
    var allowedValues: [JSONValue]? {
        switch ability {
        case .array(let list) where !list.isEmpty:
            return list
        case .object:
            guard let lo = ability?["min"]?.intValue, let hi = ability?["max"]?.intValue else { return nil }
            let step = max(ability?["step"]?.intValue ?? 1, 1)
            return stride(from: lo, through: hi, by: step).map { .int($0) }
        default:
            return nil
        }
    }

    var label: String { TunerConfig.labels[key] ?? key }
}

struct Photo: Sendable {
    let path: String
    let jpeg: Data
    let info: [String: JSONValue]?
}

struct Suggestion: Identifiable, Hashable {
    var id: String { setting }
    let setting: String
    let current: JSONValue
    let value: JSONValue
    let reason: String
    var selected = true

    var label: String { TunerConfig.labels[setting] ?? setting }
}

struct Advice {
    let assessment: String
    var suggestions: [Suggestion]
    let notes: String
    let model: String
}
