import Foundation

/// GPT-6.3 Astra (default) or any other vision model through OpenRouter's
/// OpenAI-compatible chat completions API, with strict JSON-schema output.
struct OpenRouterClient: SettingsAdvisor {
    var apiKey: String
    var model = TunerConfig.openRouterModel
    var effort = TunerConfig.effort

    func suggest(settings: [String: CameraSetting], photo: Photo, goal: String?) async throws -> Advice {
        guard !apiKey.isEmpty else { throw AdvisorError.noAPIKey(.openRouter) }
        let options = Advisor.tunableOptions(settings)
        guard !options.isEmpty else { return Advisor.noOptionsAdvice }
        let text = try Advisor.contextText(settings: settings, options: options, photo: photo, goal: goal)
        let imageURL = "data:image/jpeg;base64," + Advisor.shrink(photo.jpeg).base64EncodedString()

        let body: [String: Any] = [
            "model": model,
            "messages": [
                ["role": "system", "content": Advisor.systemPrompt],
                ["role": "user", "content": [
                    ["type": "image_url", "image_url": ["url": imageURL]],
                    ["type": "text", "text": text],
                ]],
            ],
            "reasoning": ["effort": ["low", "medium", "high"].contains(effort) ? effort : "high"],
            "response_format": [
                "type": "json_schema",
                "json_schema": ["name": "camera_settings_advice", "strict": true, "schema": Advisor.schema(options)],
            ],
            // Only route to endpoints that honour response_format.
            "provider": ["require_parameters": true],
        ]

        var req = URLRequest(url: URL(string: TunerConfig.openRouterURL)!)
        req.httpMethod = "POST"
        req.timeoutInterval = 300
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.setValue("Bearer \(apiKey)", forHTTPHeaderField: "Authorization")
        req.setValue("Canon auto tuning", forHTTPHeaderField: "X-Title")
        req.httpBody = try JSONSerialization.data(withJSONObject: body)

        let (data, resp) = try await URLSession.shared.data(for: req)
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        let json = try JSONDecoder().decode(JSONValue.self, from: data)
        if code != 200 || json["error"] != nil {
            throw AdvisorError.http(code, json["error"]?["message"]?.description ?? String(decoding: data, as: UTF8.self))
        }
        guard case .array(let choices)? = json["choices"], let choice = choices.first,
              let message = choice["message"] else {
            throw AdvisorError.badResponse("no choices")
        }
        if choice["finish_reason"]?.description == "length" { throw AdvisorError.truncated }
        guard case .string(let content)? = message["content"], !content.isEmpty,
              let contentData = content.data(using: .utf8) else {
            if case .string(let r)? = message["refusal"] { throw AdvisorError.refused(r) }
            throw AdvisorError.badResponse("empty answer")
        }
        let parsed = try JSONDecoder().decode(JSONValue.self, from: contentData)
        return Advisor.parse(parsed, settings: settings, options: options, model: json["model"]?.description ?? model)
    }
}
