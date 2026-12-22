import GaryKit
import SwiftUI

// Gary's own page (docs/design/orchestrator.md): his name and the live Quiff at the top, the cards
// for what he sends to his sessions and what comes back, the strip over the message field with
// its sheet, and in a session he made, who wrote what. And the one mark every chat's row has.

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

/// His name, the live Quiff (the only one on this page) and one line: what he does now, or the
/// model he runs on. A tap on the line opens the model, the effort and the context.
struct GaryHero: View {
    let chat: ChatModel
    let choose: () -> Void

    var body: some View {
        HStack(alignment: .center, spacing: 10) {
            QuiffView(
                state: chat.quiffState, colour: chat.agent.colour, size: .full, scale: 2, pulse: chat.pulseState,
                pulseCount: chat.pulseCount
            )
            .accessibilityIdentifier("turn-quiff")
            .accessibilityValue("page")
            VStack(alignment: .leading, spacing: 2) {
                Text(chat.agent.name)
                    .font(Typeface.sans(26, .semibold, relativeTo: .title))
                    .tracking(-0.4)
                    .lineLimit(1)
                    .accessibilityAddTraits(.isHeader)
                    .accessibilityIdentifier("gary-page")
                Button(action: choose) { line }
                    .buttonStyle(.plain)
                    .accessibilityHint("Change model or effort")
                    .accessibilityIdentifier("gary-line")
            }
            Spacer(minLength: 0)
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

/// At the top of a session Gary made: whose it is, and who the owner writes to here.
struct MadeNote: View {
    let maker: Agent
    let agent: Agent

    var body: some View {
        HStack(alignment: .center, spacing: 7) {
            MiniQuiff()
            Text(words)
                .font(Typeface.small)
                .foregroundStyle(Palette.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("made-by-gary")
    }

    private var words: String {
        let made = "\(maker.name) made this session."
        return agent.id == maker.id ? made : made + " You write to \(agent.name)."
    }
}

/// What Gary wrote in a session he made: an outlined bubble where the owner's is filled.
struct FromMainBubble: View {
    let text: String
    let maker: Agent

    var body: some View {
        let plain = plainMessages(Look.shared.paint.theme)
        VStack(alignment: plain ? .leading : .trailing, spacing: 5) {
            HStack(spacing: 6) {
                MiniQuiff()
                Text("from \(maker.name)").font(Typeface.label).foregroundStyle(Palette.muted)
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
        .accessibilityLabel("From \(maker.name): \(text)")
        .accessibilityIdentifier("from-gary")
    }

    private var words: some View {
        Text(text).font(Typeface.body).textSelection(.enabled)
    }
}

// --- the strip and the sheet --------------------------------------------------------------------------------

/// Over the message field on his page: how many of his sessions wait, work and rest. A tap opens
/// them.
struct CrewStrip: View {
    @Environment(AppModel.self) private var app
    @State private var open = false

    var body: some View {
        if let panel = app.crew, !panel.isEmpty {
            Button {
                app.dismissKeyboard()
                open = true
            } label: {
                label(panel)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("\(possessive(app.mainAgent.name)) sessions: \(panel.words.lead), \(panel.words.rest)")
            .accessibilityIdentifier("crew-strip")
            .sheet(isPresented: $open) {
                CrewSheet()
                    .presentationDetents([.large])
                    .presentationDragIndicator(.visible)
            }
            // a screenshot of the sheet
            .onAppear { if app.launch.demo == "crew-sheet" { open = true } }
        }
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

/// His sessions: what waits on the owner, what works and what is done, with a search. It follows
/// them live while it is open (his page's own stream).
struct CrewSheet: View {
    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss
    @State private var query = ""

    var body: some View {
        let groups = (app.crew ?? CrewPanel()).groups(matching: query)
        NavigationStack {
            List {
                ForEach(groups) { group in
                    Section {
                        ForEach(group.sessions) { session in
                            row(session, in: group.mark)
                        }
                    } header: {
                        HStack(spacing: 6) {
                            Text(group.title)
                            Text("\(group.sessions.count)").font(Typeface.chip)
                        }
                        .font(Typeface.label)
                        .foregroundStyle(group.mark == .waiting ? Palette.orangeLight : Palette.dim)
                    }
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
            .navigationTitle("\(possessive(app.mainAgent.name)) sessions")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") { dismiss() }
                        .accessibilityIdentifier("crew-done")
                }
            }
        }
        .task { await app.refreshCrew() }
    }

    private func row(_ session: MadeSession, in mark: ChatMark) -> some View {
        Button {
            dismiss()
            app.open(session: session.id, from: app.mainID)
        } label: {
            CrewSessionRow(session: session, mark: mark, agent: app.agent(session.agent))
        }
        .buttonStyle(.plain)
        .listRowBackground(Color.clear)
        .listRowSeparator(.hidden)
        .listRowInsets(EdgeInsets(top: 3, leading: 14, bottom: 3, trailing: 14))
        .accessibilityValue(session.mark(in: mark).label ?? "Idle")
        .accessibilityIdentifier("crew-session")
    }
}

struct CrewSessionRow: View {
    let session: MadeSession
    /// The group it stands in.
    let mark: ChatMark
    let agent: Agent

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
                    Text(agent.name).font(Typeface.chip).foregroundStyle(Palette.muted)
                }
            }
            .multilineTextAlignment(.leading)
        }
        .padding(12)
        .garyCard(13, selected: mark == .waiting)
        .contentShape(Rectangle())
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

/// On Gary's own page, his name and the live Quiff over the transcript, where a chat has its
/// title. In every chat: what ended there is seen when the chat shows again (the side bar closed,
/// a page went away). Apart from ChatScreen's body, which is large enough for the compiler.
struct GaryPage: ViewModifier {
    let chat: ChatModel
    let choose: () -> Void
    @Environment(AppModel.self) private var app

    func body(content: Content) -> some View {
        content
            .safeAreaBar(edge: .top, spacing: 0) {
                if chat.isMain { GaryHero(chat: chat, choose: choose) }
            }
            .onChange(of: app.chatOnScreen) { _, shows in
                if shows { chat.seeIfShown() }
            }
    }
}
