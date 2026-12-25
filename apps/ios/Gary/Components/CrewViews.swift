import GaryKit
import SwiftUI

// An orchestrator's page (docs/design/orchestrator.md; before API 40 Gary's own): its name and the
// live Quiff at the top, the cards for what it sends to its sessions and what comes back, the strip
// over the message field with its sheet, and in a session it made, who wrote what. And the one mark
// every chat's row has.

/// "Gary's", "Atlas'".
func possessive(_ name: String) -> String {
    name.hasSuffix("s") ? name + "'" : name + "'s"
}

// --- a chat's row -----------------------------------------------------------------------------------

/// The mark at the left of a chat's row: one state (GaryKit chatMark), or a quiet dot. A session
/// Gary made has a small Quiff there, and the state on him. The row says the state in words too
/// (accessibilityValue), so it is never only a colour.
struct StateMark: View {
    let mark: ChatMark
    var made = false

    var body: some View {
        ZStack(alignment: .bottomTrailing) {
            if made {
                MiniQuiff()
                if mark != .quiet {
                    dot
                        .padding(1.5)
                        .background(Circle().fill(Palette.ground))
                        .offset(x: 6, y: 5)
                }
            } else {
                dot
            }
        }
        .frame(width: 20, height: 16)
        .accessibilityHidden(true)
    }

    private var dot: some View {
        Circle()
            .fill(colour)
            .frame(width: mark == .quiet ? 6 : 8, height: mark == .quiet ? 6 : 8)
            .shadow(color: mark == .quiet ? .clear : colour.opacity(0.6), radius: 3)
    }

    private var colour: Color {
        switch mark {
        case .waiting: Palette.orange
        case .working: Palette.orangeLight
        case .failed: Palette.error
        case .finished: Palette.ok
        case .quiet: Palette.dim.opacity(0.5)
        }
    }
}

/// A still Quiff the size of a word: Gary made this, or wrote this.
struct MiniQuiff: View {
    var body: some View {
        QuiffView(state: .idle, colour: nil, size: .compact, scale: 1)
            .environment(\.garyMotion, false)
            // the sprite's box has room for the marks beside him: only he is drawn here
            .frame(width: 15, height: 10, alignment: .topLeading)
            .clipped()
            .accessibilityHidden(true)
    }
}

/// Whose chat it is, as a name on the agent's colour.
struct AgentTag: View {
    let agent: Agent

    var body: some View {
        Text(agent.name)
            .font(Typeface.chip)
            .foregroundStyle(Palette.muted)
            .lineLimit(1)
            .padding(.horizontal, 6)
            .padding(.vertical, 2)
            .background(RoundedRectangle(cornerRadius: Corners.of(6)).fill(Palette.agent(agent).opacity(0.18)))
            .fixedSize()
    }
}

/// Whose session it is, in what a search finds: the orchestrator's name on the accent.
struct OrchestratorTag: View {
    let name: String

    var body: some View {
        Text(name)
            .font(Typeface.chip)
            .foregroundStyle(Palette.orangeLight)
            .lineLimit(1)
            .padding(.horizontal, 6)
            .padding(.vertical, 2)
            .background(RoundedRectangle(cornerRadius: Corners.of(6)).fill(Palette.orange.opacity(0.14)))
            .frame(maxWidth: 110, alignment: .trailing)
            .accessibilityIdentifier("session-orchestrator")
    }
}

/// How many wait on the owner: a number on the accent.
struct WaitingBadge: View {
    let count: Int

    var body: some View {
        Text("\(count)")
            .font(Typeface.mono(12, .semibold, relativeTo: .caption))
            .foregroundStyle(ButtonPart.main.foreground)
            .padding(.horizontal, 6)
            .frame(minWidth: 20, minHeight: 20)
            .background { ButtonGround(part: .main, corner: 6) }
    }
}

/// The right end of a chat's row: what it does now, or when something last happened there.
struct RowEnd: View {
    let session: SessionSummary
    /// The row has an agent's name too: a spinner says it runs, so the title keeps its room.
    var tight = false

