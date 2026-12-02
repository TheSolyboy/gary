import GaryKit
import Observation
import SwiftUI

/// Home (from the side bar), the desktop's Home on a phone: a composer (the message, with its
/// files, starts a new chat), the agents (a tap starts a chat with one), quick starts, what
/// runs now and next, the Claude plan, the month's usage as one strip of days, Gary's status,
/// and the recent sessions. Every card paints what this phone kept at once
/// and refreshes behind it. No Quiff here: the one Quiff lives by the chat's composer.
struct HomeView: View {
    @Environment(AppModel.self) private var app
    @State private var sessions: [SessionSummary] = []
    @State private var usage: Usage?
    @State private var jobs: [Job] = []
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
                RunningCard(sessions: sessions, jobs: jobs)
                if let windows = usage?.plan?.windows ?? (app.plan.isEmpty ? nil : app.plan), !windows.isEmpty {
                    PlanCard(windows: windows)
                }
                MonthCard(usage: usage)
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

    private var quickStarts: some View {
        let latest = sessions.first { !$0.isJob }
        return VStack(spacing: 8) {
            quick("Check server", "RAM, disk and processes", icon: "server.rack") {
                app.newChat(draft: "Check the server: RAM, disk and the processes using the most.")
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

    private func quick(_ title: String, _ line: String, icon: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 12) {
                Image(systemName: icon)
                    .font(.system(size: 15))
                    .foregroundStyle(Palette.orange)
                    .frame(width: 32, height: 32)
                    .background(RoundedRectangle(cornerRadius: 8).fill(Palette.orange.opacity(0.14)))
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
            fact(icon: "powerplug", value: "\(servers.count) MCP", line: down > 0 ? "\(down) down" : servers.isEmpty ? "none" : "all up",
                 tone: down > 0 ? Palette.error : servers.isEmpty ? Palette.dim : Palette.ok)
            fact(icon: "circle.hexagongrid",
                 value: memory.map { compactNumber($0.total) } ?? (app.status?.memory == true ? "–" : "Off"),
                 line: memoryProblem ? "not answering" : app.status?.memory == true ? "memories" : "memory",
                 tone: memoryProblem ? Palette.error : app.status?.memory == true ? Palette.ok : Palette.dim)
            fact(icon: "book.closed", value: "\(app.status?.skills ?? 0)", line: "skills", tone: Palette.dim)
            Spacer(minLength: 0)
        }
        .padding(16)
        .garyGlass(16)
    }

    private func fact(icon: String, value: String, line: String, tone: Color) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 5) {
                Image(systemName: icon).font(.system(size: 12)).foregroundStyle(Palette.muted)
                Text(value).font(Typeface.mono(14, .medium, relativeTo: .subheadline))
            }
            HStack(spacing: 5) {
                Circle().fill(tone).frame(width: 6, height: 6)
                Text(line).font(Typeface.chip).foregroundStyle(Palette.muted)
            }
        }
        .accessibilityElement(children: .combine)
    }

    private var recent: some View {
        let shown = sessions.filter { filter == "all" ? true : filter == "jobs" ? isJobSession($0.title) : !isJobSession($0.title) }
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
                        Circle().fill(Palette.agent(app.agent(session.agentID))).frame(width: 7, height: 7)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(sessionTitle(session.title, id: session.id)).font(Typeface.callout).lineLimit(1)
                            Text(modelLabel(session.model)).font(Typeface.chip).foregroundStyle(Palette.dim)
                        }
                        Spacer()
                        if session.running == true {
                            Chip(text: "running", tone: .running)
                        } else if isJobSession(session.title) {
                            Chip(text: "job", tone: .planned)
                        } else {
                            Text(ago(session.updatedAt)).font(Typeface.chip).foregroundStyle(Palette.dim)
                        }
                    }
                    .padding(.vertical, 8)
                    .padding(.horizontal, 12)
                    .garyCard(12)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
        }
    }

    private func load() async {
        // what this phone kept first: nothing starts empty
        if let kept = app.kept {
            if sessions.isEmpty, let list = try? await kept.sessions(limit: 30) { sessions = list }
            if usage == nil { usage = try? await kept.usage(days: 31) }
            if jobs.isEmpty, let list = try? await kept.jobs() { jobs = list }
            if memory == nil { memory = try? await kept.memoryStats() }
            if app.config == nil { app.config = try? await kept.config() }
        }
        guard let client = app.client else { return }
        async let freshSessions = try? client.sessions(limit: 30)
        async let freshUsage = try? client.usage(days: 31)
        async let freshJobs = try? client.jobs()
        if let list = await freshSessions { sessions = list }
        if let fresh = await freshUsage {
            usage = fresh
            app.plan = fresh.plan?.windows ?? []
        }
        if let list = await freshJobs { jobs = list }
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
    @ObservationIgnored weak var app: AppModel?

    init() {
        text = Drafts().load(Drafts.home)
    }

    var client: GaryClient? { app?.client }
    var thumbnails: ThumbnailCache? { app?.thumbnails }
    var attachLocked: Bool { false }
    var canSend: Bool {
        !uploading && (!text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || !readyFiles.isEmpty)
    }

    func keepDraft() {
        Drafts().save(Drafts.home, text)
    }

    /// Open a new chat that sends this at once; Home's composer is empty again.
    func send() {
        guard canSend, let app else { return }
        app.startChat(text: text.trimmingCharacters(in: .whitespacesAndNewlines), files: files.filter { $0.state == .ready })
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
    @FocusState private var focused: Bool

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
                .background(RoundedRectangle(cornerRadius: 9).fill(Palette.error.opacity(0.1)))
                .contentShape(Rectangle())
                .onTapGesture { composer.problem = nil }
            }
            HStack(alignment: .bottom, spacing: 8) {
                AttachButton(tray: composer)
                TextField("Ask Gary, or give him a job", text: $composer.text, axis: .vertical)
                    .font(Typeface.body)
                    .lineLimit(1...6)
                    .focused($focused)
                    .padding(.vertical, 8)
                    .accessibilityIdentifier("home-composer")
                Button {
                    focused = false
                    composer.send()
                } label: {
                    Image(systemName: "arrow.up")
                        .font(.system(size: 16, weight: .bold))
                        .foregroundStyle(Color(hex: 0x1a120c))
                        .frame(width: 38, height: 38)
                        .background(Circle().fill(Palette.whiteButton))
                        .opacity(composer.canSend ? 1 : 0.4)
                }
                .disabled(!composer.canSend)
                .accessibilityLabel("Send")
                .accessibilityIdentifier("home-send")
            }
        }
        .padding(12)
        .garyGlass(20)
        // what is typed stays when Home is left and opened again
        .onChange(of: composer.text) { _, _ in composer.keepDraft() }
        .onChange(of: app.keyboardDismissals) { _, _ in focused = false }
        .onDisappear { focused = false }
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

