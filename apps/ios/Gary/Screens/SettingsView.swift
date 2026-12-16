import GaryKit
import SwiftUI

/// Settings (from the bottom of the side bar): the desktop's categories as pages, in its groups
/// (Gary / Capabilities / App), plus the phone's own Voice and Notifications. The pages that
/// edit gary serve read and write `GET/PATCH /v1/config` (AppModel.config), so the terminal and
/// the desktop app see every change; secrets are write-only.
struct SettingsView: View {
    @Environment(AppModel.self) private var app

    var body: some View {
        List {
            Section {
                connectionCard
                    .listRowInsets(EdgeInsets(top: 6, leading: 0, bottom: 6, trailing: 0))
                    .listRowBackground(Color.clear)
            }
            if let problem = app.configProblem, app.config == nil {
                NoteRow(icon: "exclamationmark.triangle", text: problem, error: true)
                    .listRowBackground(Color.clear)
            }
            ForEach(SettingsPage.groups.indices, id: \.self) { index in
                let group = SettingsPage.groups[index]
                Section(group.title) {
                    ForEach(group.pages.filter { $0.available(api: app.health?.api) }) { page in
                        NavigationLink(value: AppPage.setting(page)) {
                            SettingsPageRow(page: page, summary: summary(page))
                        }
                        .accessibilityIdentifier("settings-\(page.rawValue)")
                    }
                }
                .listRowBackground(Palette.hi.opacity(0.05))
            }
        }
        .listStyle(.insetGrouped)
        .garyScreen(guarded: true)
        .navigationTitle("Settings")
        .navigationBarTitleDisplayMode(.inline)
        .task {
            await app.loadConfig()
            await app.loadModels()
            await app.refreshStatus()
        }
        .refreshable { await app.loadConfig() }
    }

    private var connectionCard: some View {
        NavigationLink(value: AppPage.setting(.connection)) {
            HStack(spacing: 12) {
                Circle().fill(app.online ? Palette.ok : Palette.error).frame(width: 9, height: 9)
                VStack(alignment: .leading, spacing: 3) {
                    Text(app.online ? "Connected" : "Gary does not answer").font(Typeface.headline)
                    Text(app.connection?.url ?? "").font(Typeface.mono(12, relativeTo: .footnote))
                        .foregroundStyle(Palette.muted).lineLimit(1).truncationMode(.middle)
                }
                Spacer()
                if let health = app.health {
                    Text("API \(health.api ?? 1)").font(Typeface.chip).foregroundStyle(Palette.dim)
                }
            }
            .padding(14)
            .garyGlass(16)
        }
        .buttonStyle(.plain)
    }

    /// What a page holds now, short, on its row (nothing when there is nothing to say).
    private func summary(_ page: SettingsPage) -> String? {
        let config = app.config
        switch page {
        case .general:
            if app.canAuto, config?.auto?.isDefault == true { return "Auto" + (config?.effort.map { " · \($0)" } ?? "") }
            return config.map { modelLabel($0.model) + ($0.effort.map { " · \($0)" } ?? "") }
        case .auto:
            guard let auto = config?.auto else { return nil }
            if auto.resolved?.hasFast == false { return "no fast model" }
            return auto.isDefault ? "new chats" : nil
        case .features:
            guard let config else { return nil }
            let shown = features.compactMap { $0.read(config) }
            return "\(shown.filter { $0 }.count) of \(shown.count) on"
        case .agents:
            return config?.agents.map { "\($0.count)" }
        case .providers:
            return config?.providers?.subscription != nil ? "Claude plan" : nil
        case .memory:
            guard let memory = config?.memory else { return nil }
            return memory.enabled ? (memory.running ? "on" : "not running") : "off"
        case .learning:
            guard let learning = config?.learning else { return nil }
            return learning.live || learning.dream ? "on" : "off"
        case .tools:
            guard let mode = config?.approval?.mode else { return nil }
            return approvalModes.first { $0.value == mode }?.label ?? mode
        case .channels:
            guard let channels = config?.channels else { return nil }
            let on = channels.filter(\.enabled).map { $0.name.capitalized }
            return on.isEmpty ? "off" : on.joined(separator: ", ")
        case .appearance:
            guard app.canTheme else { return app.motion.label }
            // Gary's own look by the app's words, a theme as a theme (in quotes)
            let worn = Look.shared.wornID == defaultThemeID ? ownLookName : quotedThemeName(Look.shared.theme.name)
            return worn + " · " + app.motion.label
        case .voice:
            return VoiceInput.choices.first { $0.id == app.speechLanguage }?.name ?? "Automatic"
        case .notifications:
            guard let push = app.push else { return nil }
            return push.allowed == true ? "on" : push.allowed == false ? "off" : "not asked"
        case .connection:
            return app.online ? "online" : "offline"
        case .about:
            return app.health?.version
        }
    }
}

struct SettingsPageRow: View {
    let page: SettingsPage
    let summary: String?
    @Environment(AppModel.self) private var app

    var body: some View {
        HStack(spacing: 12) {
            Image(systemName: icon)
                .font(.system(size: 14, weight: .medium))
                .foregroundStyle(Palette.orange)
                .frame(width: 28, height: 28)
                .background(RoundedRectangle(cornerRadius: Corners.of(7)).fill(Palette.orange.opacity(0.14)))
            VStack(alignment: .leading, spacing: 2) {
                Text(page.title).font(Typeface.callout)
                Text(page.line(api: app.health?.api)).font(Typeface.small).foregroundStyle(Palette.dim).lineLimit(1)
            }
            Spacer(minLength: 6)
            if let summary {
                Text(summary).font(Typeface.chip).foregroundStyle(Palette.muted).lineLimit(1)
            }
        }
        .padding(.vertical, 2)
    }

    private var icon: String {
        switch page {
        case .general: "slider.horizontal.3"
        case .auto: "bolt"
        case .features: "switch.2"
        case .agents: "person.2"
        case .providers: "key"
        case .memory: "circle.hexagongrid"
        case .learning: "graduationcap"
        case .tools: "wrench.and.screwdriver"
        case .channels: "bubble.left.and.bubble.right"
        case .appearance: "sparkles"
        case .voice: "waveform"
        case .notifications: "bell"
        case .connection: "network"
        case .about: "info.circle"
        }
    }
}