    var body: some View {
        switch chatMark(session) {
        case .waiting: Chip(text: "waits", tone: .running)
        case .working:
            if tight {
                StatusIcon(status: .running)
            } else {
                Chip(text: "running", tone: .running)
            }
        default:
            if isJobSession(session.title) {
                Chip(text: "job", tone: .planned)
            } else {
                Text(ago(session.updatedAt)).font(Typeface.chip).foregroundStyle(Palette.dim)
            }
        }
    }
}

// --- the top of his page -----------------------------------------------------------------------------

/// Its name, the live Quiff (the only one on this page) and one line: what it does now, or the
/// model it runs on. A tap on the line opens the model, the effort and the context; the gear opens
/// its settings (API 40).
struct GaryHero: View {
    let chat: ChatModel
    let choose: () -> Void
    @Environment(AppModel.self) private var app
    @State private var settings: OrchestratorEdit?

    var body: some View {
        HStack(alignment: .center, spacing: 10) {
            QuiffView(
                state: chat.quiffState, name: chat.mainName, colour: chat.agent.colour, size: .full, scale: 2,
                pulse: chat.pulseState,
                pulseCount: chat.pulseCount
            )
            .accessibilityIdentifier("turn-quiff")
            .accessibilityValue("page")
            VStack(alignment: .leading, spacing: 2) {
                HStack(alignment: .center, spacing: 8) {
                    Text(chat.mainName)
                        .font(Typeface.sans(26, .semibold, relativeTo: .title))
                        .tracking(-0.4)
                        .lineLimit(1)
                        .accessibilityAddTraits(.isHeader)
                        .accessibilityIdentifier("gary-page")
                    if app.orchestrator(chat.id)?.archived == true { Chip(text: "archived") }
                }
                Button(action: choose) { line }
                    .buttonStyle(.plain)
                    .accessibilityHint("Change model or effort")
                    .accessibilityIdentifier("gary-line")
            }
            Spacer(minLength: 0)
            if let one = app.orchestrator(chat.id) {
                Button {
                    app.dismissKeyboard()
                    settings = OrchestratorEdit(made: one)
                } label: {
                    Image(systemName: "gearshape")
                        .font(.system(size: 17, weight: .medium))
                        .foregroundStyle(Palette.muted)
                        .frame(width: 40, height: 40)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Settings of \(one.name)")
                .accessibilityIdentifier("orchestrator-settings")
            }
        }
        .sheet(item: $settings) { edit in
            OrchestratorForm(edit: edit)
        }
        // a screenshot of the settings
        .onChange(of: app.orchestrator(chat.id), initial: true) { _, one in
            if app.launch.demo == "orchestrator-settings", settings == nil, let one { settings = OrchestratorEdit(made: one) }
        }
        .padding(.horizontal, 16)
        .padding(.top, 2)
        .padding(.bottom, 8)
        // the bar over the transcript has a fixed place: it stops growing at the largest normal size
        .dynamicTypeSize(...DynamicTypeSize.xLarge)
    }

    private var line: some View {
        HStack(spacing: 6) {
            if chat.quiffState == .idle {
                Text(modelLine)
                Image(systemName: "chevron.down").font(.system(size: 9, weight: .bold)).foregroundStyle(Palette.dim)
            } else {
                Text(chat.quiffState.label)
                    .foregroundStyle(chat.transcript.running ? Palette.orangeLight : Palette.muted)
                if chat.transcript.running { seconds }
            }
        }
        .font(Typeface.chip)
        .foregroundStyle(Palette.muted)
        .lineLimit(1)
        .contentShape(Rectangle())
    }

    private var seconds: some View {
        let started = chat.turnStartedAt ?? Date()
        return TimelineView(.periodic(from: started, by: 1)) { context in
            Text("\(max(0, Int(context.date.timeIntervalSince(started))))s")
                .font(Typeface.dot(13, relativeTo: .caption2))
                .foregroundStyle(Palette.dim)
        }
    }

    private var modelLine: String {
        [modelLabel(chat.currentModel), chat.currentEffort ?? chat.defaultEffort ?? "default"]
            .filter { !$0.isEmpty }.joined(separator: " · ")
    }
}

// --- cards in his page ---------------------------------------------------------------------------------

/// What he sent to his sessions, or what came back from them: a line for each, which opens the
/// session. One that waits for the owner stands on the accent.
struct CrewCardsView: View {
    let cards: [CrewCard]
    let open: (String) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(Array(cards.enumerated()), id: \.offset) { index, card in
                if index > 0 {
                    Rectangle().fill(Palette.line).frame(height: 1)
                }
                CrewCardRow(card: card, open: open)
            }
        }
        .clipShape(RoundedRectangle(cornerRadius: Corners.of(13)))
        .garyCard(13)
    }
}

