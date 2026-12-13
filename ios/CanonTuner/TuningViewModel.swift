import Foundation
import Observation
import UIKit

@MainActor
@Observable
final class TuningViewModel {
    // Persisted inputs
    var host: String = UserDefaults.standard.string(forKey: "cameraHost") ?? "192.168.1.2" {
        didSet { UserDefaults.standard.set(host, forKey: "cameraHost") }
    }
    var port: Int = TunerConfig.defaultPort
    var goal: String = ""
    var provider: AIProvider = AIProvider(rawValue: UserDefaults.standard.string(forKey: "provider") ?? "") ?? TunerConfig.defaultProvider {
        didSet { UserDefaults.standard.set(provider.rawValue, forKey: "provider") }
    }
    var openRouterKey: String = KeychainStore.load(KeychainStore.account(for: .openRouter)) {
        didSet { KeychainStore.save(openRouterKey, account: KeychainStore.account(for: .openRouter)) }
    }
    var anthropicKey: String = KeychainStore.load(KeychainStore.account(for: .anthropic)) {
        didSet { KeychainStore.save(anthropicKey, account: KeychainStore.account(for: .anthropic)) }
    }

    private var advisor: SettingsAdvisor {
        switch provider {
        case .openRouter: return OpenRouterClient(apiKey: openRouterKey)
        case .anthropic: return ClaudeClient(apiKey: anthropicKey)
        }
    }

    // State
    var cameraName: String?
    var settings: [String: CameraSetting] = [:]
    var photo: UIImage?
    var advice: Advice?
    var status: String = ""
    var errorMessage: String?
    var isBusy = false

    @ObservationIgnored private var camera: CCAPIClient?

    var displayedSettings: [CameraSetting] {
        (["shootingmodedial"] + TunerConfig.tunableSettings).compactMap { settings[$0] }
    }

    func connect() async {
        await run("Connecting ...") {
            let cam = CCAPIClient(host: self.host, port: self.port)
            try await cam.discover()
            let info = try await cam.deviceInfo()
            self.camera = cam
            self.cameraName = info["productname"]?.description ?? "Camera"
            self.settings = try await cam.settings()
        }
    }

    /// Pull latest photo + settings, ask the AI.
    func analyze() async {
        await run("Reading camera ...") {
            guard let cam = self.camera else { throw CCAPIError.unreachable("not connected") }
            self.settings = try await cam.settings()
            let shot = try await cam.latestPhoto()
            self.photo = UIImage(data: shot.jpeg)
            self.status = "Asking the AI (\(self.provider.rawValue)) ..."
            self.advice = try await self.advisor.suggest(settings: self.settings, photo: shot, goal: self.goal)
        }
    }

    /// Send the selected suggestions to the camera, in order, and read each one back.
    func apply() async {
        await run("Applying ...") {
            guard let cam = self.camera, let advice = self.advice else { return }
            var results: [String] = []
            for s in advice.suggestions where s.selected {
                do {
                    try await cam.setSetting(s.setting, s.value)
                    let now = try await cam.getSetting(s.setting)
                    results.append("\(s.label): \(now)\(now.description == s.value.description ? "" : " (camera differs)")")
                } catch {
                    results.append("\(s.label): failed, \(error.localizedDescription)")
                }
            }
            self.settings = try await cam.settings()
            self.advice = nil
            self.status = results.joined(separator: "\n")
        }
    }

    private func run(_ message: String, _ work: @escaping () async throws -> Void) async {
        isBusy = true
        errorMessage = nil
        status = message
        defer { isBusy = false }
        do {
            try await work()
            if status == message { status = "" }
        } catch {
            errorMessage = error.localizedDescription
            status = ""
        }
    }
}
