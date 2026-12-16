import AVFoundation
import GaryKit
import SwiftUI

/// One Settings page. The gary serve pages wait for the config (kept copy first); the app's own
/// pages (Appearance, Voice, Notifications, Connection, About) work without it.
struct SettingsPageView: View {
    let page: SettingsPage
    @Environment(AppModel.self) private var app

    var body: some View {
        Form {
            if page.needsConfig {
                notes
            }
            content
        }
        .scrollContentBackground(.hidden)
        .scrollDismissesKeyboard(.interactively)
        .garyScreen(guarded: true)
        .navigationTitle(page.title)
        .navigationBarTitleDisplayMode(.inline)
        .task {
            if page.needsConfig { await app.loadConfig() }
            if page == .general || page == .auto || page == .agents || page == .tools { await app.loadModels() }
        }
        .refreshable { if page.needsConfig { await app.loadConfig() } }
    }

    /// Why a change was refused, and what waits for gary serve to restart.
    @ViewBuilder
    private var notes: some View {
        if let problem = app.configProblem {
            Section {
                NoteRow(icon: "exclamationmark.triangle", text: problem, error: true)
                    .onTapGesture { app.configProblem = nil }
                    .accessibilityIdentifier("settings-problem")
            }
            .listRowBackground(Palette.error.opacity(0.08))
        }
        if let restart = app.config?.restart, !restart.isEmpty {
            Section {
                NoteRow(icon: "arrow.clockwise", text: "Waits for gary serve to restart: \(restart.joined(separator: ", "))")
            }
            .listRowBackground(Palette.orange.opacity(0.08))
        }
    }

    @ViewBuilder
    private var content: some View {
        if page.needsConfig, app.config == nil {
            Section {
                if app.configProblem == nil {
                    HStack(spacing: 8) {
                        ProgressView().tint(Palette.orange)
                        Text("Reading gary serve's settings…").font(Typeface.small).foregroundStyle(Palette.muted)
                    }
                }
                Button("Try again") { Task { await app.loadConfig() } }
            }
            .listRowBackground(Palette.hi.opacity(0.05))
        } else {
            switch page {
            case .general: GeneralPage(config: app.config!)
            case .auto: AutoPage(config: app.config!)
            case .features: FeaturesPage(config: app.config!)
            case .agents: AgentsPage(config: app.config!)
            case .providers: ProvidersPage(config: app.config!)
            case .memory: MemorySettingsPage(config: app.config!)
            case .learning: LearningSettingsPage(config: app.config!)
            case .tools: ToolsPage(config: app.config!)
            case .channels: ChannelsPage(config: app.config!)
            case .appearance: AppearancePage()
            case .voice: VoicePage()
            case .notifications: NotificationsPage()
            case .connection: ConnectionPage()
            case .about: AboutPage()
            }
        }
    }
}

// --- shared rows -------------------------------------------------------------------------------

/// "X is off — turn it on": what a page shows instead of dead controls.
struct OffBar: View {
    let name: String
    let what: String
    let turnOn: () -> Void

    var body: some View {
        Section {
            VStack(alignment: .leading, spacing: 10) {
                Text("\(name) is off").font(Typeface.headline)
                Text(what).font(Typeface.small).foregroundStyle(Palette.muted)
                Button("Turn it on", action: turnOn)
                    .buttonStyle(GaryButtonStyle(kind: .orange))
                    .accessibilityIdentifier("off-bar-on")
            }
            .padding(.vertical, 4)
        }
        .listRowBackground(Palette.orange.opacity(0.1))
    }
}

/// A switch with a name and a line under it.
struct SettingToggle: View {
    let title: String
    var hint: String? = nil
    let on: Bool
    var disabled = false
    let change: (Bool) -> Void

    var body: some View {
        Toggle(isOn: Binding(get: { on }, set: { change($0) })) {
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(Typeface.callout)
                if let hint { Text(hint).font(Typeface.small).foregroundStyle(Palette.muted) }
            }
        }
        .tint(Palette.orange)
        .disabled(disabled)
    }
}

/// A write-only secret: set or not set, a field to give a new one, and Remove.
struct SecretRow: View {
    let name: String
    let label: String
    let set: Bool
    @Environment(AppModel.self) private var app
    @State private var editing = false
    @State private var value = ""
    @State private var saving = false
    @State private var removing = false

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                VStack(alignment: .leading, spacing: 2) {
                    Text(label).font(Typeface.callout)
                    Text(set ? "set" : "not set")
                        .font(Typeface.chip)
                        .foregroundStyle(set ? Palette.ok : Palette.dim)
                }
                Spacer()
                if !editing {
                    Button(set ? "Replace" : "Set") { editing = true }
                        .buttonStyle(.borderless)
                    if set {
                        Button("Remove", role: .destructive) { removing = true }
                            .buttonStyle(.borderless)
                    }
                }
            }
            if editing {
                SecureField(set ? "A new value" : "Paste it here", text: $value)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .font(Typeface.mono(14, relativeTo: .body))
                    .accessibilityLabel(label)
                HStack {
                    Button("Cancel") {
                        editing = false
                        value = ""
                    }
                    .buttonStyle(.borderless)
                    Spacer()
                    Button {
                        Task { await save() }
                    } label: {
                        if saving { ProgressView().tint(Palette.orange) } else { Text("Save") }
                    }
                    .buttonStyle(.borderless)
                    .disabled(value.trimmingCharacters(in: .whitespaces).isEmpty || saving)
                }
            }
        }
        .confirmationDialog("Remove \(label)?", isPresented: $removing, titleVisibility: .visible) {
            Button("Remove", role: .destructive) { Task { await app.setSecret(name, value: nil) } }
        } message: {
            Text("It is deleted from gary serve's .env.")
        }
        .accessibilityIdentifier("secret-\(name)")
    }

    private func save() async {
        saving = true
        defer { saving = false }
        if await app.setSecret(name, value: value.trimmingCharacters(in: .whitespacesAndNewlines)) {
            value = ""
            editing = false
        }
    }
}

/// Pick a model as provider/model, or (with `allowDefault`) none: the default.
struct ModelChoice: View {
    let title: String
    let selection: String?
    var allowDefault: String? = nil
    let pick: (String?) -> Void
    @Environment(AppModel.self) private var app

    var body: some View {
        Picker(selection: Binding(get: { selection ?? "" }, set: { pick($0.isEmpty ? nil : $0) })) {
            if let allowDefault { Text(allowDefault).tag("") }
            ForEach(options, id: \.self) { spec in
                Text(modelLabel(spec)).tag(spec)
            }
        } label: {
            Text(title).font(Typeface.callout)
        }
        .pickerStyle(.navigationLink)
        if app.models == nil, let problem = app.modelsProblem {
            Text("Could not read the models: \(problem)").font(Typeface.small).foregroundStyle(Palette.error)
        }
    }

    private var options: [String] {
        var list = app.models?.all ?? []
        if let selection, !selection.isEmpty, !list.contains(selection) { list.insert(selection, at: 0) }
        return list
    }
}

/// Settings > Voice's model (API 29): Automatic ("") first, "Same as the chat" ("chat") second,
/// then the providers' models, each saved as Gary takes it.
struct VoiceModelSetting: View {
    let voice: VoiceSettings
    let pick: (String) -> Void
    @Environment(AppModel.self) private var app

    var body: some View {
        Picker(selection: Binding(get: { voice.model }, set: { pick($0) })) {
            ForEach(voiceModelChoices(fast: nil), id: \.value) { choice in
                Text(choice.label).tag(choice.value)
            }
            ForEach(options, id: \.self) { spec in
                Text(modelLabel(spec)).tag(spec)
            }
        } label: {
            Text("Model").font(Typeface.callout)
        }
        .pickerStyle(.navigationLink)
        .accessibilityIdentifier("voice-model-setting")
        if app.models == nil, let problem = app.modelsProblem {
            Text("Could not read the models: \(problem)").font(Typeface.small).foregroundStyle(Palette.error)
        }
    }

    private var options: [String] {
        var list = app.models?.all ?? []
        let chosen = voice.model
        if !chosen.isEmpty, chosen != voiceSameAsChat, !list.contains(chosen) { list.insert(chosen, at: 0) }
        return list
    }
}

/// A one-line text setting with its own Save (bank, dream model, allowed ids).
struct TextSetting: View {
    let title: String
    var hint: String? = nil
    var placeholder = ""
    let value: String
    var mono = true
    let save: (String) -> Void
    @State private var text = ""
    @FocusState private var focused: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title).font(Typeface.callout)
            HStack {
                TextField(placeholder, text: $text)
                    .font(mono ? Typeface.mono(14, relativeTo: .body) : Typeface.callout)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .focused($focused)
                    .submitLabel(.done)
                    .onSubmit(commit)
                if text != value {
                    Button("Save", action: commit).buttonStyle(.borderless)
                }
            }
            if let hint { Text(hint).font(Typeface.small).foregroundStyle(Palette.muted) }
        }
        .onAppear { text = value }
        .onChange(of: value) { _, now in text = now }
    }

    private func commit() {
        focused = false
        if text != value { save(text.trimmingCharacters(in: .whitespaces)) }
    }
}

/// The faint ground of a settings row (a computed value: it follows the theme).
private var dim: Color { Palette.hi.opacity(0.05) }

// --- Gary --------------------------------------------------------------------------------------

struct GeneralPage: View {
    let config: ConfigState
    @Environment(AppModel.self) private var app