struct CrewCardRow: View {
    let card: CrewCard
    let open: (String) -> Void

    var body: some View {
        Button {
            if let session = card.session { open(session) }
        } label: {
            HStack(spacing: 10) {
                Image(systemName: icon)
                    .font(.system(size: 12, weight: .bold))
                    .foregroundStyle(tint)
                    .frame(width: 26, height: 26)
                    .background(RoundedRectangle(cornerRadius: Corners.of(8)).fill(tint.opacity(0.14)))
                VStack(alignment: .leading, spacing: 2) {
                    title
                    if !under.isEmpty {
                        Text(under).font(Typeface.small).foregroundStyle(Palette.muted).lineLimit(2)
                    }
                }
                .multilineTextAlignment(.leading)
                Spacer(minLength: 4)
                if card.session != nil {
                    Image(systemName: "chevron.right")
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(Palette.dim)
                }
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 10)
            .background(card.act == .waits ? Palette.orange.opacity(0.16) : .clear)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(card.session == nil)
        .accessibilityLabel(card.label)
        .accessibilityHint("Opens the session")
        .accessibilityIdentifier("crew-card-\(card.act.rawValue)")
    }

    private var title: some View {
        let words = card.words
        let name = Text(card.title.isEmpty ? "a session" : card.title)
            .font(Typeface.sans(15, .semibold, relativeTo: .callout))
        return Text("\(words.before)\(name)\(words.after)")
            .font(Typeface.callout)
            .lineLimit(2)
    }

    private var under: String {
        [card.agent, card.text].filter { !$0.isEmpty }.joined(separator: " · ")
    }

    private var icon: String {
        switch card.act {
        case .started: "plus"
        case .wrote, .queued: "arrow.up.right"
        case .answered: "checkmark"
        case .waits: "exclamationmark.shield"
        case .failed: "xmark"
        case .stopped: "stop.fill"
        case .restarted: "arrow.clockwise"
        }
    }

    private var tint: Color {
        switch card.act {
        case .answered: Palette.ok
        case .waits: Palette.orange
        case .failed, .restarted: Palette.error
        default: Palette.muted
        }
    }
}

// --- in a session he made ---------------------------------------------------------------------------------

/// At the top of a session an orchestrator made: whose it is, and who the owner writes to here. A
/// tap opens the orchestrator (API 40).
struct MadeNote: View {
    let maker: String
    let agent: Agent
    var page: String? = nil
    @Environment(AppModel.self) private var app

    var body: some View {
        if let page {
            Button {
                app.open(session: page)
            } label: {
                line.contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityHint("Opens \(maker)")
            .accessibilityIdentifier("made-by-gary")
        } else {
            line
                .accessibilityElement(children: .combine)
                .accessibilityIdentifier("made-by-gary")
        }
    }

    private var line: some View {
        HStack(alignment: .center, spacing: 7) {
            MiniQuiff()
            Text(words)
                .font(Typeface.small)
                .foregroundStyle(Palette.muted)
                .fixedSize(horizontal: false, vertical: true)
                .multilineTextAlignment(.leading)
            if page != nil {
                Image(systemName: "chevron.right").font(.system(size: 10, weight: .semibold)).foregroundStyle(Palette.dim)
            }
        }
    }

    private var words: String {
        let made = "\(maker) made this session."
        return agent.name == maker ? made : made + " You write to \(agent.name)."
    }
}

/// What an orchestrator wrote in a session it made: an outlined bubble where the owner's is filled.
struct FromMainBubble: View {
    let text: String
    let maker: String

