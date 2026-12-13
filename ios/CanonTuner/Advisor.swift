import Foundation
import UIKit

enum AIProvider: String, CaseIterable, Identifiable {
    case openRouter = "OpenRouter"
    case anthropic = "Anthropic"
    var id: String { rawValue }
}

enum AdvisorError: LocalizedError {
    case noAPIKey(AIProvider)
    case http(Int, String)
    case refused(String?)
    case truncated
    case badResponse(String)

    var errorDescription: String? {
        switch self {
        case .noAPIKey(let p): return "Add your \(p.rawValue) API key in Settings first."
        case .http(let code, let m): return "AI service error \(code): \(m)"
        case .refused(let m): return "The model declined this request\(m.map { ": \($0)" } ?? ".")"
        case .truncated: return "The model's answer was cut off. Try a lower effort."
        case .badResponse(let m): return "Unexpected response from the AI service: \(m)"
        }
    }
}

/// Anything that can turn photo + settings into validated suggestions.
protocol SettingsAdvisor {
    func suggest(settings: [String: CameraSetting], photo: Photo, goal: String?) async throws -> Advice
}

/// Prompt, schema and validation shared by every provider.
/// Mirrors python/canon_tuner/advisor.py; keep the prompt in sync with it.
enum Advisor {
    static let systemPrompt = """
    You are an expert photographer helping someone tune the exposure settings of their Canon EOS R50 between shots.

    You get the most recent photo from the camera, the settings it was shot with, the camera's current settings, and for each adjustable setting the exact values the camera will accept right now.

    Look at the photo the way a skilled photographer would: exposure (clipped highlights, crushed shadows, histogram balance), motion blur or camera shake, depth of field, noise, and colour cast. Then recommend changes for the NEXT shot of a similar scene.

    Guidelines:
    - Change only what would clearly improve the next shot. If the photo is already good, recommend no changes and say so.
    - Keep exposure balanced: when you change one of shutter, aperture or ISO, consider whether another needs to move to compensate.
    - Prefer the lowest ISO that still allows a safe shutter speed; for handheld shots keep the shutter at least about 1/(2 x focal length), and faster for moving subjects.
    - colortemperature only has an effect when wb is "colortemp". Only change it if you also set wb to "colortemp" or it already is.
    - If the mode dial is in a mode where a setting is fixed by the camera, that setting will not be offered; mention in notes if switching the dial (e.g. to M or Av) would help.
    - If the user stated a goal, prioritise it.
    - Write reasons in one short plain sentence each, for a hobbyist.
    """

    static func tunableOptions(_ settings: [String: CameraSetting]) -> [(String, [JSONValue])] {
        TunerConfig.tunableSettings.compactMap { key in
            guard let vals = settings[key]?.allowedValues else { return nil }
            return (key, vals)
        }
    }

    /// One required object per setting with an enum of the camera's accepted values,
    /// so the model can't suggest something the camera would reject.
    static func schema(_ options: [(String, [JSONValue])]) -> [String: Any] {
        var props: [String: Any] = [:]
        for (key, values) in options {
            let allInts = values.allSatisfy { if case .int = $0 { return true } else { return false } }
            let enumValues: [Any] = values.map { allInts ? $0.foundationValue : $0.description }
            props[key] = [
                "type": "object",
                "properties": [
                    "change": ["type": "boolean"],
                    "value": ["type": allInts ? "integer" : "string", "enum": enumValues],
                    "reason": ["type": "string"],
                ],
                "required": ["change", "value", "reason"],
                "additionalProperties": false,
            ]
        }
        return [
            "type": "object",
            "properties": [
                "assessment": ["type": "string"],
                "settings": [
                    "type": "object",
                    "properties": props,
                    "required": options.map { $0.0 },
                    "additionalProperties": false,
                ],
                "notes": ["type": "string"],
            ],
            "required": ["assessment", "settings", "notes"],
            "additionalProperties": false,
        ]
    }

    /// The user message text: current settings, accepted values, the shot's metadata and the goal.
    static func contextText(settings: [String: CameraSetting], options: [(String, [JSONValue])], photo: Photo, goal: String?) throws -> String {
        var current: [String: Any] = [:]
        for key in TunerConfig.tunableSettings + TunerConfig.contextSettings {
            if let s = settings[key] { current[key] = s.value.foundationValue }
        }
        let context: [String: Any] = [
            "current_camera_settings": current,
            "photo_shot_with": photo.info.map { $0.mapValues(\.foundationValue) as Any } ?? "unknown",
            "allowed_values_now": Dictionary(uniqueKeysWithValues: options.map { ($0.0, $0.1.map(\.foundationValue)) }),
            "user_goal": (goal?.isEmpty == false ? goal! : "none given; aim for a well-exposed, sharp, natural-looking photo"),
        ]
        let contextJSON = String(decoding: try JSONSerialization.data(withJSONObject: context, options: [.prettyPrinted, .sortedKeys]), as: UTF8.self)
        return "Here is the latest photo and the camera state.\n\n\(contextJSON)\n\nFor every setting in the schema, set change=true with a new value only if it should change; otherwise set change=false and repeat the current value."
    }

    static let noOptionsAdvice = Advice(assessment: "", suggestions: [], notes: "No adjustable settings in this mode. Turn the dial to M, Av, Tv or P.", model: "")

    /// Re-check every value against the camera's ability list; keep real changes only, in apply order.
    static func parse(_ data: JSONValue, settings: [String: CameraSetting], options: [(String, [JSONValue])], model: String) -> Advice {
        let allowed = Dictionary(uniqueKeysWithValues: options)
        var out: [Suggestion] = []
        for key in TunerConfig.tunableSettings {
            guard let item = data["settings"]?[key], case .bool(true)? = item["change"],
                  let vals = allowed[key], let requested = item["value"],
                  let match = vals.first(where: { $0.description == requested.description }),
                  let current = settings[key]?.value, current.description != match.description
            else { continue }
            out.append(Suggestion(setting: key, current: current, value: match, reason: item["reason"]?.description ?? ""))
        }
        return Advice(assessment: data["assessment"]?.description ?? "", suggestions: out,
                      notes: data["notes"]?.description ?? "", model: model)
    }

    /// Keep images under the API limit; display-size previews are usually small already.
    static func shrink(_ jpeg: Data, maxBytes: Int = 4_500_000) -> Data {
        guard jpeg.count > maxBytes, let img = UIImage(data: jpeg) else { return jpeg }
        let scale = 1568 / max(img.size.width, img.size.height)
        let size = CGSize(width: img.size.width * scale, height: img.size.height * scale)
        let resized = UIGraphicsImageRenderer(size: size).image { _ in img.draw(in: CGRect(origin: .zero, size: size)) }
        return resized.jpegData(compressionQuality: 0.88) ?? jpeg
    }
}