    var body: some View {
        Section {
            if app.canAuto, let auto = config.auto {
                DefaultModelChoice(config: config, auto: auto)
            } else {
                ModelChoice(title: "Default model", selection: config.model) { model in
                    if let model { Task { await app.changeConfig(["model": .string(model)]) } }
                }
            }
            Picker(selection: Binding(
                get: { config.effort ?? "" },
                set: { value in Task { await app.changeConfig(["effort": value.isEmpty ? .null : .string(value)]) } }
            )) {
                Text("Default").tag("")
                ForEach(config.efforts.isEmpty ? app.models?.efforts ?? [] : config.efforts, id: \.self) {
                    Text($0.capitalized).tag($0)
                }
            } label: {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Default effort").font(Typeface.callout)
                    Text("How hard the model thinks first.").font(Typeface.small).foregroundStyle(Palette.muted)
                }
            }
        } header: {
            Text("New chats")
        } footer: {
            Text("What a new chat starts with. A chat can change its own model and effort from the chip at the top.")
        }
        .listRowBackground(dim)
        .disabled(app.savingConfig)

        if let fallback = config.fallback {
            Section {
                ForEach(Array(fallback.enumerated()), id: \.offset) { index, spec in
                    HStack {
                        Text("\(index + 1)").font(Typeface.chip).foregroundStyle(Palette.dim)
                        Text(modelLabel(spec)).font(Typeface.callout)
                        Spacer()
                        Text(spec).font(Typeface.chip).foregroundStyle(Palette.dim).lineLimit(1)
                    }
                }
                .onDelete { offsets in
                    var list = fallback
                    list.remove(atOffsets: offsets)
                    save(list)
                }
                .onMove { from, to in
                    var list = fallback
                    list.move(fromOffsets: from, toOffset: to)
                    save(list)
                }
                Menu {
                    ForEach((app.models?.all ?? []).filter { !fallback.contains($0) && $0 != config.model }, id: \.self) { spec in
                        Button(modelLabel(spec)) { save(fallback + [spec]) }
                    }
                } label: {
                    Label("Add a fallback model", systemImage: "plus")
                }
                .accessibilityIdentifier("fallback-add")
            } header: {
                Text("Fallback models")
            } footer: {
                Text(fallback.isEmpty
                    ? "None: when the model stays down, the turn fails."
                    : "Used in order when the model stays down. Swipe to remove, hold and drag to reorder.")
            }
            .listRowBackground(dim)
        }
    }

    private func save(_ list: [String]) {
        Task { await app.changeConfig(["fallback": .array(list.map { .string($0) })]) }
    }
}

/// Settings > General's default model with "Auto" first (API 34): picking Auto makes new chats
/// start in Auto (`[auto] default`), picking a model makes them start on it.
struct DefaultModelChoice: View {
    let config: ConfigState
    let auto: AutoConfig
    @Environment(AppModel.self) private var app

    private var usable: Bool { auto.resolved?.hasFast ?? false }

    var body: some View {
        Picker(selection: Binding(get: { auto.isDefault ? autoModelWord : config.model }, set: { choose($0) })) {
            if usable || auto.isDefault { Text("Auto").tag(autoModelWord) }
            ForEach(options, id: \.self) { spec in
                Text(modelLabel(spec)).tag(spec)
            }
        } label: {
            VStack(alignment: .leading, spacing: 2) {
                Text("Default model").font(Typeface.callout)
                if auto.isDefault {
                    Text(auto.resolved?.line ?? "").font(Typeface.small).foregroundStyle(Palette.muted)
                }
            }
        }
        .pickerStyle(.navigationLink)
        .accessibilityIdentifier("default-model")
        if app.models == nil, let problem = app.modelsProblem {
            Text("Could not read the models: \(problem)").font(Typeface.small).foregroundStyle(Palette.error)
        }
    }

    private var options: [String] {
        var list = app.models?.all ?? []
        if !list.contains(config.model) { list.insert(config.model, at: 0) }
        return list
    }

    private func choose(_ value: String) {
        if value == autoModelWord {
            Task { await app.changeConfig(["auto": .object(["default": .bool(true)])]) }
        } else {
            Task {
                await app.changeConfig(["model": .string(value), "auto": .object(["default": .bool(false)])])
            }
        }
    }
}

/// Settings > Auto (API 34): the fast and the smart model and their efforts, and whether new chats
/// start in Auto. What the text says is only what docs/evals.md measured (`autoSettingsText`).
struct AutoPage: View {
    let config: ConfigState
    @Environment(AppModel.self) private var app

    private var auto: AutoConfig? { config.auto }
    private var resolved: AutoSetup? { auto?.resolved ?? app.models?.auto }
    private var efforts: [String] { config.efforts.isEmpty ? app.models?.efforts ?? [] : config.efforts }

    var body: some View {
        if let auto {
            Section {
                Text(autoSettingsText)
                    .font(Typeface.small)
                    .foregroundStyle(Palette.muted)
                    .accessibilityIdentifier("auto-text")
            } header: {
                Text("What Auto is")
            }
            .listRowBackground(dim)
            fastSection(auto)
            smartSection(auto)
            startSection(auto)
        }
    }

    private func fastSection(_ auto: AutoConfig) -> some View {
        let effort = resolved?.fastEffort ?? ""
        return Section {
            modelRow(
                "Model", key: "fast", value: auto.fast, automatic: "Automatic" + named(resolved?.fast),
                id: "auto-fast")
            effortRow(
                "Effort", key: "fast_effort", value: auto.fastEffort,
                automatic: "Automatic (" + (effort.isEmpty ? "low" : effort) + ")", id: "auto-fast-effort")
        } header: {
            Text("Fast model")
        } footer: {
            Text(resolved?.hasFast == false
                ? autoNeedsFast
                : "It answers each message, or hands it over. Automatic is the fast model of the smart model's provider.")
        }
        .listRowBackground(dim)
    }

    private func smartSection(_ auto: AutoConfig) -> some View {
        Section {
            modelRow(
                "Model", key: "smart", value: auto.smart, automatic: "Default model" + named(config.model),
                id: "auto-smart")
            effortRow(
                "Effort", key: "smart_effort", value: auto.smartEffort, automatic: "Same as the chat",
                id: "auto-smart-effort")
        } header: {
            Text("Smart model")
        } footer: {
            Text("It gets the whole conversation when the fast model hands over, and its answer is the answer.")
        }
        .listRowBackground(dim)
    }

    private func startSection(_ auto: AutoConfig) -> some View {
        let blocked = resolved?.hasFast == false && !auto.isDefault
        return Section {
            SettingToggle(
                title: "New chats start in Auto",
                hint: "Fixed models stay as they are. A chat can pick its own from the chip at the top.",
                on: auto.isDefault, disabled: blocked
            ) { on in
                Task { await app.changeConfig(["auto": .object(["default": .bool(on)])]) }
            }
            .accessibilityIdentifier("auto-default")
        }
        .listRowBackground(dim)
        .disabled(app.savingConfig)
    }

    private func named(_ spec: String?) -> String {
        guard let spec, !spec.isEmpty else { return "" }
        return " (" + modelLabel(spec) + ")"
    }

    /// A model setting: "" is automatic, else a model as provider/model.
    private func modelRow(_ title: String, key: String, value: String, automatic: String, id: String) -> some View {
        var list = app.models?.all ?? []
        if !value.isEmpty, !list.contains(value) { list.insert(value, at: 0) }
        return Picker(selection: Binding(get: { value }, set: { save(key, $0) })) {
            Text(automatic).tag("")
            ForEach(list, id: \.self) { spec in
                Text(modelLabel(spec)).tag(spec)
            }
        } label: {
            Text(title).font(Typeface.callout)
        }
        .pickerStyle(.navigationLink)
        .accessibilityIdentifier(id)
    }

    private func effortRow(_ title: String, key: String, value: String, automatic: String, id: String) -> some View {
        Picker(selection: Binding(get: { value }, set: { save(key, $0) })) {
            Text(automatic).tag("")
            ForEach(efforts, id: \.self) { effort in
                Text(effort.capitalized).tag(effort)
            }
        } label: {
            Text(title).font(Typeface.callout)
        }
        .pickerStyle(.navigationLink)
        .accessibilityIdentifier(id)
    }

    private func save(_ key: String, _ value: String) {
        Task { await app.changeConfig(["auto": .object([key: value.isEmpty ? .null : .string(value)])]) }
    }
}

struct FeaturesPage: View {
    let config: ConfigState
    @Environment(AppModel.self) private var app

    var body: some View {
        Section {
            ForEach(features) { feature in
                if let on = feature.read(config) {
                    row(feature, on: on)
                }
            }
        } footer: {
            Text("Every part of Gary that can be switched on and off. Changes are saved in gary serve's config.toml.")
        }
        .listRowBackground(dim)
    }

    private func row(_ feature: Feature, on: Bool) -> some View {
        let blocked = blockedBy(feature, config)
        return VStack(alignment: .leading, spacing: 6) {
            SettingToggle(
                title: feature.name,
                hint: blocked.map { "Needs \($0.name)." } ?? feature.description,
                on: on && blocked == nil,
                disabled: blocked != nil || app.savingConfig
            ) { value in
                Task { await app.changeConfig(feature.patch(value)) }
            }
            HStack(spacing: 10) {
                if let when = feature.whenItApplies, blocked == nil {
                    Text(when).font(Typeface.chip).foregroundStyle(Palette.dim)
                }
                Spacer()
                if let section = feature.section {
                    NavigationLink(value: AppPage.setting(section)) {
                        Text("Settings").font(Typeface.chip).foregroundStyle(Palette.orange)
                    }
                    .fixedSize()
                }
            }
        }
        .accessibilityIdentifier("feature-\(feature.id)")
    }
}

