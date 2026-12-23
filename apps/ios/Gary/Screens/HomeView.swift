import GaryKit
import Observation
import SwiftUI

/// Home (from the side bar), the desktop's Home on a phone: a composer (the message, with its
/// files, starts a new chat or goes to the orchestrator chosen there), the agents (a tap
/// starts a chat with one), quick starts, the
/// Claude plan, this half of the year's usage as a grid of days, Gary's status, and the recent
/// sessions. Every card paints what this phone kept at once
/// and refreshes behind it. No Quiff here: the one Quiff lives by the chat's composer.
struct HomeView: View {
    @Environment(AppModel.self) private var app
    @State private var sessions: [SessionSummary] = []
    @State private var usage: Usage?
    @State private var memory: MemoryStats?
    @State private var memoryProblem = false
    @State private var filter = "all"

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                header
                HomeComposerBox(composer: app.homeComposer)
                agentsCard
                quickStarts
                if let windows = usage?.plan?.windows ?? (app.plan.isEmpty ? nil : app.plan), !windows.isEmpty {
                    PlanCard(windows: windows)
                }
                if !app.grokPlan.isEmpty { PlanCard(windows: app.grokPlan, title: "Grok plan") }
                HalfCard(usage: usage)
                statusCard
                recent
            }
            .padding(16)
        }
        .garyScreen()
        .navigationTitle("Home")
        .navigationBarTitleDisplayMode(.inline)
        .task { await load() }
        .refreshable { await load() }
    }

    private var header: some View {
        let words = greeting(hour: Calendar.current.component(.hour, from: Date()))
        return VStack(alignment: .leading, spacing: 6) {
            Text(words.hello).font(Typeface.label).foregroundStyle(Palette.muted)
            Text("\(words.first) \(Text(words.second).foregroundStyle(Palette.orangeLight))")
                .font(Typeface.sans(28, .regular, relativeTo: .largeTitle))
                .tracking(-0.6)
                .accessibilityAddTraits(.isHeader)
        }
        .padding(.top, 4)
    }

    /// Every agent; a tap starts a new chat with it. Shown with one agent too, with a way to add.
    private var agentsCard: some View {
        let agents = app.agents.isEmpty ? [Agent.gary] : app.agents
        return VStack(alignment: .leading, spacing: 12) {
            HStack {
                SectionLabel(text: agents.count > 1 ? "Agents" : "Gary")
                Spacer()
                if let health = app.health {
                    Text("v\(health.version)" + (app.status?.uptimeSeconds.map { " · up \(duration($0))" } ?? ""))
                        .font(Typeface.chip).foregroundStyle(Palette.dim)
                }
            }
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 140), spacing: 10)], spacing: 10) {
                ForEach(agents) { agent in
                    Button {
                        app.newChat(agent: agent.id)
                    } label: {
                        AgentTile(agent: agent, online: app.online)
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Talk to \(agent.name), \(agent.state)")
                    .accessibilityIdentifier("home-agent-\(agent.id)")
                }
            }
            NavigationLink(value: AppPage.setting(.agents)) {
                Label("Add an agent", systemImage: "plus").font(Typeface.small)
            }
            .foregroundStyle(Palette.orange)
        }
        .padding(16)
        .garyGlass(16)
    }

    /// The owner's chats: from API 40 no orchestrator and none of their sessions, also in a list
    /// this phone kept from before.
    private var mine: [SessionSummary] { ownChats(sessions, api: app.health?.api) }

    private var quickStarts: some View {
        let latest = splitMain(mine).rest.first { !$0.isJob }
        return VStack(spacing: 8) {
            quick("Check server", "RAM, disk and processes", icon: "server.rack") {
                Task { await checkServer() }
            }
            quick("Continue", latest.map { sessionTitle($0.title, id: $0.id) } ?? "No sessions yet", icon: "bubble.left") {
                if let latest { app.open(session: latest.id) }
            }
            .disabled(latest == nil)
            quick("New job", "Run something on a schedule", icon: "clock.arrow.circlepath") {
                app.show(.jobs)
            }
        }
    }

    private func checkServer() async {
        let words = "Check the server: RAM, disk and the processes using the most."
        do {
            try await app.startMain(draft: words)
        } catch {
            app.homeComposer.problem = (error as? ApiError)?.message ?? error.localizedDescription
        }
    }

    private func quick(_ title: String, _ line: String, icon: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 12) {
                Image(systemName: icon)
                    .font(.system(size: 15))
                    .foregroundStyle(Palette.orange)
                    .frame(width: 32, height: 32)
                    .background(RoundedRectangle(cornerRadius: Corners.of(8)).fill(Palette.orange.opacity(0.14)))
                VStack(alignment: .leading, spacing: 2) {
                    Text(title).font(Typeface.sans(15, .semibold, relativeTo: .body))
                    Text(line).font(Typeface.small).foregroundStyle(Palette.muted).lineLimit(1)
                }
                Spacer()
                Image(systemName: "chevron.right").font(.system(size: 11, weight: .semibold)).foregroundStyle(Palette.dim)
            }
            .padding(12)
            .garyCard(14)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }

    private var statusCard: some View {
        let servers = app.config?.mcpServers ?? []
        let down = servers.filter { $0.state == "down" }.count
        return HStack(spacing: 18) {
            fact(icon: "powerplug", number: "\(servers.count)", word: "MCP", line: down > 0 ? "\(down) down" : servers.isEmpty ? "none" : "all up",
                 tone: down > 0 ? Palette.error : servers.isEmpty ? Palette.dim : Palette.ok)
            fact(icon: "circle.hexagongrid",
                 number: memory.map { compactNumber($0.total) },
                 word: memory == nil ? (app.status?.memory == true ? "–" : "Off") : nil,
                 line: memoryProblem ? "not answering" : app.status?.memory == true ? "memories" : "memory",
                 tone: memoryProblem ? Palette.error : app.status?.memory == true ? Palette.ok : Palette.dim)
            fact(icon: "book.closed", number: "\(app.status?.skills ?? 0)", line: "skills", tone: Palette.dim)
            Spacer(minLength: 0)
        }
        .padding(16)
        .garyGlass(16)
    }

    /// A count in the dot-matrix face, and a word beside it (or in its place) in mono.
    private func fact(icon: String, number: String? = nil, word: String? = nil, line: String, tone: Color) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 5) {
                Image(systemName: icon).font(.system(size: 12)).foregroundStyle(Palette.muted)
                if let number { Text(number).font(Typeface.dot(16, relativeTo: .subheadline)) }
                if let word { Text(word).font(Typeface.mono(14, .medium, relativeTo: .subheadline)) }
            }
            HStack(spacing: 5) {
                Circle().fill(tone).frame(width: 6, height: 6)
                Text(line).font(Typeface.chip).foregroundStyle(Palette.muted)
            }
        }
        .accessibilityElement(children: .combine)
    }

    private var recent: some View {
        let shown = mine.filter { filter == "all" ? true : filter == "jobs" ? isJobSession($0.title) : !isJobSession($0.title) }
            .prefix(5)
        return VStack(alignment: .leading, spacing: 10) {
            HStack {
                SectionLabel(text: "Recent sessions")
                Picker("Show", selection: $filter) {
                    Text("All").tag("all")
                    Text("Chats").tag("chats")
                    Text("Jobs").tag("jobs")
                }
                .pickerStyle(.segmented)
                .frame(maxWidth: 200)
            }
            if shown.isEmpty {
                Text("Nothing here yet.").font(Typeface.small).foregroundStyle(Palette.muted)
            }
            ForEach(Array(shown)) { session in
                Button {
                    app.open(session: session.id)
                } label: {
                    HStack(spacing: 10) {
                        StateMark(mark: chatMark(session), made: session.isMade || session.orchestrator == true)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(sessionTitle(session.title, id: session.id))
                                .font(Typeface.sans(15, chatMark(session).unseen ? .semibold : .regular, relativeTo: .callout))
                                .lineLimit(1)
                            Text((session.orchestrator == true ? "Main thread · " : "") + modelLabel(session.model))
                                .font(Typeface.chip).foregroundStyle(Palette.dim)
                        }
                        Spacer()
                        if session.isMade || session.agentID != "gary" {
                            AgentTag(agent: app.agent(session.agentID))
                        }
                        RowEnd(session: session)
                    }
                    .padding(.vertical, 8)
                    .padding(.horizontal, 12)
                    .garyCard(12)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityValue(chatMark(session).label ?? "")
            }
        }
    }

    private func load() async {
        // what this phone kept first: nothing starts empty
        if let kept = app.kept {
            if sessions.isEmpty, let list = try? await kept.sessions(limit: 30) { sessions = list }
            if usage == nil { usage = try? await kept.usage(days: 184) }
            if memory == nil { memory = try? await kept.memoryStats() }
            if app.config == nil { app.config = try? await kept.config() }
        }
        guard let client = app.client else { return }
        await app.refreshOrchestrators()  // where the message can go
        async let freshSessions = try? client.sessions(limit: 30)
        // every day of this half of the year (January to June, or July to December)
        async let freshUsage = try? client.usage(days: 184)
        if let list = await freshSessions { sessions = list }
        if let fresh = await freshUsage {
            usage = fresh
            app.takePlans(fresh)
        }
        await app.refreshStatus()
        await app.refreshAgents()
        if app.status?.memory == true {
            do {
                memory = try await client.memoryStats()
                memoryProblem = false
            } catch {
                memoryProblem = true
            }
        }
        if let config = try? await client.config() { app.config = config }
    }
}