    var body: some View {
        let plain = plainMessages(Look.shared.paint.theme)
        VStack(alignment: plain ? .leading : .trailing, spacing: 5) {
            HStack(spacing: 6) {
                MiniQuiff()
                Text("from \(maker)").font(Typeface.label).foregroundStyle(Palette.muted)
            }
            if plain {
                words.frame(maxWidth: .infinity, alignment: .leading)
            } else {
                words
                    .padding(.horizontal, 14)
                    .padding(.vertical, 10)
                    .overlay(
                        RoundedRectangle(cornerRadius: Corners.of(16))
                            .strokeBorder(Palette.orange.opacity(0.45), lineWidth: 1))
            }
        }
        .frame(maxWidth: .infinity, alignment: plain ? .leading : .trailing)
        .padding(.leading, plain ? 0 : 40)
        .accessibilityElement(children: .combine)
        .accessibilityLabel("From \(maker): \(text)")
        .accessibilityIdentifier("from-gary")
    }

    private var words: some View {
        Text(text).font(Typeface.body).textSelection(.enabled)
    }
}

// --- the strip and the sheet --------------------------------------------------------------------------------

/// Over the message field on an orchestrator's page: how many of its sessions wait, work and rest.
/// A tap opens them.
struct CrewStrip: View {
    /// The orchestrator, and its name.
    let id: String
    let name: String
    @Environment(AppModel.self) private var app
    @State private var open = false

    var body: some View {
        if let panel = app.crews[id], !panel.isEmpty {
            Button {
                app.dismissKeyboard()
                open = true
            } label: {
                label(panel)
            }
            .buttonStyle(.plain)
            .accessibilityLabel(spoken(panel))
            .accessibilityIdentifier("crew-strip")
            .sheet(isPresented: $open) {
                CrewSheet(id: id, name: name)
                    .presentationDetents([.large])
                    .presentationDragIndicator(.visible)
            }
            // a screenshot of the sheet
            .onAppear { if app.launch.demo?.hasPrefix("crew-sheet") == true { open = true } }
        }
    }

    private func spoken(_ panel: CrewPanel) -> String {
        let words = [panel.words.lead, panel.words.rest].filter { !$0.isEmpty }
        return "\(possessive(name)) sessions: \(words.joined(separator: ", "))"
    }

    private func label(_ panel: CrewPanel) -> some View {
        let waits = !panel.waiting.isEmpty
        return HStack(spacing: 8) {
            Image(systemName: waits ? "exclamationmark.shield" : "square.stack.3d.up")
                .font(.system(size: 13, weight: .semibold))
                .foregroundStyle(waits ? Palette.orange : Palette.muted)
            Text(panel.words.lead).font(Typeface.sans(13, .semibold, relativeTo: .footnote))
            Spacer(minLength: 4)
            Text(panel.words.rest).font(Typeface.chip).foregroundStyle(Palette.muted)
            Image(systemName: "chevron.up")
                .font(.system(size: 10, weight: .semibold))
                .foregroundStyle(Palette.dim)
        }
        .lineLimit(1)
        .padding(.horizontal, 12)
        .padding(.vertical, 9)
        .garyCard(12, selected: waits)
        .contentShape(Rectangle())
    }
}

/// An orchestrator's sessions: the artifacts they made, what waits on the owner, what works, what
/// is done and (collapsed) what is resolved, with a search. It follows them live while it is open
/// (the page's own stream).
struct CrewSheet: View {
    let id: String
    let name: String
    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss
    @State private var query = ""
    @State private var showResolved = false
    @State private var allArtifacts = false
    @State private var problem: String?

    var body: some View {
        let panel = app.crews[id] ?? CrewPanel()
        let groups = panel.groups(matching: query)
        NavigationStack {
            List {
                if let problem {
                    NoteRow(icon: "exclamationmark.triangle", text: problem, error: true)
                        .listRowBackground(Color.clear)
                        .listRowSeparator(.hidden)
                        .onTapGesture { self.problem = nil }
                }
                if query.isEmpty, !panel.artifacts.isEmpty { artifacts(panel.artifacts) }
                ForEach(groups) { group in
                    section(group)
                }
                if groups.isEmpty {
                    Text(query.isEmpty ? "No sessions yet." : "No session matches \"\(query)\".")
                        .font(Typeface.small)
                        .foregroundStyle(Palette.muted)
                        .listRowBackground(Color.clear)
                        .listRowSeparator(.hidden)
                }
            }
            .listStyle(.plain)
            .searchable(
                text: $query, placement: .navigationBarDrawer(displayMode: .always), prompt: "Search sessions")
            .garyScreen()
            .navigationTitle("\(possessive(name)) sessions")
            .navigationBarTitleDisplayMode(.inline)
            .navigationDestination(for: ArtifactPageRoute.self) { route in
                ArtifactViewer(ref: ArtifactRef(id: route.id), inChat: true)
            }
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") { dismiss() }
                        .accessibilityIdentifier("crew-done")
                }
            }
        }
        .task { await app.refreshCrew(id) }
        // a screenshot of what is under Resolved
        .onAppear { if app.launch.demo == "crew-sheet-resolved" { showResolved = true } }
    }