private let swatches = ["#8f78f0", "#6cb6ff", "#5bd68a", "#e0c341", "#ff7a66", "#d96bd1", "#4fd1c5", "#b8a99a"]

struct AgentsPage: View {
    let config: ConfigState
    @Environment(AppModel.self) private var app
    @State private var editing: AgentEdit?
    @State private var removing: ConfigState.AgentConfig?

    var body: some View {
        Section {
            ForEach(config.agents ?? []) { agent in
                Button {
                    editing = AgentEdit(agent: agent)
                } label: {
                    HStack(spacing: 12) {
                        Circle().fill(Color(hexString: agent.colour) ?? Palette.orange).frame(width: 12, height: 12)
                        VStack(alignment: .leading, spacing: 2) {
                            HStack(spacing: 6) {
                                Text(agent.name).font(Typeface.callout)
                                Text(agent.id).font(Typeface.chip).foregroundStyle(Palette.dim)
                            }
                            Text(line(agent)).font(Typeface.small).foregroundStyle(Palette.muted).lineLimit(2)
                        }
                        Spacer()
                        Image(systemName: "pencil").font(.system(size: 13)).foregroundStyle(Palette.dim)
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .swipeActions {
                    if agent.id != "gary" {
                        Button(role: .destructive) { removing = agent } label: { Label("Remove", systemImage: "trash") }
                    }
                }
                .accessibilityIdentifier("agent-\(agent.id)")
            }
            Button {
                editing = AgentEdit(agent: nil)
            } label: {
                Label("Add an agent", systemImage: "plus")
            }
            .accessibilityIdentifier("agent-add")
        } footer: {
            Text("Several agents in one Gary, each with its own name, colour, model, instructions and memory bank. Pick one for a new chat from the chip at the top of the chat.")
        }
        .listRowBackground(dim)
        .sheet(item: $editing) { edit in
            AgentForm(edit: edit, config: config)
        }
        .confirmationDialog(
            "Remove \(removing?.name ?? "")?", isPresented: Binding(get: { removing != nil }, set: { if !$0 { removing = nil } }),
            titleVisibility: .visible, presenting: removing
        ) { agent in
            Button("Remove \(agent.name)", role: .destructive) {
                Task { await app.changeConfig(["agents": .object([agent.id: .null])]) }
            }
        } message: { _ in
            Text("Its sessions stay.")
        }
    }

    private func line(_ agent: ConfigState.AgentConfig) -> String {
        var parts = [agent.model.map(modelLabel) ?? "\(modelLabel(config.model)) (default)"]
        // its new chats start in Auto (its own setting, else the one for new chats)
        if app.canAuto, agent.auto ?? config.auto?.isDefault ?? false { parts[0] = "Auto" }
        if let effort = agent.effort { parts.append(effort) }
        if let bank = agent.bank, bank != config.memory?.bank { parts.append("bank \(bank)") }
        if !agent.promptText.isEmpty { parts.append("own instructions") }
        return parts.joined(separator: " · ")
    }
}

struct AgentEdit: Identifiable {
    let agent: ConfigState.AgentConfig?
    var id: String { agent?.id ?? "+new" }
}

/// Add or edit an agent. Gary's own name, colour and model stay as they are (the defaults).
struct AgentForm: View {
    let edit: AgentEdit
    let config: ConfigState
    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss
    @State private var name = ""
    @State private var colour = swatches[0]
    @State private var model: String?
    @State private var effort: String?
    @State private var auto: Bool?
    @State private var bank = ""
    @State private var prompt = ""
    @State private var saving = false

    private var gary: Bool { edit.agent?.id == "gary" }
    private var id: String { edit.agent?.id ?? agentSlug(name) }
    private var taken: Bool { edit.agent == nil && (config.agents ?? []).contains { $0.id == id } }
    private var valid: Bool { gary || (!name.trimmingCharacters(in: .whitespaces).isEmpty && isAgentID(id) && !taken) }

    var body: some View {
        NavigationStack {
            Form {
                if let problem = app.configProblem {
                    NoteRow(icon: "exclamationmark.triangle", text: problem, error: true)
                        .listRowBackground(Palette.error.opacity(0.08))
                }
                if !gary {
                    Section {
                        TextField("Name", text: $name)
                            .font(Typeface.callout)
                            .accessibilityIdentifier("agent-name")
                        swatchRow
                    } header: {
                        Text("Agent")
                    } footer: {
                        Text(edit.agent != nil ? "id \(id)" : id.isEmpty ? "Shown in chats and on Home." : "id \(id)\(taken ? " is taken" : "")")
                    }
                    .listRowBackground(dim)
                    Section("Model") {
                        ModelChoice(title: "Model", selection: model, allowDefault: "The default, \(modelLabel(config.model))") { model = $0 }
                        Picker("Effort", selection: Binding(get: { effort ?? "" }, set: { effort = $0.isEmpty ? nil : $0 })) {
                            Text("Default").tag("")
                            ForEach(config.efforts, id: \.self) { Text($0.capitalized).tag($0) }
                        }
                    }
                    .listRowBackground(dim)
                }
                if app.canAuto, let setup = config.auto {
                    AgentAutoSection(auto: $auto, follows: setup.isDefault)
                }
                Section {
                    TextField(config.memory?.bank ?? "gary", text: $bank)
                        .font(Typeface.mono(14, relativeTo: .body))
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                } header: {
                    Text("Memory bank")
                } footer: {
                    Text("Empty shares Gary's bank. Letters, digits, - and _.")
                }
                .listRowBackground(dim)
                Section {
                    TextEditor(text: $prompt)
                        .font(Typeface.callout)
                        .frame(minHeight: 140)
                        .scrollContentBackground(.hidden)
                } header: {
                    Text("Instructions")
                } footer: {
                    Text("Added to the system prompt of this agent's chats.")
                }
                .listRowBackground(dim)
            }
            .scrollContentBackground(.hidden)
            .garyScreen(guarded: true)
            .navigationTitle(edit.agent.map { "Edit \($0.name)" } ?? "A new agent")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") { Task { await save() } }
                        .disabled(!valid || saving)
                        .accessibilityIdentifier("agent-save")
                }
            }
        }
        .onAppear {
            app.configProblem = nil
            guard let agent = edit.agent else { return }
            name = agent.name
            colour = agent.colour
            model = agent.model
            effort = agent.effort
            auto = agent.auto
            bank = agent.bank ?? ""
            prompt = agent.promptText
        }
    }

    private var swatchRow: some View {
        HStack(spacing: 10) {
            ForEach(swatches, id: \.self) { swatch in
                Button {
                    colour = swatch
                } label: {
                    Circle()
                        .fill(Color(hexString: swatch) ?? Palette.orange)
                        .frame(width: 26, height: 26)
                        .overlay(Circle().strokeBorder(Palette.hi, lineWidth: swatch == colour.lowercased() ? 2 : 0))
                }
                .buttonStyle(.plain)
                .accessibilityLabel(swatch)
                .accessibilityAddTraits(swatch == colour.lowercased() ? .isSelected : [])
            }
            ColorPicker("Any colour", selection: Binding(
                get: { Color(hexString: colour) ?? Palette.orange },
                set: { colour = hexString($0) ?? colour }
            ), supportsOpacity: false)
            .labelsHidden()
        }
    }

    private func save() async {
        saving = true
        defer { saving = false }
        let bankValue: JSONValue = bank.trimmingCharacters(in: .whitespaces).isEmpty ? .null : .string(bank.trimmingCharacters(in: .whitespaces))
        var fields: [String: JSONValue] = ["bank": bankValue, "prompt_text": .string(prompt)]
        if !gary {
            fields["name"] = .string(name.trimmingCharacters(in: .whitespaces))
            fields["colour"] = .string(colour.lowercased())
            fields["model"] = model.map { .string($0) } ?? .null
            fields["effort"] = effort.map { .string($0) } ?? .null
        }
        if app.canAuto { fields["auto"] = auto.map { .bool($0) } ?? .null }
        if await app.changeConfig(["agents": .object([id: .object(fields)])]) { dismiss() }
    }
}

/// Whether an agent's new chats start in Auto: follow the setting for new chats, or on, or off.
struct AgentAutoSection: View {
    @Binding var auto: Bool?
    let follows: Bool

    private var followText: String {
        let now = follows ? "Auto" : "a model"
        return "Follow the setting (\(now))"
    }

    private var choice: Binding<String> {
        Binding(
            get: { auto.map { $0 ? "on" : "off" } ?? "follow" },
            set: { auto = $0 == "follow" ? nil : $0 == "on" }
        )
    }

    var body: some View {
        Section {
            Picker("New chats", selection: choice) {
                Text(followText).tag("follow")
                Text("Start in Auto").tag("on")
                Text("Start on a model").tag("off")
            }
            // a pushed list, as Model above: a menu picker's row does not carry the identifier
            .pickerStyle(.navigationLink)
            .accessibilityIdentifier("agent-auto")
        } header: {
            Text("Auto")
        } footer: {
            Text("Auto lets a fast model answer and hand hard messages to a smart one.")
        }
        .listRowBackground(dim)
    }
}

/// "#rrggbb" of a colour the colour picker gave.
func hexString(_ colour: Color) -> String? {
    let resolved = colour.resolve(in: EnvironmentValues())
    let channel = { (value: Float) in String(format: "%02x", Int((min(max(value, 0), 1) * 255).rounded())) }
    return "#" + channel(resolved.red) + channel(resolved.green) + channel(resolved.blue)
}

struct ProvidersPage: View {
    let config: ConfigState
    @Environment(AppModel.self) private var app
    @State private var asking = false