/// Home's composer: text (kept as Home's own draft) and files (attached, photographed or
/// pasted), which go with the first message of a new chat with Gary.
@MainActor
@Observable
final class HomeComposer: FileTray {
    var text: String
    var files: [PendingFile] = []
    var problem: String? = nil
    /// The message is on its way to the chat it opens.
    private(set) var sending = false
    @ObservationIgnored weak var app: AppModel?

    init() {
        text = Drafts().load(Drafts.home)
    }

    var client: GaryClient? { app?.client }
    var thumbnails: ThumbnailCache? { app?.thumbnails }
    var attachLocked: Bool { false }
    var canSend: Bool {
        !sending && !uploading
            && (!text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || !readyFiles.isEmpty)
    }

    func keepDraft() {
        Drafts().save(Drafts.home, text)
    }

    /// Open the chosen orchestrator (or a new chat) and send this there at once; Home's composer is
    /// empty again. When Gary does not answer, it stays here with the reason.
    func send() async {
        guard canSend, let app else { return }
        sending = true
        defer { sending = false }
        do {
            try await app.startChat(
                text: text.trimmingCharacters(in: .whitespacesAndNewlines), files: files.filter { $0.state == .ready })
        } catch {
            problem = (error as? ApiError)?.message ?? error.localizedDescription
            return
        }
        Drafts().save(Drafts.home, "")
        text = ""
        files = []
        problem = nil
    }
}