    private func heading(_ title: String, count: Int, waiting: Bool = false) -> some View {
        HStack(spacing: 6) {
            Text(title)
            Text("\(count)").font(Typeface.chip)
        }
        .font(Typeface.label)
        .foregroundStyle(waiting ? Palette.orangeLight : Palette.dim)
    }

    // --- what they made ---------------------------------------------------------------------------

    /// The newest few, and the rest on a tap.
    private func artifacts(_ list: [MadeArtifact]) -> some View {
        Section {
            ForEach(allArtifacts ? list : Array(list.prefix(3))) { made in
                NavigationLink(value: ArtifactPageRoute(id: made.id)) {
                    HStack(spacing: 10) {
                        ArtifactKindIcon(kind: made.kind, side: 28)
                        Text(made.title.isEmpty ? "Untitled" : made.title)
                            .font(Typeface.sans(15, .medium, relativeTo: .callout))
                            .lineLimit(1)
                        Spacer(minLength: 4)
                        Text(ago(made.updatedAt)).font(Typeface.chip).foregroundStyle(Palette.muted)
                    }
                }
                .listRowBackground(Color.clear)
                .listRowSeparator(.hidden)
                .listRowInsets(EdgeInsets(top: 4, leading: 16, bottom: 4, trailing: 16))
                .accessibilityIdentifier("crew-artifact")
            }
            if list.count > 3 {
                Button(allArtifacts ? "Fewer" : "\(list.count - 3) more") { allArtifacts.toggle() }
                    .font(Typeface.small)
                    .foregroundStyle(Palette.muted)
                    .buttonStyle(.plain)
                    .listRowBackground(Color.clear)
                    .listRowSeparator(.hidden)
                    .accessibilityIdentifier("crew-artifacts-more")
            }
        } header: {
            heading("Artifacts", count: list.count)
        }
    }

    // --- the groups -------------------------------------------------------------------------------