/// What runs now, the last job runs and the next ones.
struct RunningCard: View {
    let sessions: [SessionSummary]
    let jobs: [Job]
    @Environment(AppModel.self) private var app

    var body: some View {
        let running = Set(app.status?.runningTurns ?? [])
        let live = sessions.filter { running.contains($0.id) || $0.running == true }
        let upcoming = jobs.filter { $0.enabled && $0.nextRunAt != nil }.sorted { ($0.nextRunAt ?? 0) < ($1.nextRunAt ?? 0) }.prefix(3)
        let recent = jobs.filter { $0.lastRun != nil }.sorted { ($0.lastRun?.startedAt ?? 0) > ($1.lastRun?.startedAt ?? 0) }.prefix(2)
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                SectionLabel(text: "Running now")
                Spacer()
                Chip(text: live.isEmpty ? "idle" : "\(live.count) active", tone: live.isEmpty ? .plain : .running)
            }
            if live.isEmpty {
                Text("Nothing is running. Gary is waiting.").font(Typeface.small).foregroundStyle(Palette.muted)
            }
            ForEach(live) { session in
                Button {
                    app.open(session: session.id)
                } label: {
                    HStack(spacing: 8) {
                        ProgressView().tint(Palette.orange).controlSize(.small)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(sessionTitle(session.title, id: session.id)).font(Typeface.callout).lineLimit(1)
                            Text("\(modelLabel(session.model)) is answering").font(Typeface.chip).foregroundStyle(Palette.dim)
                        }
                        Spacer()
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
            if !jobs.isEmpty { Rectangle().fill(Palette.line).frame(height: 1) }
            ForEach(Array(recent)) { job in
                HStack(spacing: 8) {
                    if let run = job.lastRun { RunStatus(run: run) }
                    Text(job.name).font(Typeface.small).lineLimit(1)
                    Spacer()
                    Text(ago(job.lastRun?.startedAt ?? 0)).font(Typeface.chip).foregroundStyle(Palette.dim)
                }
            }
            ForEach(Array(upcoming)) { job in
                HStack(spacing: 8) {
                    Circle().strokeBorder(Palette.planned, lineWidth: 1.5).frame(width: 10, height: 10)
                    Text(job.name).font(Typeface.small).lineLimit(1)
                    Spacer()
                    Text(until(job.nextRunAt ?? 0)).font(Typeface.chip).foregroundStyle(Palette.dim)
                }
            }
            if jobs.isEmpty {
                Text("No jobs scheduled.").font(Typeface.small).foregroundStyle(Palette.dim)
            }
        }
        .padding(16)
        .garyGlass(16)
    }
}