/// Where Home's message is written: the files, attach, the text and Send, like the chat's.
struct HomeComposerBox: View {
    @Bindable var composer: HomeComposer
    @Environment(AppModel.self) private var app
    @State private var focused = false

    /// The line a tap on Talk with Gary showed because voice mode could not start.
    @State private var why: String? = nil

    /// A tap on Talk with Gary: voice mode in the orchestrator (or a new chat), or one line here
    /// saying why not. What is
    /// typed on Home stays in its composer.
    private func talk() async {
        let state = await app.talkAfterAsking(busy: false)
        if let line = talkWhy(state) {
            why = line
            return
        }
        why = nil
        focused = false
        do {
            try await app.startVoiceChat()
        } catch {
            composer.problem = (error as? ApiError)?.message ?? error.localizedDescription
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if !composer.files.isEmpty {
                PendingFilesRow(tray: composer)
            }
            if let problem = composer.problem {
                HStack(alignment: .top, spacing: 6) {
                    Image(systemName: "exclamationmark.triangle").font(.system(size: 12))
                    Text(problem)
                        .font(Typeface.small)
                        .fixedSize(horizontal: false, vertical: true)
                    Spacer(minLength: 0)
                    Image(systemName: "xmark").font(.system(size: 10, weight: .bold))
                }
                .foregroundStyle(Palette.error)
                .padding(8)
                .background(RoundedRectangle(cornerRadius: Corners.of(9)).fill(Palette.error.opacity(0.1)))
                .contentShape(Rectangle())
                .onTapGesture { composer.problem = nil }
            }
            if let line = why {
                VoiceBlockedNote(
                    text: line,
                    showsSettings: voiceLineLeadsToSettings(line),
                    settings: {
                        why = nil
                        app.show(.setting(.voice))
                    },
                    dismiss: { why = nil })
            }
            SlashMenu(text: $composer.text)
            HStack(alignment: .bottom, spacing: 8) {
                AttachButton(tray: composer)
                ComposerField(
                    placeholder: app.homeChoice.map { "Message \($0.name)" } ?? "Ask Gary, or give him a job", text: $composer.text, focused: $focused,
                    identifier: "home-composer"
                ) { images in
                    composer.addPasted(images)
                }
                .padding(.vertical, 8)
                // the way into voice mode: always here, a draft does not hide it
                TalkButton(identifier: "home-talk", state: app.talk(busy: false)) {
                    Task { await talk() }
                }
                Button {
                    focused = false
                    Task { await composer.send() }
                } label: {
                    Image(systemName: "arrow.up")
                        .font(.system(size: 16, weight: .bold))
                        .foregroundStyle(Palette.onWhite)
                        .frame(width: 38, height: 38)
                        .background(Circle().fill(Palette.whiteButton))
                        .opacity(composer.canSend ? 1 : 0.4)
                }
                .disabled(!composer.canSend)
                .accessibilityLabel("Send")
                .accessibilityIdentifier("home-send")
            }
            if !app.openOrchestrators.isEmpty { HomeTargetMenu() }
        }
        .padding(12)
        .garyGlass(20)
        // what is typed stays when Home is left and opened again
        .onChange(of: composer.text) { _, _ in composer.keepDraft() }
        .onChange(of: app.keyboardDismissals) { _, _ in focused = false }
        .onDisappear { focused = false }
        // a screenshot: Talk with Gary over a draft
        .onAppear {
            if app.launch.demo == "home-draft" { composer.text = "Remind me to call the garage tomorrow" }
        }
    }
}