    var body: some View {
        Section {
            if let providers = config.providers {
                let on = providers.subscription != nil
                SettingToggle(title: "Use your Claude plan", hint: hint(providers), on: on || asking, disabled: app.savingConfig) { value in
                    if value { asking = true } else { Task { await set(false) } }
                }
                .accessibilityIdentifier("subscription-switch")
                if asking && !on {
                    VStack(alignment: .leading, spacing: 10) {
                        Text("Gary passes your Claude Code login on as if it came from Claude Code. Anthropic does not allow that, and it is your account at stake.")
                            .font(Typeface.small)
                        HStack {
                            Button("Turn on anyway") { Task { await set(true) } }
                                .buttonStyle(GaryButtonStyle(kind: .orange))
                                .accessibilityIdentifier("subscription-confirm")
                            Button("Cancel") { asking = false }
                                .buttonStyle(GaryButtonStyle(kind: .quiet))
                        }
                    }
                    .padding(.vertical, 4)
                }
                if !app.plan.isEmpty {
                    PlanCard(windows: app.plan)
                        .listRowInsets(EdgeInsets(top: 6, leading: 0, bottom: 6, trailing: 0))
                        .listRowBackground(Color.clear)
                }
            } else {
                Text("Update Gary on the server to manage the subscription here.").font(Typeface.small).foregroundStyle(Palette.muted)
            }
        } header: {
            Text("Claude plan")
        }
        .listRowBackground(dim)

        Section {
            ForEach(providerKeys.indices, id: \.self) { index in
                let key = providerKeys[index]
                SecretRow(name: key.name, label: key.label, set: config.secrets[key.name] == true)
            }
        } header: {
            Text("API keys")
        } footer: {
            Text("Kept in the .env file of Gary's home, which only its owner can read. Gary never sends a key back, so this page only knows whether one is set.")
        }
        .listRowBackground(dim)

        if let list = config.providers?.list, !list.isEmpty {
            Section("Providers in use") {
                ForEach(list) { provider in
                    HStack {
                        Text(provider.name).font(Typeface.mono(14, relativeTo: .body))
                        Text(provider.type).font(Typeface.chip).foregroundStyle(Palette.dim)
                        Spacer()
                        Chip(text: provider.access, tone: provider.access == "none" ? .error : provider.access == "subscription" ? .running : .ok)
                    }
                }
            }
            .listRowBackground(dim)
        }
    }

    private func hint(_ providers: ConfigState.Providers) -> String {
        let on = providers.subscription != nil
        if on && providers.claudeCodeLogin {
            return "On. Models under \"\(providers.subscription!)\" run on your Claude plan, signed in as Claude Code on the server."
        }
        if on { return "On, but Claude Code is not signed in on the machine Gary runs on. Run claude there and log in." }
        if providers.claudeCodeLogin { return "Run Claude on your Claude plan with the Claude Code login on the server, instead of an API key." }
        return "Runs Claude on your Claude plan. Needs Claude Code signed in on the machine Gary runs on."
    }

    private func set(_ on: Bool) async {
        await app.changeConfig(["claude_subscription": .bool(on)])
        asking = false
        // the providers' models changed
        await app.loadModels(force: true)
    }
}

// --- Capabilities ------------------------------------------------------------------------------

struct MemorySettingsPage: View {
    let config: ConfigState
    @Environment(AppModel.self) private var app

    var body: some View {
        if let memory = config.memory {
            if !memory.enabled {
                OffBar(name: "Memory", what: "Turn it on to recall and save. Nothing in the bank was deleted.") {
                    Task { await app.changeConfig(["memory": .object(["enabled": .bool(true)])]) }
                }
                if memory.running {
                    Section { Chip(text: "still running until gary serve restarts", tone: .running) }
                        .listRowBackground(dim)
                }
            } else {
                Section {
                    HStack {
                        Text("Status").font(Typeface.callout)
                        Spacer()
                        Chip(
                            text: memory.running ? "on, bank \(memory.bank)" : "on in the config, not running",
                            tone: memory.running ? .ok : .running)
                    }
                    SettingToggle(title: "Memory", on: memory.enabled, disabled: app.savingConfig) { on in
                        Task { await app.changeConfig(["memory": .object(["enabled": .bool(on)])]) }
                    }
                    SettingToggle(
                        title: "Save every turn", hint: "Each finished turn goes into memory by itself.",
                        on: memory.autoRetain ?? false, disabled: app.savingConfig
                    ) { on in
                        Task { await app.changeConfig(["memory": .object(["auto_retain": .bool(on)])]) }
                    }
                    TextSetting(title: "Bank", hint: "Letters, digits, - and _.", value: memory.bank) { bank in
                        guard !bank.isEmpty else { return }
                        Task { await app.changeConfig(["memory": .object(["bank": .string(bank)])]) }
                    }
                } footer: {
                    Text("Gary recalls before it answers and keeps what was said. Changes here take effect when gary serve restarts. Turning memory off deletes nothing.")
                }
                .listRowBackground(dim)
                Section {
                    Button { app.show(.memory) } label: { Label("Open Memory", systemImage: "circle.hexagongrid") }
                }
                .listRowBackground(dim)
            }
        }
    }
}

struct LearningSettingsPage: View {
    let config: ConfigState
    @Environment(AppModel.self) private var app

    var body: some View {
        if let learning = config.learning {
            if !learning.live && !learning.dream {
                OffBar(name: "Learning", what: "Nothing is learned from corrections, and there is no nightly dream.") {
                    Task { await app.changeConfig(["learning": .object(["live": .bool(true), "dream": .bool(true)])]) }
                }
            }
            Section {
                SettingToggle(title: "Learn from corrections", hint: "Keeps the rule when you correct Gary.", on: learning.live, disabled: app.savingConfig) { on in
                    Task { await app.changeConfig(["learning": .object(["live": .bool(on)])]) }
                }
                SettingToggle(
                    title: "Dream every night", hint: "Looks over the day's sessions and tidies lessons, skills and memory.",
                    on: learning.dream, disabled: app.savingConfig
                ) { on in
                    Task { await app.changeConfig(["learning": .object(["dream": .bool(on)])]) }
                }
                if learning.dream {
                    DatePicker(
                        selection: Binding(get: { clock(learning.dreamAt) }, set: { date in
                            let at = clockText(date)
                            if at != learning.dreamAt { Task { await app.changeConfig(["learning": .object(["dream_at": .string(at)])]) } }
                        }),
                        displayedComponents: .hourAndMinute
                    ) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text("Dream at").font(Typeface.callout)
                            Text("Local time on the machine Gary runs on.").font(Typeface.small).foregroundStyle(Palette.muted)
                        }
                    }
                    TextSetting(
                        title: "Dream model", hint: "provider/model. Empty: each agent's own model.",
                        placeholder: "the agent's own", value: learning.dreamModel ?? ""
                    ) { model in
                        Task { await app.changeConfig(["learning": .object(["dream_model": model.isEmpty ? .null : .string(model)])]) }
                    }
                }
            } footer: {
                Text("What Gary learns goes into the log on the Learning page, where you can change or undo it. Nothing is announced.")
            }
            .listRowBackground(dim)
            Section {
                Button { app.show(.learning) } label: { Label("Open Learning", systemImage: "graduationcap") }
            }
            .listRowBackground(dim)
        } else {
            Section { Text("This Gary is too old to learn. Update Gary and restart gary serve.").font(Typeface.small) }
                .listRowBackground(dim)
        }
    }

    private func clock(_ text: String) -> Date {
        let parts = text.split(separator: ":").compactMap { Int($0) }
        return Calendar.current.date(bySettingHour: parts.first ?? 3, minute: parts.count > 1 ? parts[1] : 30, second: 0, of: Date()) ?? Date()
    }

    private func clockText(_ date: Date) -> String {
        let parts = Calendar.current.dateComponents([.hour, .minute], from: date)
        return String(format: "%02d:%02d", parts.hour ?? 0, parts.minute ?? 0)
    }
}

struct ToolsPage: View {
    let config: ConfigState
    @Environment(AppModel.self) private var app

    var body: some View {
        let mode = config.approval?.mode ?? "ask"
        Section {
            Picker("Dangerous actions", selection: Binding(get: { mode }, set: { value in
                if value != mode { Task { await app.changeConfig(["approval": .object(["mode": .string(value)])]) } }
            })) {
                ForEach(approvalModes.indices, id: \.self) { index in
                    Text(approvalModes[index].label).tag(approvalModes[index].value)
                }
            }
            .pickerStyle(.segmented)
            .accessibilityIdentifier("approval-mode")
            Text(approvalModes.first { $0.value == mode }?.hint ?? "").font(Typeface.small).foregroundStyle(Palette.muted)
        } header: {
            Text("Dangerous actions")
        }
        .listRowBackground(dim)

        if let review = config.review {
            ReviewSettings(review: review)
        }

        if let titles = config.titles {
            TitlesSettings(titles: titles)
        }

        Section {
            if config.mcpServers.isEmpty {
                Text("None in config.toml. Add them under [mcp_servers.name] with a url or a command.")
                    .font(Typeface.small).foregroundStyle(Palette.muted)
            }
            ForEach(config.mcpServers) { server in
                VStack(alignment: .leading, spacing: 4) {
                    HStack {
                        Text(server.name).font(Typeface.mono(14, .medium, relativeTo: .body))
                        Chip(text: server.state, tone: server.state == "up" ? .ok : server.state == "down" ? .error : .plain)
                        Spacer()
                        Toggle("\(server.name) on", isOn: Binding(get: { server.enabled }, set: { on in
                            Task { await app.changeConfig(["mcp_servers": .object([server.name: .object(["enabled": .bool(on)])])]) }
                        }))
                        .labelsHidden()
                        .tint(Palette.orange)
                    }
                    Text(mcpLine(server)).font(Typeface.small).foregroundStyle(Palette.muted)
                }
                .accessibilityIdentifier("mcp-\(server.name)")
            }
        } header: {
            Text("MCP servers")
        } footer: {
            Text("Switching a server on or off takes effect when gary serve restarts.")
        }
        .listRowBackground(dim)
    }

