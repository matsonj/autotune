import SwiftUI

struct ContentView: View {
    @State private var vm = TuningViewModel()
    @State private var showSettings = false

    var body: some View {
        NavigationStack {
            Form {
                Section("Camera") {
                    HStack {
                        TextField("Camera IP", text: $vm.host)
                            .keyboardType(.decimalPad)
                            .textInputAutocapitalization(.never)
                        Button(vm.cameraName == nil ? "Connect" : "Reconnect") { Task { await vm.connect() } }
                            .disabled(vm.isBusy)
                    }
                    if let name = vm.cameraName { Label(name, systemImage: "camera") }
                    ForEach(vm.displayedSettings, id: \.key) { s in
                        LabeledContent(s.label, value: s.value.description)
                            .foregroundStyle(s.allowedValues == nil ? .secondary : .primary)
                    }
                }

                Section("Goal (optional)") {
                    TextField("e.g. freeze my dog running", text: $vm.goal)
                }

                Section {
                    Button {
                        Task { await vm.analyze() }
                    } label: {
                        Label("Get latest photo & suggest settings", systemImage: "sparkles")
                    }
                    .disabled(vm.isBusy || vm.cameraName == nil)
                }

                if let photo = vm.photo {
                    Section("Latest photo") {
                        Image(uiImage: photo).resizable().scaledToFit()
                    }
                }

                if let advice = vm.advice {
                    SuggestionsSection(advice: Binding(get: { advice }, set: { vm.advice = $0 })) {
                        Task { await vm.apply() }
                    }
                    .disabled(vm.isBusy)
                }

                if vm.isBusy || !vm.status.isEmpty {
                    Section {
                        HStack {
                            if vm.isBusy { ProgressView() }
                            Text(vm.status).font(.callout)
                        }
                    }
                }
                if let err = vm.errorMessage {
                    Section { Text(err).foregroundStyle(.red) }
                }
            }
            .navigationTitle("Canon Tuner")
            .toolbar {
                Button { showSettings = true } label: { Image(systemName: "gear") }
            }
            .sheet(isPresented: $showSettings) {
                SettingsView(provider: $vm.provider, openRouterKey: $vm.openRouterKey, anthropicKey: $vm.anthropicKey)
            }
        }
    }
}

struct SuggestionsSection: View {
    @Binding var advice: Advice
    var onApply: () -> Void

    var body: some View {
        Section("AI suggests (\(advice.model))") {
            Text(advice.assessment)
            if advice.suggestions.isEmpty {
                Text("No changes needed.").foregroundStyle(.secondary)
            }
            ForEach($advice.suggestions) { $s in
                Toggle(isOn: $s.selected) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("\(s.label): \(s.current.description) → \(s.value.description)").bold()
                        Text(s.reason).font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
            if !advice.notes.isEmpty {
                Text(advice.notes).font(.caption)
            }
            if !advice.suggestions.isEmpty {
                Button("Apply to camera", action: onApply)
                    .buttonStyle(.borderedProminent)
                    .disabled(!advice.suggestions.contains(where: \.selected))
            }
        }
    }
}

struct SettingsView: View {
    @Binding var provider: AIProvider
    @Binding var openRouterKey: String
    @Binding var anthropicKey: String
    @Environment(\.dismiss) private var dismiss
    @State private var draftOpenRouter = ""
    @State private var draftAnthropic = ""

    var body: some View {
        NavigationStack {
            Form {
                Section("AI service") {
                    Picker("Provider", selection: $provider) {
                        ForEach(AIProvider.allCases) { Text($0.rawValue).tag($0) }
                    }
                    .pickerStyle(.segmented)
                    Text(provider == .openRouter ? TunerConfig.openRouterModel : TunerConfig.anthropicModel)
                        .font(.caption).foregroundStyle(.secondary)
                }
                Section {
                    SecureField("OpenRouter API key", text: $draftOpenRouter)
                    SecureField("Anthropic API key (optional)", text: $draftAnthropic)
                } footer: {
                    Text("Stored in the iOS Keychain on this phone only.")
                }
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
            }
            .navigationTitle("Settings")
            .toolbar {
                Button("Save") {
                    openRouterKey = draftOpenRouter
                    anthropicKey = draftAnthropic
                    dismiss()
                }
            }
            .onAppear {
                draftOpenRouter = openRouterKey
                draftAnthropic = anthropicKey
            }
        }
    }
}
