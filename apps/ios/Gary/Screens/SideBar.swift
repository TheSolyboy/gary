import GaryKit
import SwiftUI
import UIKit

/// The side bar: search and New chat, the desktop rail's pages (Home, Orchestrators, Jobs, Skills,
/// Learning, Memory, Artifacts), the owner's chats (Pinned, Today, Yesterday, Earlier; swipe to pin,
/// fork or delete, or a long press for its menu), and at the bottom Settings, the connection and the
/// Claude plan. The orchestrators and their sessions are not among the chats; a search finds them.
/// A Gary below API 40 has one: its own row under Home, and its sessions as a group.
struct SideBar: View {
    /// How much of the pixel-wave edge shows: 1 while the bar is out, 0 once it is closed, so
    /// the edge leaves with the bar instead of staying over the chat.
    var edge: Double = 1

    @Environment(AppModel.self) private var app
    @State private var sessions: [SessionSummary] = []

    /// Gary's own chat, from the last list without a search: his row stays while one is typed.
    @State private var main: SessionSummary?
    /// Every session Gary made is listed, not the first few.
    @State private var allMade = false
    @State private var query = ""
    @State private var problem: String?
    @State private var loaded = false
    @State private var jobs: [Job]?
    @State private var deleting: SessionSummary?
    @State private var renaming: SessionSummary?
    @State private var newTitle = ""
    @FocusState private var searching: Bool
    /// The chats whose forks are folded away on this iPhone, their ids with spaces between.
    @AppStorage("gary.forks.folded") private var foldedIDs = ""