    private func mcpLine(_ server: ConfigState.McpServer) -> String {
        var line = server.transport == "http" ? "HTTP" : "stdio"
        if server.state == "up" { line += " · \(server.tools) tools" }
        if server.state == "down", let error = server.error { line += " · \(error)" }
        return line
    }
}

/// Review after build: on or off, how many reviews a turn gets at most, and the reviewer's
/// model. Settings > Features has the same switch.
struct ReviewSettings: View {
    let review: ConfigState.Review
    @Environment(AppModel.self) private var app

    var body: some View {
        Section {
            SettingToggle(
                title: "Review after build", hint: "A separate reviewer checks the diff, and Gary fixes what it finds.",
                on: review.enabled, disabled: app.savingConfig
            ) { on in
                change(["enabled": .bool(on)])
            }
            .accessibilityIdentifier("review-enabled")
            if review.enabled {
                VStack(alignment: .leading, spacing: 6) {
                    Text("Reviews per turn").font(Typeface.callout)
                    Picker("Reviews per turn", selection: Binding(get: { review.maxRounds }, set: { rounds in
                        if rounds != review.maxRounds { change(["max_rounds": .number(Double(rounds))]) }
                    })) {
                        ForEach(1...5, id: \.self) { rounds in
                            Text("\(rounds)").tag(rounds)
                        }
                    }
                    .pickerStyle(.segmented)
                    .accessibilityIdentifier("review-rounds")
                    Text("At most. A fix turn follows every review but the last.")
                        .font(Typeface.small).foregroundStyle(Palette.muted)
                }
                ModelChoice(
                    title: "Reviewer model", selection: review.model.isEmpty ? nil : review.model,
                    allowDefault: "Same as the session"
                ) { model in
                    change(["model": .string(model ?? "")])
                }
            }
        } header: {
            Text("Review after build")
        } footer: {
            Text("When a turn changed code in a git repo, a separate reviewer with a fresh context reads the diff. Gary fixes blocker and should findings in an automatic turn, then the reviewer looks again. Each round is extra model calls.")
        }
        .listRowBackground(dim)
    }

    private func change(_ fields: [String: JSONValue]) {
        Task { await app.changeConfig(["review": .object(fields)]) }
    }
}

/// Session titles: the small model that names a new session from its first message, or off
/// (the first line of the message).
struct TitlesSettings: View {
    let titles: ConfigState.Titles
    @Environment(AppModel.self) private var app

    var body: some View {
        Section {
            ModelChoice(
                title: "Title model", selection: titles.model.isEmpty ? nil : titles.model,
                allowDefault: "Off: first line of the message"
            ) { model in
                Task { await app.changeConfig(["titles": .object(["model": .string(model ?? "")])]) }
            }
            .accessibilityIdentifier("titles-model")
        } header: {
            Text("Session titles")
        } footer: {
            Text("A small, cheap model reads the first message of a new session and gives it a short title. It runs beside the turn and never slows it down.")
        }
        .listRowBackground(dim)
    }
}

struct ChannelsPage: View {
    let config: ConfigState
    @Environment(AppModel.self) private var app

    var body: some View {
        if (config.channels ?? []).isEmpty {
            Section { Text("This Gary has no channels. Update Gary on the server.").font(Typeface.small) }
                .listRowBackground(dim)
        }
        ForEach(config.channels ?? []) { channel in
            ChannelSection(channel: channel, agents: config.agents ?? [])
        }
        .task {
            // while a bot connects, ask again every few seconds so the page shows when it is in
            while !Task.isCancelled {
                let connecting = (app.config?.channels ?? []).contains { $0.running && !$0.connected }
                try? await Task.sleep(for: .seconds(connecting ? 2 : 10))
                if let fresh = try? await app.client?.channels(), app.config != nil { app.config?.channels = fresh }
            }
        }
    }
}

struct ChannelSection: View {
    let channel: ConfigState.Channel
    let agents: [ConfigState.AgentConfig]
    @Environment(AppModel.self) private var app
    @State private var testing = false
    @State private var tested: String?

    private var title: String { channel.name == "telegram" ? "Telegram" : channel.name == "discord" ? "Discord" : channel.name.capitalized }

    var body: some View {
        Section {
            SettingToggle(title: title, hint: "Talk to Gary from \(title).", on: channel.enabled, disabled: app.savingConfig) { on in
                change(["enabled": .bool(on)])
            }
            HStack {
                Text("Status").font(Typeface.callout)
                Spacer()
                status
            }
            if let error = channel.lastError, !error.isEmpty {
                Text(error).font(Typeface.small).foregroundStyle(Palette.error)
            }
            SecretRow(name: channelTokenName(channel.name), label: tokenLabel, set: channel.token)
            TextSetting(title: "Allowed user ids", hint: who, placeholder: "12345, 67890", value: channel.allow.joined(separator: ", ")) { text in
                let ids = text.split(whereSeparator: { $0 == "," || $0.isWhitespace }).map(String.init)
                change(["allow": .array(ids.map { .string($0) })])
            }
            Picker("Agent", selection: Binding(get: { channel.agent }, set: { change(["agent": .string($0)]) })) {
                ForEach(agents) { Text($0.name).tag($0.id) }
                if !agents.contains(where: { $0.id == channel.agent }) { Text(channel.agent).tag(channel.agent) }
            }
            Button {
                Task { await test() }
            } label: {
                HStack {
                    Text("Send a test message")
                    if testing { ProgressView().tint(Palette.orange) }
                }
            }
            .disabled(!channel.token || channel.allow.isEmpty || !channel.connected || testing)
            if let tested { Text(tested).font(Typeface.small).foregroundStyle(Palette.muted) }
        } header: {
            Text(title)
        } footer: {
            Text("Only the user ids on the allow-list get an answer; with an empty list nobody does.")
        }
        .listRowBackground(dim)
        .accessibilityIdentifier("channel-\(channel.name)")
    }

    @ViewBuilder
    private var status: some View {
        if !channel.enabled {
            Chip(text: "off")
        } else if !channel.token {
            Chip(text: "needs a token", tone: .error)
        } else if !channel.running {
            Chip(text: "starts after restart", tone: .running)
        } else if channel.connected {
            Chip(text: "connected" + (channel.bot.map { " as \($0)" } ?? ""), tone: .ok)
        } else {
            Chip(text: "connecting", tone: .running)
        }
    }

    private var tokenLabel: String {
        channel.name == "telegram" ? "Bot token (from @BotFather)" : "Bot token (Developer Portal > Bot)"
    }

    private var who: String {
        channel.name == "telegram"
            ? "Your user id: send any message to @userinfobot in Telegram."
            : "Your user id: Developer Mode on, then long-press yourself > Copy User ID."
    }

    private func change(_ fields: [String: JSONValue]) {
        Task { await app.changeConfig(["channels": .object([channel.name: .object(fields)])]) }
    }

    private func test() async {
        guard let client = app.client else { return }
        testing = true
        defer { testing = false }
        do {
            let to = try await client.testChannel(channel.name)
            tested = "Sent to \(to)."
        } catch {
            tested = (error as? ApiError)?.message ?? error.localizedDescription
        }
    }
}

// --- App ---------------------------------------------------------------------------------------

struct AppearancePage: View {
    @Environment(AppModel.self) private var app

    var body: some View {
        Section {
            if app.canTheme {
                let theme = Look.shared.theme
                let own = Look.shared.wornID == defaultThemeID
                // Gary's own look by the app's words; a theme as a theme: in quotes, with its id
                let shown = own ? ownLookName : themeLabel(name: theme.name, id: Look.shared.wornID)
                VStack(alignment: .leading, spacing: 10) {
                    ThemePreviewView(theme: theme, name: shown, height: 132)
                    HStack(alignment: .firstTextBaseline) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(shown).font(Typeface.headline)
                                .accessibilityIdentifier("appearance-theme")
                            Text("by \(own ? theme.author : quotedThemeName(theme.author))").font(Typeface.small).foregroundStyle(Palette.muted)
                            if !choicesLine(theme).isEmpty {
                                Text(choicesLine(theme)).font(Typeface.chip).foregroundStyle(Palette.dim)
                                    .fixedSize(horizontal: false, vertical: true)
                                    .accessibilityIdentifier("appearance-choices")
                            }
                        }
                        Spacer()
                        NavigationLink(value: AppPage.themes) {
                            Text("Themes").font(Typeface.callout).foregroundStyle(Palette.orange)
                        }
                        .fixedSize()
                        .accessibilityIdentifier("appearance-themes")
                    }
                }
                .padding(.vertical, 4)
            } else {
                Text("This Gary is too old for themes. Update gary serve to use them.")
                    .font(Typeface.small).foregroundStyle(Palette.muted)
            }
        } header: {
            Text("Theme")
        } footer: {
            Text(
                "The theme comes from your Gary, so the desktop app, the web UI and this iPhone wear the same one. Settings and the sign-in never show its background picture."
            )
        }
        .listRowBackground(dim)

        Section {
            Picker("Motion", selection: Binding(get: { app.motion }, set: { app.setMotion($0) })) {
                ForEach(MotionSetting.allCases, id: \.self) { setting in
                    VStack(alignment: .leading) {
                        Text(setting.label)
                        Text(setting.hint).font(Typeface.small).foregroundStyle(Palette.muted)
                    }
                    .tag(setting)
                }
            }
            .pickerStyle(.inline)
            .labelsHidden()
        } header: {
            Text("Motion")
        } footer: {
            Text("Quiff, spinners, the waveform and the memory cloud. Full moves even when iOS asks for less motion.")
        }
        .listRowBackground(dim)

        Section {
            Toggle("Big animations", isOn: Binding(get: { app.bigMotion }, set: { app.setBigMotion($0) }))
                .tint(Palette.orange)
                .accessibilityIdentifier("big-motion")
        } footer: {
            Text("Quiff's jump to a new message, and your message flying up to the chat as pixels. Off, they are left out and everything small still moves. They never play while Motion is still.")
        }
        .listRowBackground(dim)
    }
}

