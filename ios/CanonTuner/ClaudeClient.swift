import Foundation

/// Claude via the Anthropic Messages API (no official Swift SDK, so plain HTTP).
struct ClaudeClient: SettingsAdvisor {
    var apiKey: String
    var model = TunerConfig.anthropicModel
    var effort = TunerConfig.effort
    var useFallback = true

    func suggest(settings: [String: CameraSetting], photo: Photo, goal: String?) async throws -> Advice {
        guard !apiKey.isEmpty else { throw AdvisorError.noAPIKey(.anthropic) }
        let options = Advisor.tunableOptions(settings)
        guard !options.isEmpty else { return Advisor.noOptionsAdvice }
        let text = try Advisor.contextText(settings: settings, options: options, photo: photo, goal: goal)

        var body: [String: Any] = [
            "model": model,
            "max_tokens": 16000,
            "system": Advisor.systemPrompt,
            "output_config": [
                "effort": effort,
                "format": ["type": "json_schema", "schema": Advisor.schema(options)],
            ],
            "messages": [[
                "role": "user",
                "content": [
                    ["type": "image", "source": ["type": "base64", "media_type": "image/jpeg",
                                                 "data": Advisor.shrink(photo.jpeg).base64EncodedString()]],
                    ["type": "text", "text": text],
                ],
            ]],
        ]
        if useFallback { body["fallbacks"] = "default" }

        var req = URLRequest(url: URL(string: "https://api.anthropic.com/v1/messages")!)
        req.httpMethod = "POST"
        req.timeoutInterval = 300
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.setValue(apiKey, forHTTPHeaderField: "x-api-key")
        req.setValue("2026-10-21", forHTTPHeaderField: "anthropic-version")
        if useFallback { req.setValue("server-side-fallback-2026-07-01", forHTTPHeaderField: "anthropic-beta") }
        req.httpBody = try JSONSerialization.data(withJSONObject: body)

        let (data, resp) = try await URLSession.shared.data(for: req)
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        let json = try JSONDecoder().decode(JSONValue.self, from: data)
        guard code == 200 else {
            throw AdvisorError.http(code, json["error"]?["message"]?.description ?? String(decoding: data, as: UTF8.self))
        }
        switch json["stop_reason"]?.description {
        case "refusal": throw AdvisorError.refused(nil)
        case "max_tokens": throw AdvisorError.truncated
        default: break
        }
        guard case .array(let blocks)? = json["content"],
              let answer = blocks.first(where: { $0["type"]?.description == "text" })?["text"]?.description,
              let answerData = answer.data(using: .utf8) else {
            throw AdvisorError.badResponse("no text block")
        }
        let parsed = try JSONDecoder().decode(JSONValue.self, from: answerData)
        return Advisor.parse(parsed, settings: settings, options: options, model: json["model"]?.description ?? model)
    }
}