    var body: some View {
        // job chats live on the Jobs page; a search still finds them
        let bar = sideBarChats(sessions, searching: !query.isEmpty, api: app.health?.api)
        VStack(spacing: 0) {
            search
            List {
                // while a search is typed only what it finds is here: under the pages it would be
                // behind the keyboard
                if query.isEmpty {
                    newChatRow
                    pages(bar)
                }
                if let problem {
                    NoteRow(icon: "exclamationmark.triangle", text: problem, error: true)
                        .listRowBackground(Color.clear)
                        .listRowSeparator(.hidden)
                        .onTapGesture { self.problem = nil }
                }
                if !bar.made.isEmpty { madeGroup(bar) }
                ForEach(bar.groups) { group in
                    Section {
                        ForEach(group.families) { family in
                            row(family.head, forks: family.forks.count)
                            ForEach(family.shown(folded: folded.contains(family.id), current: openID)) { fork in
                                row(fork, isFork: true)
                            }
                        }
                    } header: {
                        Text(group.title)
                            .font(Typeface.label)
                            .foregroundStyle(Palette.dim)
                    }
                }
                if loaded && sessions.isEmpty && problem == nil {
                    Text(query.isEmpty ? "No chats yet. Your first message starts one." : "No chat matches \"\(query)\".")
                        .font(Typeface.small)
                        .foregroundStyle(Palette.muted)
                        .listRowBackground(Color.clear)
                        .listRowSeparator(.hidden)
                }
            }
            .listStyle(.plain)
            .scrollContentBackground(.hidden)
            .scrollDismissesKeyboard(.immediately)
            .refreshable { await load() }
            footer
        }
        .foregroundStyle(Palette.text)
        .background {
            ZStack {
                Palette.ground
                DitherGlow(field: .sidebar)
            }
            .ignoresSafeArea()
        }
        // the bar's edge dissolves into the chat beside it in a rolling wave of pixels
        .overlay(alignment: .trailing) {
            DitherEdge(color: Palette.ground, live: edge > 0)
                .frame(width: 24)
                .offset(x: 24)
                .opacity(edge)
                .ignoresSafeArea()
        }
        .task(id: query) {
            if !query.isEmpty { try? await Task.sleep(for: .milliseconds(300)) }
            guard !Task.isCancelled else { return }
            await load()
        }
        .task(id: app.sidebarOpen) {
            guard app.sidebarOpen else {
                searching = false
                return
            }
            await load()
            await app.loadConfig()  // whether the orchestrators are on
            await loadJobs()
            await app.refreshPlan()
            await app.refreshStatus()
            // while the bar is out the marks follow what the chats do
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(4))
                guard !Task.isCancelled, UIApplication.shared.applicationState == .active else { continue }
                await load()
            }
        }
        .alert(
            "Rename chat", isPresented: Binding(get: { renaming != nil }, set: { if !$0 { renaming = nil } }),
            presenting: renaming
        ) { session in
            TextField("Title", text: $newTitle)
            Button("Cancel", role: .cancel) { renaming = nil }
            Button("Save") { Task { await rename(session, newTitle) } }
        }
        .confirmationDialog(
            "Delete this chat?", isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } }),
            titleVisibility: .visible, presenting: deleting
        ) { session in
            Button("Delete", role: .destructive) { Task { await delete(session) } }
        } message: { session in
            Text(deleteWords(session))
        }
    }

    private func deleteWords(_ session: SessionSummary) -> String {
        let words = "\"\(sessionTitle(session.title, id: session.id))\" and its messages are removed. Memories made from it stay."
        return session.orchestrator == true ? words + " A new, empty one takes its place." : words
    }

    // --- the parts -----------------------------------------------------------------------------

    private var search: some View {
        HStack(spacing: 8) {
            Image(systemName: "magnifyingglass").font(.system(size: 14)).foregroundStyle(Palette.dim)
            TextField("Search chats", text: $query)
                .font(Typeface.callout)
                .focused($searching)
                .submitLabel(.search)
                .autocorrectionDisabled()
                .accessibilityIdentifier("sidebar-search")
            if !query.isEmpty {
                Button {
                    query = ""
                } label: {
                    Image(systemName: "xmark.circle.fill").foregroundStyle(Palette.dim)
                }
                .accessibilityLabel("Clear search")
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 10)
        .background(RoundedRectangle(cornerRadius: Corners.of(12)).fill(Palette.hi.opacity(0.06)))
        .overlay(RoundedRectangle(cornerRadius: Corners.of(12)).strokeBorder(Palette.line, lineWidth: 1))
        .padding(.horizontal, 14)
        .padding(.top, 10)
        .padding(.bottom, 6)
    }

    private var newChatRow: some View {
        Button {
            app.newChat()
        } label: {
            HStack(spacing: 10) {
                Image(systemName: "square.and.pencil")
                    .font(.system(size: 15, weight: .semibold))
                    .frame(width: 22)
                Text("New chat").font(Typeface.sans(15, .semibold, relativeTo: .body))
                Spacer()
            }
            .foregroundStyle(ButtonPart.main.foreground)
            .padding(.vertical, 10)
            .padding(.horizontal, 12)
            .background { ButtonGround(part: .main, corner: 12) }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .listRowBackground(Color.clear)
        .listRowSeparator(.hidden)
        .listRowInsets(EdgeInsets(top: 4, leading: 14, bottom: 6, trailing: 14))
        .accessibilityIdentifier("sidebar-new-chat")
    }

    @ViewBuilder
    private func pages(_ bar: SideBarChats) -> some View {
        pageRow(.home, "Home", icon: "house", id: "sidebar-home")
        if hasOrchestrators(app.health?.api) {
            if app.canOrchestrate {
                pageRow(.orchestrators, "Orchestrators", icon: "square.stack.3d.up", id: "sidebar-orchestrators",
                        fresh: app.openOrchestrators.filter(\.mark.unseen).count, waiting: app.orchestratorsWaiting)
            }
        } else if let main {
            mainRow(main)
        }
        pageRow(.jobs, "Jobs", icon: "clock.arrow.circlepath", id: "sidebar-jobs", count: jobs?.count,
                alert: jobs?.contains(where: { $0.lastRun?.status == "error" }) == true, fresh: bar.jobsNew)
        pageRow(.skills, "Skills", icon: "book.closed", id: "sidebar-skills", count: app.status?.skills)
        pageRow(.learning, "Learning", icon: "graduationcap", id: "sidebar-learning")
        pageRow(.memory, "Memory", icon: "circle.hexagongrid", id: "sidebar-memory",
                note: app.status?.memory == false ? "off" : nil)
        pageRow(.artifacts, "Artifacts", icon: "square.on.square", id: "sidebar-artifacts",
                count: app.status?.artifacts)
            .padding(.bottom, app.canTheme ? 0 : 6)
        // a Gary below API 24 has no themes: the row is left out, as on the desktop
        if app.canTheme {
            pageRow(.themes, "Themes", icon: "paintpalette", id: "sidebar-themes")
                .padding(.bottom, 6)
        }
    }

    /// Gary's own page (docs/design/orchestrator.md): his Quiff with the state of his chat, and how
    /// many of his sessions wait on the owner.
    private func mainRow(_ session: SessionSummary) -> some View {
        let name = app.mainAgent.name
        let mark = chatMark(session)
        let waiting = app.crews[session.id]?.waiting.count ?? sessions.filter { $0.isMade && chatMark($0) == .waiting }.count
        return Button {
            app.open(session: session.id)
        } label: {
            HStack(spacing: 10) {
                StateMark(mark: mark, made: true).frame(width: 22)
                Text(name).font(Typeface.sans(15, mark.unseen ? .semibold : .medium, relativeTo: .body))
                Spacer()
                if waiting > 0 { WaitingBadge(count: waiting) }
                Image(systemName: "chevron.right").font(.system(size: 11, weight: .semibold)).foregroundStyle(Palette.dim)
            }
            .padding(.vertical, 9)
            .padding(.horizontal, 12)
            .garyCard(12, selected: app.route == .session(session.id) && app.path.isEmpty)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .listRowBackground(Color.clear)
        .listRowSeparator(.hidden)
        .listRowInsets(EdgeInsets(top: 2, leading: 14, bottom: 2, trailing: 14))
        .contextMenu {
            forkItem(session)
            Button(role: .destructive) {
                deleting = session
            } label: {
                Label("Delete", systemImage: "trash")
            }
        }
        .accessibilityLabel(mainRowLabel(name: name, waiting: waiting, mark: mark))
        .accessibilityIdentifier("session-main")
    }

    /// The sessions Gary made, as the desktop's Jobs group: how many are new, the first few, and
    /// the rest on a tap.
    private func madeGroup(_ bar: SideBarChats) -> some View {
        Section {
            ForEach(allMade ? bar.made : Array(bar.made.prefix(madeShown))) { session in
                row(session)
            }
            if bar.made.count > madeShown {
                Button(allMade ? "Fewer" : "\(bar.made.count - madeShown) more") { allMade.toggle() }
                    .font(Typeface.small)
                    .foregroundStyle(Palette.muted)
                    .buttonStyle(.plain)
                    .listRowBackground(Color.clear)
                    .listRowSeparator(.hidden)
                    .listRowInsets(EdgeInsets(top: 4, leading: 48, bottom: 6, trailing: 8))
                    .accessibilityIdentifier("made-more")
            }
        } header: {
            HStack(spacing: 6) {
                Text(app.mainAgent.name).foregroundStyle(Palette.dim)
                if bar.madeNew > 0 {
                    Text("\(bar.madeNew) new").foregroundStyle(Palette.ok)
                        .accessibilityIdentifier("made-new")
                }
            }
            .font(Typeface.label)
        }
    }

    /// One of the desktop rail's pages, pushed over the chat. `fresh`: results there not seen yet;
    /// `waiting`: how many there wait on the owner.
    private func pageRow(
        _ page: AppPage, _ title: String, icon: String, id: String, count: Int? = nil, alert: Bool = false,
        note: String? = nil, fresh: Int = 0, waiting: Int = 0
    ) -> some View {
        let current = app.path.count == 1 && openPage == page
        return Button {
            app.show(page)
        } label: {
            HStack(spacing: 10) {
                Image(systemName: icon)
                    .font(.system(size: 15))
                    .foregroundStyle(Palette.orange)
                    .frame(width: 22)
                Text(title).font(Typeface.sans(15, .medium, relativeTo: .body))
                Spacer()
                if let note { Chip(text: note) }
                if fresh > 0 { Chip(text: "\(fresh) new", tone: .ok) }
                if waiting > 0 { WaitingBadge(count: waiting) }
                if let count {
                    Text("\(count)")
                        .font(Typeface.dot(14, relativeTo: .caption))
                        .foregroundStyle(Palette.muted)
                }
                if alert {
                    Circle().fill(Palette.error).frame(width: 6, height: 6)
                }
                Image(systemName: "chevron.right").font(.system(size: 11, weight: .semibold)).foregroundStyle(Palette.dim)
            }
            .padding(.vertical, 9)
            .padding(.horizontal, 12)
            .garyCard(12, selected: current)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .listRowBackground(Color.clear)
        .listRowSeparator(.hidden)
        .listRowInsets(EdgeInsets(top: 2, leading: 14, bottom: 2, trailing: 14))
        .accessibilityLabel(pageLabel(title, count: count, waiting: waiting, fresh: fresh))
        .accessibilityIdentifier(id)
    }

    private func pageLabel(_ title: String, count: Int?, waiting: Int, fresh: Int) -> String {
        var parts = [title]
        if let count { parts.append("\(count)") }
        if waiting > 0 { parts.append("\(waiting) waiting on you") }
        if fresh > 0 { parts.append("\(fresh) new") }
        return parts.joined(separator: ", ")
    }

    /// The page on screen, kept by show() for the side bar's highlight.
    private var openPage: AppPage? { app.shownPage }

    private var folded: Set<String> { Set(foldedIDs.split(separator: " ").map(String.init)) }

    private var openID: String? {
        if case .session(let id) = app.route { id } else { nil }
    }

    private func fold(_ id: String) {
        var ids = foldedIDs.split(separator: " ").map(String.init)
        if ids.contains(id) { ids.removeAll { $0 == id } } else { ids.append(id) }
        withAnimation(.snappy(duration: 0.2)) { foldedIDs = ids.suffix(200).joined(separator: " ") }
    }

    /// The chevron of a chat with forks under it.
    private func foldButton(_ session: SessionSummary, forks: Int) -> some View {
        let shut = folded.contains(session.id)
        return Button {
            fold(session.id)
        } label: {
            Image(systemName: "chevron.right")
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(Palette.dim)
                .rotationEffect(.degrees(shut ? 0 : 90))
                .frame(width: 34, height: 34)
                .contentShape(Rectangle())
        }
        .buttonStyle(.borderless)
        .accessibilityLabel("\(forks == 1 ? "The fork" : "The \(forks) forks") of \(sessionTitle(session.title, id: session.id))")
        .accessibilityValue(shut ? "Folded" : "Shown")
        .accessibilityIdentifier("session-forks")
    }

    private func row(_ session: SessionSummary, forks: Int = 0, isFork: Bool = false) -> some View {
        HStack(spacing: 0) {
            chatRow(session)
            if forks > 0 { foldButton(session, forks: forks) }
        }
        .listRowBackground(Color.clear)
        .listRowSeparator(.hidden)
        .listRowInsets(EdgeInsets(top: 1, leading: isFork ? 30 : 8, bottom: 1, trailing: 8))
        .overlay(alignment: .leading) {
            if isFork { Rectangle().fill(Palette.line).frame(width: 1).offset(x: -8) }
        }
        .swipeActions(edge: .trailing, allowsFullSwipe: false) {
            deleteItem(session)
        }
        .swipeActions(edge: .leading) {
            pinItem(session).tint(Palette.orange)
            // a swipe offers Fork only when it can be pressed; the menu says why when it cannot
            if let offer = forkOffer(session, api: app.health?.api), offer.why == nil {
                Button {
                    Task { await fork(session) }
                } label: {
                    Label("Fork", systemImage: "arrow.triangle.branch")
                }
                .tint(Palette.planned)
            }
        }
    }

    private func chatRow(_ session: SessionSummary) -> some View {
        let agent = app.agent(session.agentID)
        let current = app.route == .session(session.id)
        let mark = chatMark(session)
        return Button {
            app.open(session: session.id)
        } label: {
            HStack(alignment: .center, spacing: 10) {
                StateMark(mark: mark, made: session.isMade)
                VStack(alignment: .leading, spacing: 2) {
                    Text(sessionTitle(session.title, id: session.id))
                        .font(Typeface.sans(15, current || mark.unseen ? .semibold : .regular, relativeTo: .body))
                        .lineLimit(1)
                    if let snippet = session.snippet, !snippet.isEmpty {
                        Text(snippet).font(Typeface.small).foregroundStyle(Palette.muted).lineLimit(1)
                    }
                }
                Spacer(minLength: 4)
                // whose it is: always on Gary's, and on a chat with another agent
                let named = session.isMade || session.orchestrator == true || agent.id != app.mainAgent.id
                if let maker = session.orchestratorRef {
                    OrchestratorTag(name: maker.name)
                } else if session.orchestrator == true {
                    Chip(text: "orchestrator", tone: .planned)
                } else if named {
                    AgentTag(agent: agent)
                }
                RowEnd(session: session, tight: named)
            }
            .padding(.vertical, CGFloat(spaced(8, .listRow, Look.shared.paint.theme)))
            .padding(.horizontal, 10)
            .background {
                if current {
                    RoundedRectangle(cornerRadius: Corners.of(10)).fill(Palette.orange.opacity(0.16))
                        .overlay(RoundedRectangle(cornerRadius: Corners.of(10)).strokeBorder(Palette.orange.opacity(0.3), lineWidth: 1))
                }
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .contextMenu {
            if (app.health?.api ?? 1) >= 21, session.orchestrator != true {
                Button {
                    newTitle = session.title
                    renaming = session
                } label: {
                    Label("Rename", systemImage: "pencil")
                }
            }
            pinItem(session)
            forkItem(session)
            deleteItem(session)
        }
        .accessibilityAddTraits(current ? .isSelected : [])
        .accessibilityValue(mark.label ?? "")
        .accessibilityIdentifier("session-row")
    }

    /// Delete; not for an orchestrator a search found: that is asked on its own page, since its
    /// sessions go with it.
    @ViewBuilder
    private func deleteItem(_ session: SessionSummary) -> some View {
        if session.orchestrator != true {
            Button(role: .destructive) {
                deleting = session
            } label: {
                Label("Delete", systemImage: "trash")
            }
        }
    }

    /// Pin or Unpin; not there for an orchestrator or one of its sessions, which are in no list
    /// (before API 40 its sessions were).
    @ViewBuilder
    private func pinItem(_ session: SessionSummary) -> some View {
        if session.orchestrator != true, session.orchestratorRef == nil {
            Button {
                Task { await pin(session, !(session.pinned ?? false)) }
            } label: {
                Label(session.pinned == true ? "Unpin" : "Pin", systemImage: session.pinned == true ? "pin.slash" : "pin")
            }
        }
    }

    /// Fork in a chat's menu (docs/design/fork.md): the whole chat into a new one, which opens.
    /// Not there for a session the daemon will not fork or an older daemon; disabled, with the
    /// reason under it, while a turn runs or before any answer.
    @ViewBuilder
    private func forkItem(_ session: SessionSummary) -> some View {
        if let offer = forkOffer(session, api: app.health?.api) {
            if let why = offer.why {
                Button {} label: {
                    Text("Fork")
                    Text(why)
                    Image(systemName: "arrow.triangle.branch")
                }
                .disabled(true)
                .accessibilityIdentifier("session-fork")
            } else {
                Button {
                    Task { await fork(session) }
                } label: {
                    Label("Fork", systemImage: "arrow.triangle.branch")
                }
                .accessibilityIdentifier("session-fork")
            }
        }
    }

    private var footer: some View {
        VStack(alignment: .leading, spacing: 10) {
            Rectangle().fill(Palette.line2).frame(height: 1)
            Button {
                app.show(.settings)
            } label: {
                HStack(spacing: 10) {
                    Image(systemName: "gearshape").font(.system(size: 16)).frame(width: 22)
                    Text("Settings").font(Typeface.sans(15, .medium, relativeTo: .body))
                    Spacer()
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("sidebar-settings")
            HStack(spacing: 7) {
                Circle().fill(app.online ? Palette.ok : Palette.error).frame(width: 7, height: 7)
                Text(app.online ? "online" : "offline").font(Typeface.chip).foregroundStyle(Palette.muted)
                Text(host).font(Typeface.chip).foregroundStyle(Palette.dim).lineLimit(1).truncationMode(.middle)
            }
            .accessibilityElement(children: .combine)
            if case .session = app.route, !planRow.isEmpty {
                PlanStrip(windows: planRow)
            }
        }
        .padding(.horizontal, 18)
        .padding(.top, 2)
        .padding(.bottom, 12)
    }

    /// The Claude plan's 5-hour and week windows, shown under the connection inside a chat.
    private var planRow: [PlanStrip.Item] {
        var items: [PlanStrip.Item] = []
        for (label, key) in [("5h", "five_hour"), ("Week", "seven_day")] {
            if let window = app.plan.first(where: { $0.key == key }) {
                items.append(PlanStrip.Item(label: label, window: window))
            }
        }
        return items
    }

    private var host: String {
        guard let url = app.connection?.url else { return "" }
        return URL(string: url)?.host ?? url
    }

    // --- calls ---------------------------------------------------------------------------------

    private func load() async {
        // the chats as they were last time first (no wait, no empty list), then fresh ones
        if !loaded, query.isEmpty, let kept = try? await app.kept?.sessions(limit: 60, query: nil, families: true) {
            take(kept)
            loaded = true
        }
        guard let client = app.client else { return }
        do {
            let asked = query
            let found = try await client.sessions(limit: 60, query: asked, families: true)
            guard asked == query else { return }  // typed on meanwhile: that search has its own answer
            take(found)
            problem = nil
            app.online = true
            if hasOrchestrators(app.health?.api) {
                await app.refreshOrchestrators()
            } else {
                await app.refreshCrew()
            }
        } catch {
            // kept chats stay on screen without an error; with nothing to show, say why
            if sessions.isEmpty { problem = (error as? ApiError)?.message ?? error.localizedDescription }
            app.noteFailure(error)
        }
        loaded = true
    }

    private func take(_ found: [SessionSummary]) {
        if found != sessions { sessions = found }
        guard query.isEmpty else { return }
        main = hasOrchestrators(app.health?.api) ? nil : splitMain(found).main
        app.mainID = main?.id
    }

    private func loadJobs() async {
        if jobs == nil, let kept = try? await app.kept?.jobs() { jobs = kept }
        guard let client = app.client else { return }
        if let found = try? await client.jobs() { jobs = found }
    }

    private func pin(_ session: SessionSummary, _ pinned: Bool) async {
        guard let client = app.client else { return }
        do {
            _ = try await client.pinSession(session.id, pinned: pinned)
            app.forget("/v1/sessions")
            await load()
        } catch {
            problem = (error as? ApiError)?.message ?? error.localizedDescription
        }
    }

    private func fork(_ session: SessionSummary) async {
        if let failed = await app.fork(session: session.id) {
            problem = failed
            await load()
        }
    }

    private func rename(_ session: SessionSummary, _ title: String) async {
        renaming = nil
        let cleaned = title.split(whereSeparator: \.isWhitespace).joined(separator: " ")
        guard !cleaned.isEmpty, cleaned != session.title, let client = app.client else { return }
        do {
            _ = try await client.renameSession(session.id, title: cleaned)
            app.forget("/v1/sessions")
            app.forget("/v1/sessions/\(session.id)")
            app.sessionRenames += 1
            await load()
        } catch {
            problem = (error as? ApiError)?.message ?? error.localizedDescription
        }
    }

    private func delete(_ session: SessionSummary) async {
        deleting = nil
        guard let client = app.client else { return }
        do {
            try await client.deleteSession(session.id)
            app.forget("/v1/sessions")
            sessions.removeAll { $0.id == session.id }
            if app.route == .session(session.id) { app.newChat() }
        } catch {
            problem = (error as? ApiError)?.message ?? error.localizedDescription
        }
    }
}