/// Settings > Voice: voice mode (API 25: on or off, the ElevenLabs key, the voice with a preview,
/// the language, the visualizer, talking over Gary, the credits), then the language the mic in
/// the composer types in.
struct VoicePage: View {
    @Environment(AppModel.self) private var app
    @State private var query = ""
    /// How the chosen language is recognised here (asked of the iPhone when the page opens).
    @State private var engine: SpeechEngine?

    var body: some View {
        let chosen = app.speechLanguage
        // below API 25 the page is what it always was: the mic's language only
        if app.canVoice {
            VoiceModeSettings()
            Section {
                speechLanguage(chosen)
            } header: {
                Text("Dictation")
            } footer: {
                Text("The mic in the composer types what you say into the message, recognised on this iPhone or by Apple. Every recording uses this language. Touch and hold the mic in a chat to switch quickly.")
            }
            .listRowBackground(dim)
        } else {
            Section {
                speechLanguage(chosen)
            } footer: {
                Text("Every recording uses it. Touch and hold the mic in a chat to switch quickly.")
            }
            .listRowBackground(dim)
        }

        Section {
            TextField("Find a language", text: $query)
                .font(Typeface.callout)
                .autocorrectionDisabled()
            ForEach(shown) { choice in
                Button {
                    app.setSpeechLanguage(choice.id)
                } label: {
                    HStack {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(choice.name).font(Typeface.callout)
                            Text(choice.id.isEmpty ? "The phone's language (\(speechLocale("").identifier))" : choice.id)
                                .font(Typeface.chip).foregroundStyle(Palette.dim)
                        }
                        Spacer()
                        if choice.id == chosen {
                            Image(systemName: "checkmark").foregroundStyle(Palette.orange)
                        }
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(choice.id == chosen ? .isSelected : [])
                .accessibilityIdentifier("speech-\(choice.id.isEmpty ? "automatic" : choice.id)")
            }
        } header: {
            Text("Languages")
        }
        .listRowBackground(dim)
    }

    /// The language the mic types in, and how this iPhone recognises it.
    @ViewBuilder
    private func speechLanguage(_ chosen: String) -> some View {
        HStack {
            Text("Speech language").font(Typeface.callout)
            Spacer()
            Text(name(chosen)).font(Typeface.callout).foregroundStyle(Palette.orange)
        }
        Text(engineNote)
            .font(Typeface.small)
            .foregroundStyle(Palette.muted)
            .accessibilityIdentifier("speech-on-device")
            .task(id: chosen) { engine = await VoiceInput.engine(for: chosen) }
    }

    private var shown: [SpeechChoice] {
        let needle = query.trimmingCharacters(in: .whitespaces).lowercased()
        guard !needle.isEmpty else { return VoiceInput.choices }
        return VoiceInput.choices.filter { $0.name.lowercased().contains(needle) || $0.id.lowercased().contains(needle) }
    }

    private func name(_ id: String) -> String {
        VoiceInput.choices.first { $0.id == id }?.name ?? id
    }

    private var engineNote: String {
        switch engine {
        case .new:
            "Recognised on this iPhone by the speech model of iOS 26. The language is downloaded the first time you use it."
        case .old:
            "Recognised by Apple's servers: this iPhone has no newer speech model for this language."
        case nil:
            "Checking how this iPhone recognises this language."
        }
    }
}

/// How Gary hears you (API 31, the desktop's rows under Listening): the speech to text model, his
/// key terms with what Gary sends by itself, and kept recordings for finding faults.
struct VoiceHearingSettings: View {
    let voice: VoiceSettings
    @Environment(AppModel.self) private var app
    /// The key terms as he types them, saved with Save.
    @State private var terms = ""
    @State private var termsProblem: String?

    var body: some View {
        Section {
            model
            keyTerms
            SettingToggle(
                title: voiceKeepClipsLabel, hint: voiceKeepClipsHint, on: voice.keepClips == true,
                disabled: app.savingConfig
            ) { on in
                Task { await app.changeConfig(["voice": .object(["keep_clips": .bool(on)])]) }
            }
            .accessibilityIdentifier("voice-keep-clips")
        } header: {
            Text("Hearing you")
        }
        .listRowBackground(dim)
        .onAppear { terms = voiceKeyTermsText(voice.keyTerms) }
        .onChange(of: voice.keyTerms) { _, saved in terms = voiceKeyTermsText(saved) }
    }