/// Where Home's message goes: a new chat, or one of the orchestrators. The last choice stays.
struct HomeTargetMenu: View {
    @Environment(AppModel.self) private var app

    var body: some View {
        let chosen = app.homeChoice
        Menu {
            Picker("Send to", selection: Binding(get: { chosen?.id ?? "" }, set: { app.chooseHome($0.isEmpty ? nil : $0) })) {
                Label("New chat", systemImage: "square.and.pencil").tag("")
                ForEach(app.openOrchestrators) { one in
                    Label(one.name, systemImage: "square.stack.3d.up").tag(one.id)
                }
            }
        } label: {
            HStack(spacing: 6) {
                Image(systemName: chosen == nil ? "square.and.pencil" : "square.stack.3d.up")
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(chosen == nil ? Palette.muted : Palette.orange)
                Text(chosen?.name ?? "New chat").lineLimit(1)
                Image(systemName: "chevron.down").font(.system(size: 9, weight: .bold)).foregroundStyle(Palette.dim)
            }
            .font(Typeface.sans(13, .medium, relativeTo: .footnote))
            .foregroundStyle(Palette.text)
            .padding(.horizontal, 10)
            .padding(.vertical, 6)
            .garyCard(10, selected: chosen != nil)
            .contentShape(Rectangle())
        }
        .accessibilityLabel("Send to \(chosen?.name ?? "New chat")")
        .accessibilityHint("Choose a new chat or an orchestrator")
        .accessibilityIdentifier("home-target")
    }
}

/// An agent on Home: its colour, name, model and whether it is working.
struct AgentTile: View {
    let agent: Agent
    let online: Bool

    var body: some View {
        let state = online ? agent.state : "offline"
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                Circle().fill(Palette.agent(agent)).frame(width: 10, height: 10)
                    .shadow(color: Palette.agent(agent).opacity(0.7), radius: 4)
                Text(agent.name).font(Typeface.sans(15, .semibold, relativeTo: .body)).lineLimit(1)
            }
            Text(agent.model.isEmpty ? "–" : modelLabel(agent.model))
                .font(Typeface.chip).foregroundStyle(Palette.muted).lineLimit(1)
            HStack(spacing: 5) {
                Circle()
                    .fill(state == "offline" ? Palette.error : state == "working" ? Palette.ok : Palette.dim)
                    .frame(width: 6, height: 6)
                Text(state).font(Typeface.chip).foregroundStyle(Palette.dim)
            }
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .garyCard(12)
    }
}

/// "Usage Jul – Dec 2026": this half of the year as a GitHub-style grid (see halfGrid), a
/// column per week with Monday on top, the squares filling the card's width (at most 14 pt).
/// A tap on a day says its tokens under the grid; Busiest, Days used and the streak under that.
struct HalfCard: View {
    let usage: Usage?
    @State private var picked: YearCell?

    var body: some View {
        let grid = halfGrid(usage?.daily ?? [])
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .firstTextBaseline) {
                SectionLabel(text: "Usage \(grid.label)")
                if usage != nil {
                    Text("\(Text(compactNumber(grid.total)).font(Typeface.dot(17, relativeTo: .subheadline))) tokens")
                        .font(Typeface.mono(14, .medium, relativeTo: .subheadline))
                        .foregroundStyle(Palette.orangeLight)
                        .fixedSize()
                }
            }
            HalfGridView(grid: grid, picked: $picked)
            Text(picked.map(usageDayWords) ?? "Tap a day to see its tokens")
                .font(Typeface.mono(12, relativeTo: .caption))
                .foregroundStyle(picked == nil ? Palette.dim : Palette.muted)
                .accessibilityIdentifier("usage-day")
            HStack(alignment: .top, spacing: 18) {
                fact("Busiest", number: grid.busiest.map { compactNumber($0.tokens) }, word: grid.busiest.map { shortDate($0.day) } ?? "–")
                fact("Days used", number: "\(grid.used)")
                fact("Streak", number: "\(grid.streak) / \(grid.longest)")
                Spacer(minLength: 0)
            }
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .garyGlass(16)
        .accessibilityIdentifier("usage-half")
    }

    /// A number in the dot-matrix face; a word before it (a date) stays in mono.
    private func fact(_ title: String, number: String?, word: String? = nil) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(title).font(Typeface.chip).foregroundStyle(Palette.dim)
            HStack(alignment: .firstTextBaseline, spacing: 5) {
                if let word { Text(word).font(Typeface.mono(13, .medium, relativeTo: .subheadline)) }
                if let number { Text(number).font(Typeface.dot(15, relativeTo: .subheadline)) }
            }
        }
        .accessibilityElement(children: .combine)
    }

    /// "1 Dec": the day without its weekday.
    private func shortDate(_ day: String) -> String {
        String(cellDate(day).split(separator: " ", maxSplits: 1).last ?? Substring(day))
    }
}