    /// Resolved is closed until it is opened; a search looks in it too.
    private func section(_ group: CrewGroup) -> some View {
        let shown = !group.resolved || showResolved || !query.isEmpty
        return Section {
            if shown {
                ForEach(group.sessions) { session in
                    row(session, in: group)
                }
            }
        } header: {
            if group.resolved {
                Button {
                    showResolved.toggle()
                } label: {
                    HStack(spacing: 6) {
                        heading(group.title, count: group.sessions.count)
                        Image(systemName: "chevron.right")
                            .font(.system(size: 10, weight: .semibold))
                            .foregroundStyle(Palette.dim)
                            .rotationEffect(.degrees(shown ? 90 : 0))
                        Spacer(minLength: 0)
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityValue(shown ? "Open" : "Closed")
                .accessibilityIdentifier("crew-resolved")
            } else {
                heading(group.title, count: group.sessions.count, waiting: group.mark == .waiting)
            }
        }
    }

    private func row(_ session: MadeSession, in group: CrewGroup) -> some View {
        Button {
            dismiss()
            app.open(session: session.id, from: id)
        } label: {
            CrewSessionRow(
                session: session, mark: group.mark, agent: app.agent(session.agent),
                resolved: group.resolved ? (session.resolvedWords(by: name) ?? "Resolved") : nil)
        }
        .buttonStyle(.plain)
        .listRowBackground(Color.clear)
        .listRowSeparator(.hidden)
        .listRowInsets(EdgeInsets(top: 3, leading: 14, bottom: 3, trailing: 14))
        .swipeActions(edge: .trailing, allowsFullSwipe: true) {
            resolveButton(session, group).tint(group.resolved ? Palette.planned : Palette.ok)
        }
        .contextMenu { resolveButton(session, group) }
        .accessibilityValue(session.mark(in: group.mark).label ?? (group.resolved ? "Resolved" : "Idle"))
        .accessibilityIdentifier("crew-session")
    }

    /// Resolve, or Reopen; not there while it works or asks something, nor on a Gary below API 40.
    @ViewBuilder
    private func resolveButton(_ session: MadeSession, _ group: CrewGroup) -> some View {
        let resolved = group.resolved
        if hasOrchestrators(app.health?.api), session.canResolve(in: group.mark) {
            Button {
                Task { problem = await app.resolve(session.id, !resolved, of: id) }
            } label: {
                Label(resolved ? "Reopen" : "Resolve", systemImage: resolved ? "arrow.uturn.backward" : "checkmark.circle")
            }
            .accessibilityIdentifier(resolved ? "crew-reopen" : "crew-resolve")
        }
    }
}

struct CrewSessionRow: View {
    let session: MadeSession
    /// The group it stands in.
    let mark: ChatMark
    let agent: Agent
    /// Under Resolved: who resolved it, in words.
    var resolved: String? = nil

    private var state: ChatMark { session.mark(in: mark) }

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            icon
                .frame(width: 26, height: 26)
                .background(RoundedRectangle(cornerRadius: Corners.of(8)).fill(tint.opacity(0.14)))
            VStack(alignment: .leading, spacing: 3) {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text(sessionTitle(session.title, id: session.id))
                        .font(Typeface.sans(15, state.unseen ? .semibold : .medium, relativeTo: .callout))
                        .lineLimit(1)
                    Spacer(minLength: 4)
                    Text(ago(session.lastActivity)).font(Typeface.chip).foregroundStyle(Palette.muted)
                }
                Text(session.status)
                    .font(Typeface.small)
                    .foregroundStyle(mark == .waiting ? Palette.orangeLight : Palette.muted)
                    .lineLimit(2)
                HStack(spacing: 5) {
                    Circle().fill(Palette.agent(agent)).frame(width: 7, height: 7)
                    Text(under).font(Typeface.chip).foregroundStyle(Palette.muted).lineLimit(1)
                }
            }
            .multilineTextAlignment(.leading)
        }
        .padding(12)
        .garyCard(13, selected: mark == .waiting)
        .opacity(resolved == nil ? 1 : 0.75)
        .contentShape(Rectangle())
    }

    /// Who works in it and on which model; when it is resolved, who said so.
    private var under: String {
        [agent.name, resolved ?? session.model.map(modelLabel) ?? ""].filter { !$0.isEmpty }.joined(separator: " · ")
    }

    @ViewBuilder
    private var icon: some View {
        if state == .working {
            StatusIcon(status: .running)
        } else {
            Image(systemName: symbol).font(.system(size: 12, weight: .bold)).foregroundStyle(tint)
        }
    }

    private var symbol: String {
        switch state {
        case .waiting:
            switch session.waitingOn {
            case "question": "questionmark"
            case "secret": "key"
            default: "exclamationmark.shield"
            }
        case .failed: "xmark"
        default: "checkmark"
        }
    }

    private var tint: Color {
        switch state {
        case .waiting, .working: Palette.orange
        case .failed: Palette.error
        case .finished: Palette.ok
        case .quiet: Palette.dim
        }
    }
}

// --- what the chat screen needs for it -----------------------------------------------------------------------

/// On an orchestrator's page, its name and the live Quiff over the transcript, where a chat has its
/// title. In every chat: what ended there is seen when the chat shows again (the side bar closed,
/// a page went away). Apart from ChatScreen's body, which is large enough for the compiler.
struct GaryPage: ViewModifier {
    let chat: ChatModel
    let choose: () -> Void
    @Environment(AppModel.self) private var app

    func body(content: Content) -> some View {
        content
            .garyTopBar {
                if chat.isMain { GaryHero(chat: chat, choose: choose) }
            }
            .onChange(of: app.chatOnScreen) { _, shows in
                if shows { chat.seeIfShown() }
            }
            // its name and settings, as they are now
            .task(id: chat.isMain) {
                if chat.isMain { await app.refreshOrchestrators() }
            }
    }
}