    private var model: some View {
        let known = voice.sttModels.contains(voice.sttModel)
        return VStack(alignment: .leading, spacing: 6) {
            Picker(
                selection: Binding(
                    get: { voice.sttModel },
                    set: { id in Task { await app.changeConfig(["voice": .object(["stt_model": .string(id)])]) } })
            ) {
                if !known && !voice.sttModel.isEmpty {
                    Text(voiceHearingModelName(voice.sttModel)).tag(voice.sttModel)
                }
                ForEach(voice.sttModels, id: \.self) { id in
                    Text(voiceHearingModelName(id)).tag(id)
                }
            } label: {
                Text("Hearing model").font(Typeface.callout)
            }
            .disabled(app.savingConfig)
            .accessibilityIdentifier("voice-stt-model")
            Text(voiceHearingModelHint(voice.sttModel))
                .font(Typeface.small)
                .foregroundStyle(Palette.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private var keyTerms: some View {
        let changed = voiceKeyTerms(terms) != voice.keyTerms
        return VStack(alignment: .leading, spacing: 6) {
            Text("Key terms").font(Typeface.callout)
            TextField("Haugesund, Karmøy", text: $terms, axis: .vertical)
                .font(Typeface.callout)
                .lineLimit(1...4)
                .autocorrectionDisabled()
                .textInputAutocapitalization(.never)
                .accessibilityIdentifier("voice-key-terms")
            if changed {
                Button("Save key terms") { Task { await save() } }
                    .buttonStyle(GaryButtonStyle(kind: .orange))
                    .disabled(app.savingConfig)
                    .accessibilityIdentifier("voice-key-terms-save")
            }
            Text(termsProblem ?? voiceKeyTermsHint(voice.autoTerms))
                .font(Typeface.small)
                .foregroundStyle(termsProblem == nil ? Palette.muted : Palette.error)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("voice-key-terms-hint")
        }
    }

    private func save() async {
        let list: [JSONValue] = voiceKeyTerms(terms).map { .string($0) }
        let saved = await app.changeConfig(["voice": .object(["key_terms": .array(list)])])
        // the daemon says why a term cannot be one (too long, a bracket)
        termsProblem = saved ? nil : app.configProblem
    }
}

/// Voice mode's part of Settings > Voice, as the desktop's page has it.
struct VoiceModeSettings: View {
    @Environment(AppModel.self) private var app
    @State private var voices: VoiceList?
    @State private var voicesProblem: String?
    /// The account's speech models (API 29).
    @State private var speechModels: SpeechModelList?
    @State private var speechModelsProblem: String?
    @State private var usage: VoiceUsage?
    @State private var usageProblem: String?
    /// The voice whose preview is being fetched or played.
    @State private var previewing: String?
    @State private var previewProblem: String?
    @State private var player: AVAudioPlayer?

    var body: some View {
        Group {
            if let config = app.config, let voice = config.voice {
                loads(switches(config, voice))
                spoken(config, voice)
                if voice.ready { picker(voice) }
                listening(voice)
                if hasVoiceFour(app.health?.api) { VoiceHearingSettings(voice: voice) }
                thisPhone
                if voice.ready, (app.health?.api ?? 1) >= voiceUsageAPI { credits }
            } else if let config = app.config, config.voice == nil {
                loads(Section {
                    Text("Voice mode needs a newer Gary. Update gary serve to use it.")
                        .font(Typeface.small).foregroundStyle(Palette.muted)
                } header: {
                    Text("Voice mode")
                }
                .listRowBackground(dim))
            } else {
                loads(Section {
                    if let problem = app.configProblem {
                        NoteRow(icon: "exclamationmark.triangle", text: problem, error: true)
                        Button("Try again") { Task { await app.loadConfig() } }
                    } else {
                        HStack(spacing: 8) {
                            ProgressView().tint(Palette.orange)
                            Text("Reading gary serve's settings…").font(Typeface.small).foregroundStyle(Palette.muted)
                        }
                    }
                } header: {
                    Text("Voice mode")
                }
                .listRowBackground(dim))
            }
        }
    }

    /// What the page reads, on one section only: modifiers on a Group of sections would run once
    /// per section.
    private func loads<Content: View>(_ content: Content) -> some View {
        content
            .task {
                await app.loadConfig()
                // the model picker below lists the providers' models
                await app.loadModels()
            }
            // the default voice follows the language set (API 29: one checked in it)
            .task(id: "\(app.config?.voice?.ready ?? false) \(app.config?.voice?.language ?? "")") { await load() }
            .onChange(of: app.config?.voice) { _, voice in
                // voice mode reads these as they were last seen: keep them in step with this page
                if let voice { app.voice.settings = voice }
            }
            .onDisappear { player?.stop() }
    }

    private func switches(_ config: ConfigState, _ voice: VoiceSettings) -> some View {
        Section {
            SettingToggle(
                title: "Voice mode",
                hint: voice.enabled
                    ? "On. The wave button by the message box starts it."
                    : "Off. The wave button says so and leads here.",
                on: voice.enabled, disabled: app.savingConfig
            ) { on in
                Task { await app.changeConfig(["voice": .object(["enabled": .bool(on)])]) }
            }
            .accessibilityIdentifier("voice-switch")
            SecretRow(name: voiceKeyName, label: "ElevenLabs API key", set: config.secrets[voiceKeyName] ?? false)
            if let problem = app.configProblem {
                NoteRow(icon: "exclamationmark.triangle", text: problem, error: true)
                    .onTapGesture { app.configProblem = nil }
            }
        } header: {
            Text("Voice mode")
        } footer: {
            Text("Talk with Gary in a chat. ElevenLabs turns your voice into text and the answer into speech; Gary's own model, memory and approvals do the rest. Your recording and the text to read aloud go to ElevenLabs through gary serve, which keeps the key. This app never sees it.")
        }
        .listRowBackground(dim)
    }

    /// The spoken turn's own model and effort, and whether it may only read (API 28; API 29 has
    /// Automatic and the trace).
    @ViewBuilder
    private func spoken(_ config: ConfigState, _ voice: VoiceSettings) -> some View {
        if hasVoiceThree(app.health?.api) {
            spokenThree(config, voice)
        } else if hasVoiceModel(app.health?.api) {
            Section {
                ModelChoice(
                    title: "Model", selection: voice.model.isEmpty ? nil : voice.model, allowDefault: "Same as the chat"
                ) { model in
                    Task { await app.changeConfig(["voice": .object(["model": model.map(JSONValue.string) ?? .null])]) }
                }
                .accessibilityIdentifier("voice-model-setting")
                Picker(
                    selection: Binding(
                        get: { voice.effort },
                        set: { value in
                            Task {
                                await app.changeConfig(
                                    ["voice": .object(["effort": value.isEmpty ? .null : .string(value)])])
                            }
                        })
                ) {
                    Text("Same as the chat").tag("")
                    ForEach(config.efforts.isEmpty ? app.models?.efforts ?? [] : config.efforts, id: \.self) {
                        Text($0.capitalized).tag($0)
                    }
                } label: {
                    Text("Effort").font(Typeface.callout)
                }
                .accessibilityIdentifier("voice-effort-setting")
                SettingToggle(
                    title: "Voice may only read", hint: voiceReadOnlyHint, on: voice.readOnly,
                    disabled: app.savingConfig
                ) { on in
                    Task { await app.changeConfig(["voice": .object(["read_only": .bool(on)])]) }
                }
                .accessibilityIdentifier("voice-read-only")
            } header: {
                Text("Spoken turns")
            } footer: {
                Text(voiceModelFooter)
            }
            .listRowBackground(dim)
            .disabled(app.savingConfig)
        } else {
            Section {
                Text(voiceModelTooOld).font(Typeface.small).foregroundStyle(Palette.muted)
            } header: {
                Text("Spoken turns")
            }
            .listRowBackground(dim)
        }
    }

    /// Who answers when he talks (API 29): Automatic (a fast model of the chat's provider) first,
    /// "Same as the chat" second, then the models; the effort with Automatic first; "Voice may
    /// only read"; and the trace switch.
    private func spokenThree(_ config: ConfigState, _ voice: VoiceSettings) -> some View {
        Section {
            VStack(alignment: .leading, spacing: 6) {
                VoiceModelSetting(voice: voice) { picked in
                    Task { await app.changeConfig(["voice": .object(["model": .string(picked)])]) }
                }
                Text(voiceModelHint(voice, chatModel: config.model))
                    .font(Typeface.small)
                    .foregroundStyle(Palette.muted)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("voice-model-hint")
            }
            VStack(alignment: .leading, spacing: 6) {
                Picker(
                    selection: Binding(
                        get: { voice.effort },
                        set: { value in
                            Task {
                                await app.changeConfig(
                                    ["voice": .object(["effort": value.isEmpty ? .null : .string(value)])])
                            }
                        })
                ) {
                    Text("Automatic").tag("")
                    ForEach(config.efforts.isEmpty ? app.models?.efforts ?? [] : config.efforts, id: \.self) {
                        Text($0.capitalized).tag($0)
                    }
                } label: {
                    Text("Effort").font(Typeface.callout)
                }
                .accessibilityIdentifier("voice-effort-setting")
                Text(voiceEffortHint(voice, chatModel: config.model))
                    .font(Typeface.small)
                    .foregroundStyle(Palette.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            SettingToggle(
                title: "Voice may only read", hint: voiceReadOnlyHint, on: voice.readOnly,
                disabled: app.savingConfig
            ) { on in
                Task { await app.changeConfig(["voice": .object(["read_only": .bool(on)])]) }
            }
            .accessibilityIdentifier("voice-read-only")
            SettingToggle(
                title: "Keep a trace on Gary", hint: voiceTraceHint, on: voice.trace == true,
                disabled: app.savingConfig
            ) { on in
                Task { await app.changeConfig(["voice": .object(["trace": .bool(on)])]) }
            }
            .accessibilityIdentifier("voice-trace")
        } header: {
            Text("Who answers")
        } footer: {
            Text("A typed message in the same chat runs on the chat's own model. The model and effort can also be changed in voice mode, under the light.")
        }
        .listRowBackground(dim)
        .disabled(app.savingConfig)
    }

    private func picker(_ voice: VoiceSettings) -> some View {
        Section {
            HStack {
                Text("Speaking now").font(Typeface.callout)
                Spacer()
                Text(inUse(voice))
                    .font(Typeface.callout)
                    .foregroundStyle(Palette.orange)
                    .lineLimit(1)
            }
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("voice-in-use")
            if let list = voices {
                voiceRow(id: "", info: list.fallback, chosen: voice.voice)
                ForEach(list.voices) { info in
                    voiceRow(id: info.id, info: info, chosen: voice.voice)
                }
            }
            if let problem = previewProblem ?? voicesProblem {
                NoteRow(icon: "exclamationmark.triangle", text: problem, error: true)
            }
            if hasVoiceThree(app.health?.api) { speechModel(voice) }
        } header: {
            Text("Voice")
        } footer: {
            Text("Hear plays one short line in that voice, about 40 characters of your ElevenLabs credits.")
        }
        .listRowBackground(dim)
    }

    /// Which speech model reads the answers aloud (API 29): the account's own list.
    private func speechModel(_ voice: VoiceSettings) -> some View {
        let list = speechModels?.models ?? []
        let known = list.contains { $0.id == voice.ttsModel }
        return VStack(alignment: .leading, spacing: 6) {
            Picker(
                selection: Binding(
                    get: { voice.ttsModel },
                    set: { id in Task { await app.changeConfig(["voice": .object(["tts_model": .string(id)])]) } })
            ) {
                if !known && !voice.ttsModel.isEmpty { Text(voice.ttsModel).tag(voice.ttsModel) }
                ForEach(list) { model in
                    Text(model.speaks(voice.language) ? model.name : "\(model.name) (not your language)").tag(model.id)
                }
            } label: {
                Text("Speech model").font(Typeface.callout)
            }
            .disabled(speechModels == nil || app.savingConfig)
            .accessibilityIdentifier("voice-speech-model")
            Text(speechModelsProblem ?? speechModelHint(speechModels, chosen: voice.ttsModel, language: voice.language))
                .font(Typeface.small)
                .foregroundStyle(speechModelsProblem == nil ? Palette.muted : Palette.error)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private func voiceRow(id: String, info: VoiceInfo?, chosen: String) -> some View {
        let picked = chosen == id
        return HStack(spacing: 10) {
            Button {
                Task { await app.changeConfig(["voice": .object(["voice": .string(id)])]) }
            } label: {
                HStack(spacing: 10) {
                    Image(systemName: picked ? "largecircle.fill.circle" : "circle")
                        .foregroundStyle(picked ? Palette.orange : Palette.dim)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(id.isEmpty ? "Automatic" : (info?.name ?? id)).font(Typeface.callout)
                        Text(line(id: id, info: info))
                            .font(Typeface.small)
                            .foregroundStyle(Palette.muted)
                            .lineLimit(2)
                    }
                    Spacer(minLength: 0)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.borderless)
            .foregroundStyle(Palette.text)
            .disabled(app.savingConfig)
            .accessibilityAddTraits(picked ? .isSelected : [])
            if let info {
                Button {
                    Task { await hear(info) }
                } label: {
                    Label(previewing == info.id ? "Playing" : "Hear", systemImage: previewing == info.id ? "speaker.wave.2" : "play")
                        .font(Typeface.sans(13, .semibold, relativeTo: .footnote))
                }
                .buttonStyle(.borderless)
                .tint(Palette.orange)
                .disabled(previewing != nil)
                .accessibilityLabel("Hear \(info.name)")
                .accessibilityIdentifier("voice-preview")
            }
        }
    }

    private func line(id: String, info: VoiceInfo?) -> String {
        if !id.isEmpty { return info?.line ?? "" }
        if let info { return "A stock voice: \(info.name)" }
        return "The account's first stock voice"
    }

    private func listening(_ voice: VoiceSettings) -> some View {
        Section {
            Picker(
                "Language",
                selection: Binding(
                    get: { voice.language },
                    set: { code in Task { await app.changeConfig(["voice": .object(["language": .string(code)])]) } })
            ) {
                ForEach(voiceLanguages, id: \.code) { language in
                    Text(language.name).tag(language.code)
                }
                if !voice.language.isEmpty, !voiceLanguages.contains(where: { $0.code == voice.language }) {
                    Text(voice.language).tag(voice.language)
                }
            }
            .font(Typeface.callout)
            .tint(Palette.orange)
            .disabled(app.savingConfig)
            .accessibilityIdentifier("voice-language")
        } header: {
            Text("Listening")
        } footer: {
            Text(
                hasVoiceThree(app.health?.api)
                    ? "What you speak. Automatic lets ElevenLabs tell; Gary answers, and his voice speaks, in the language it heard."
                    : "What you speak. Automatic lets ElevenLabs tell; Gary answers in the language you used.")
        }
        .listRowBackground(dim)
    }

    private var thisPhone: some View {
        Section {
            VStack(alignment: .leading, spacing: 10) {
                Text("Visualizer").font(Typeface.callout)
                Picker(
                    "Visualizer",
                    selection: Binding(get: { app.voice.kind }, set: { app.voice.setKind($0) })
                ) {
                    ForEach(VisualizerKind.allCases) { kind in
                        Text(kind.label).tag(kind)
                    }
                }
                .pickerStyle(.segmented)
                .accessibilityIdentifier("voice-visualizer-setting")
                VoiceVisualizerView(kind: app.voice.kind, phase: .speaking, tap: app.voice.tap, pretend: true)
                    .frame(height: 72)
                    .frame(maxWidth: .infinity)
                Text(app.voice.kind.about).font(Typeface.small).foregroundStyle(Palette.muted)
            }
            .padding(.vertical, 4)
            SettingToggle(
                title: "Interrupt by talking",
                hint: voiceBargeInHint,
                on: app.voice.bargeIn
            ) { on in
                app.voice.setBargeIn(on)
            }
            .accessibilityIdentifier("voice-barge-in")
        } header: {
            Text("This iPhone")
        }
        .listRowBackground(dim)
    }

    private var credits: some View {
        Section {
            if let usage {
                VStack(alignment: .leading, spacing: 8) {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(groupedNumber(usage.used))
                            .font(Typeface.dot(22, relativeTo: .title3))
                            .foregroundStyle(Palette.orangeLight)
                        Text(creditsLine(usage))
                            .font(Typeface.small)
                            .foregroundStyle(Palette.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    GeometryReader { proxy in
                        ZStack(alignment: .leading) {
                            Capsule().fill(Palette.hi.opacity(0.08))
                            Capsule()
                                .fill(usage.low ? Palette.error : Palette.orange)
                                .frame(width: proxy.size.width * usage.share)
                        }
                    }
                    .frame(height: 6)
                    .accessibilityHidden(true)
                }
                .padding(.vertical, 4)
                .accessibilityElement(children: .combine)
                .accessibilityIdentifier("voice-credits")
            } else {
                Text(usageProblem ?? "Asking ElevenLabs…").font(Typeface.small).foregroundStyle(Palette.muted)
            }
        } header: {
            Text("Credits")
        } footer: {
            Text("Speaking an answer costs one character a letter. Voice mode says so quietly when little is left.")
        }
        .listRowBackground(dim)
    }

    private func creditsLine(_ usage: VoiceUsage) -> String {
        var words = "of \(groupedNumber(usage.limit)) characters used"
        if !usage.tier.isEmpty { words += " on \(usage.tier)" }
        if let resets = usage.resetsAt {
            words += ", resets " + Date(timeIntervalSince1970: resets).formatted(.dateTime.day().month(.abbreviated))
        }
        return words + "."
    }

    private func inUse(_ voice: VoiceSettings) -> String {
        guard let voices else { return voicesProblem == nil ? "Reading the voices…" : "–" }
        let name = voices.inUse(voice.voice)
        return name.isEmpty ? "–" : name
    }

    /// The voices and the credits, when voice is ready.
    private func load() async {
        guard let client = app.client, app.config?.voice?.ready == true else {
            voices = nil
            usage = nil
            return
        }
        let three = hasVoiceThree(app.health?.api)
        do {
            voices = try await client.voices(language: three ? app.config?.voice?.language ?? "" : "")
            voicesProblem = nil
        } catch {
            voicesProblem = ApiError.wrap(error).message
        }
        if three {
            do {
                speechModels = try await client.voiceModels()
                speechModelsProblem = nil
            } catch {
                speechModelsProblem = ApiError.wrap(error).message
            }
        }
        guard (app.health?.api ?? 1) >= voiceUsageAPI else { return }
        do {
            usage = try await client.voiceUsage()
            usageProblem = nil
        } catch {
            usageProblem = ApiError.wrap(error).message
        }
    }

    /// One short line in this voice, through gary serve (its key stays there).
    private func hear(_ info: VoiceInfo) async {
        guard let client = app.client else { return }
        previewing = info.id
        previewProblem = nil
        defer { if previewing == info.id { previewing = nil } }
        do {
            // in the language set (API 29), so the voice is heard as it will speak
            let language = hasVoiceThree(app.health?.api) ? app.config?.voice?.language ?? "" : ""
            let audio = try await client.speak(voicePreviewLine(info.name), voice: info.id, language: language)
            let session = AVAudioSession.sharedInstance()
            try? session.setCategory(.playback, mode: .spokenAudio)
            try? session.setActive(true)
            let made = try AVAudioPlayer(data: audio)
            player = made
            made.play()
            try? await Task.sleep(for: .seconds(made.duration))
            // other apps' music may go on again
            try? session.setActive(false, options: .notifyOthersOnDeactivation)
        } catch {
            previewProblem = ApiError.wrap(error).message
        }
    }
}

struct NotificationsPage: View {
    @Environment(AppModel.self) private var app

    var body: some View {
        Section {
            if let push = app.push {
                HStack {
                    Text("Notifications").font(Typeface.callout)
                    Spacer()
                    Text(push.allowed == true ? "on" : push.allowed == false ? "off" : "not asked")
                        .font(Typeface.mono(13, relativeTo: .footnote)).foregroundStyle(Palette.muted)
                }
                if push.allowed == nil {
                    Button("Allow notifications") { Task { await push.askIfNeeded() } }
                } else if push.allowed == false {
                    Button("Open iOS Settings") {
                        if let url = URL(string: UIApplication.openSettingsURLString) { UIApplication.shared.open(url) }
                    }
                }
                if let problem = push.problem {
                    Text(problem).font(Typeface.small).foregroundStyle(Palette.muted)
                }
            } else {
                Text("Notifications are not set up in this build.").font(Typeface.small).foregroundStyle(Palette.muted)
            }
        } footer: {
            Text("When a job finishes, when Gary needs an approval, and when a turn ends while Gary is in the background.")
        }
        .listRowBackground(dim)
    }
}

struct ConnectionPage: View {
    @Environment(AppModel.self) private var app
    @State private var forget = false

    var body: some View {
        Section {
            row("Server") {
                HStack(spacing: 6) {
                    Circle().fill(app.online ? Palette.ok : Palette.error).frame(width: 7, height: 7)
                    Text(app.connection?.url ?? "").font(Typeface.mono(13, relativeTo: .footnote)).lineLimit(1)
                }
            }
            if let health = app.health {
                row("Gary") { versionText(health) }
            }
            if let path = app.config?.path, !path.isEmpty {
                row("Config") { Text(homePath(path)).font(Typeface.mono(13, relativeTo: .footnote)).lineLimit(1) }
            }
            StatusLine()
            Button("Connect to another Gary") { app.phase = .connect }
            Button("Forget the token", role: .destructive) { forget = true }
        } footer: {
            Text("The token is kept in the iPhone's Keychain. The share extension reads it from there.")
        }
        .listRowBackground(dim)
        .task { await app.refreshStatus() }
        .confirmationDialog("Forget this Gary?", isPresented: $forget, titleVisibility: .visible) {
            Button("Forget the token", role: .destructive) { app.disconnect() }
        } message: {
            Text("The address and token are removed from this iPhone. Pair again to come back.")
        }
    }

    private func row<Value: View>(_ label: String, @ViewBuilder value: () -> Value) -> some View {
        HStack {
            Text(label).font(Typeface.callout)
            Spacer()
            value().foregroundStyle(Palette.muted)
        }
    }
}

struct AboutPage: View {
    @Environment(AppModel.self) private var app

    var body: some View {
        Section {
            HStack {
                Text("App").font(Typeface.callout)
                Spacer()
                Text(appVersion).font(Typeface.dot(15, relativeTo: .footnote)).foregroundStyle(Palette.muted)
            }
            if let health = app.health {
                HStack {
                    Text("Gary").font(Typeface.callout)
                    Spacer()
                    versionText(health).foregroundStyle(Palette.muted)
                }
            }
            Text("Gary, with Quiff. The iPhone app of Gary's core on your own server.")
                .font(Typeface.small).foregroundStyle(Palette.muted)
        }
        .listRowBackground(dim)
    }

    private var appVersion: String {
        let info = Bundle.main.infoDictionary
        let version = info?["CFBundleShortVersionString"] as? String ?? "?"
        let build = info?["CFBundleVersion"] as? String ?? "?"
        return "\(version) (\(build))"
    }
}

/// "0.2.31, API 23": the version and the API number in the dot-matrix face, the words in mono.
@MainActor
func versionText(_ health: Health) -> Text {
    let version = Text(health.version).font(Typeface.dot(15, relativeTo: .footnote))
    let api = Text(String(health.api ?? 1)).font(Typeface.dot(15, relativeTo: .footnote))
    return Text("\(version), API \(api)").font(Typeface.mono(13, relativeTo: .footnote))
}