/// "Wed 2 Dec · 1.2k tokens" for a day of the grid.
func usageDayWords(_ cell: YearCell) -> String {
    "\(cellDate(cell.day)) · " + (cell.future ? "to come" : "\(compactNumber(cell.tokens)) tokens")
}

/// The grid itself: month names over the week of their 1st, Mon / Wed / Fri at the left, a
/// square per day in five colours, today outlined in orange, days to come as faint outlines.
struct HalfGridView: View {
    let grid: HalfGrid
    @Binding var picked: YearCell?
    @State private var width: CGFloat = 0

    private let gap: CGFloat = 3
    private let labels: CGFloat = 24

    var body: some View {
        let columns = CGFloat(max(grid.weeks.count, 1))
        let cell = width > 0 ? max(4, min(14, (width - labels - gap * columns) / columns)) : 8
        VStack(alignment: .leading, spacing: 4) {
            ZStack(alignment: .topLeading) {
                ForEach(grid.months, id: \.column) { month in
                    Text(month.label)
                        .font(Typeface.chip)
                        .foregroundStyle(Palette.dim)
                        .fixedSize()
                        .offset(x: labels + gap + CGFloat(month.column) * (cell + gap))
                }
            }
            .frame(maxWidth: .infinity, minHeight: 12, alignment: .topLeading)
            .accessibilityHidden(true)
            HStack(alignment: .top, spacing: gap) {
                VStack(alignment: .leading, spacing: gap) {
                    ForEach(0..<7, id: \.self) { row in
                        Text(row == 0 ? "Mon" : row == 2 ? "Wed" : row == 4 ? "Fri" : "")
                            .font(.system(size: 9))
                            .foregroundStyle(Palette.dim)
                            .fixedSize()
                            .frame(width: labels, height: cell, alignment: .leading)
                    }
                }
                .accessibilityHidden(true)
                ForEach(grid.weeks.indices, id: \.self) { column in
                    VStack(spacing: gap) {
                        ForEach(0..<7, id: \.self) { row in
                            if let day = grid.weeks[column][row] {
                                square(day, side: cell)
                            } else {
                                Color.clear.frame(width: cell, height: cell)
                            }
                        }
                    }
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .onGeometryChange(for: CGFloat.self) { proxy in
            proxy.size.width
        } action: { value in
            width = value
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Tokens per day, \(grid.label)")
    }

    private func square(_ day: YearCell, side: CGFloat) -> some View {
        RoundedRectangle(cornerRadius: 2)
            .fill(fill(day))
            .overlay {
                if picked?.id == day.id {
                    RoundedRectangle(cornerRadius: 2).strokeBorder(Palette.hi, lineWidth: 1)
                } else if day.future {
                    RoundedRectangle(cornerRadius: 2).strokeBorder(Palette.line2, lineWidth: 1)
                } else if day.today {
                    RoundedRectangle(cornerRadius: 2).strokeBorder(Palette.orangeLight, lineWidth: 1)
                }
            }
            .frame(width: side, height: side)
            .contentShape(Rectangle())
            .onTapGesture { picked = picked?.id == day.id ? nil : day }
            .accessibilityElement()
            .accessibilityLabel(usageDayWords(day))
            .accessibilityAddTraits(.isButton)
    }

    private func fill(_ day: YearCell) -> Color {
        if day.future { return .clear }
        switch day.level {
        case 1: return Palette.dotFull.opacity(0.35)
        case 2: return Palette.dotFull.opacity(0.65)
        case 3: return Palette.dotFull
        case 4: return Palette.orangeLight
        default: return Palette.dotEmpty
        }
    }
}