/// "Usage this month": one strip of small day squares (max 14 pt) and the facts on one row.
struct MonthCard: View {
    let usage: Usage?

    var body: some View {
        let grid = monthGrid(usage?.monthDaily ?? usage?.daily ?? [])
        let top = (usage?.monthByModel ?? usage?.byModel)?.first?.model
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .firstTextBaseline) {
                SectionLabel(text: "Usage this month")
                Text(compactNumber(usage?.month?.totalTokens ?? grid.total))
                    .font(Typeface.mono(16, .medium, relativeTo: .headline))
                    .foregroundStyle(Palette.orangeLight)
            }
            MonthStrip(grid: grid)
            HStack(spacing: 10) {
                Text("\(grid.used) of \(grid.days.filter { !$0.future }.count) days").font(Typeface.chip)
                if let peak = grid.peak { Text("peak \(peak.date). · \(compactNumber(peak.tokens))").font(Typeface.chip) }
                if let top { Text(modelLabel(top)).font(Typeface.chip).lineLimit(1) }
            }
            .foregroundStyle(Palette.dim)
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .garyGlass(16)
        .accessibilityElement(children: .combine)
    }
}

struct MonthStrip: View {
    let grid: MonthGrid

    var body: some View {
        GeometryReader { proxy in
            let gap: CGFloat = 3
            let count = CGFloat(max(grid.days.count, 1))
            let fits = (proxy.size.width - gap * (count - 1)) / count
            // one row when a square can be 6 pt or more, else two even rows
            let rows = fits >= 6 ? 1 : 2
            let perRow = Int((count / CGFloat(rows)).rounded(.up))
            let cell = min(14, (proxy.size.width - gap * CGFloat(perRow - 1)) / CGFloat(perRow))
            VStack(alignment: .leading, spacing: gap) {
                ForEach(0..<rows, id: \.self) { row in
                    HStack(spacing: gap) {
                        ForEach(grid.days.dropFirst(row * perRow).prefix(perRow)) { day in
                            RoundedRectangle(cornerRadius: 2)
                                .fill(fill(day))
                                .overlay {
                                    if day.future {
                                        RoundedRectangle(cornerRadius: 2).strokeBorder(Palette.line2, lineWidth: 1)
                                    } else if day.today {
                                        RoundedRectangle(cornerRadius: 2).strokeBorder(Palette.orangeLight, lineWidth: 1)
                                    }
                                }
                                .frame(width: cell, height: cell)
                        }
                    }
                }
            }
        }
        .frame(height: 30)
        .accessibilityLabel("Tokens per day this month")
    }

    private func fill(_ day: MonthCell) -> Color {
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
