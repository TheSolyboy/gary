import GaryKit
import SwiftUI

/// The side bar: search and New chat, the desktop rail's pages (Home, Jobs, Skills, Learning,
/// Memory, Artifacts), the orchestrator, every chat (Pinned, Today, Yesterday, Earlier; swipe to pin, fork or delete,
/// or a long press for its menu), and at the bottom Settings, the connection and the Claude plan.
struct SideBar: View {
    /// How much of the pixel-wave edge shows: 1 while the bar is out, 0 once it is closed, so
    /// the edge leaves with the bar instead of staying over the chat.
    var edge: Double = 1

    @Environment(AppModel.self) private var app
    @State private var sessions: [SessionSummary] = []

    /// Job chats live on the Jobs page; a search still finds them.
    private var listed: [SessionSummary] { query.isEmpty ? sessions.filter { !$0.isJob } : sessions }
    @State private var query = ""
    @State private var problem: String?
    @State private var loaded = false
    @State private var jobs: [Job]?
    @State private var deleting: SessionSummary?
    @State private var renaming: SessionSummary?
    @State private var newTitle = ""
    @FocusState private var searching: Bool

    var body: some View {
        VStack(spacing: 0) {
            search
            List {
                newChatRow
                pageRow(.home, "Home", icon: "house", id: "sidebar-home")
                pageRow(.jobs, "Jobs", icon: "clock.arrow.circlepath", id: "sidebar-jobs", count: jobs?.count,
                        alert: jobs?.contains(where: { $0.lastRun?.status == "error" }) == true)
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
                if let problem {
                    NoteRow(icon: "exclamationmark.triangle", text: problem, error: true)
                        .listRowBackground(Color.clear)
                        .listRowSeparator(.hidden)
                        .onTapGesture { self.problem = nil }
                }
                ForEach(groupSessions(listed)) { group in
                    Section {
                        ForEach(group.sessions) { session in
                            row(session)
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
            await loadJobs()
            await app.refreshPlan()
            await app.refreshStatus()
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

    /// One of the desktop rail's pages, pushed over the chat.
    private func pageRow(
        _ page: AppPage, _ title: String, icon: String, id: String, count: Int? = nil, alert: Bool = false,
        note: String? = nil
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
        .accessibilityLabel(count.map { "\(title), \($0)" } ?? title)
        .accessibilityIdentifier(id)
    }

    /// The page on screen, kept by show() for the side bar's highlight.
    private var openPage: AppPage? { app.shownPage }

    private func row(_ session: SessionSummary) -> some View {
        let agent = app.agent(session.agentID)
        let current = app.route == .session(session.id)
        return Button {
            app.open(session: session.id)
        } label: {
            HStack(alignment: .center, spacing: 10) {
                Circle().fill(Palette.agent(agent)).frame(width: 7, height: 7)
                VStack(alignment: .leading, spacing: 2) {
                    Text(sessionTitle(session.title, id: session.id))
                        .font(Typeface.sans(15, current ? .semibold : .regular, relativeTo: .body))
                        .lineLimit(1)
                    if let snippet = session.snippet, !snippet.isEmpty {
                        Text(snippet).font(Typeface.small).foregroundStyle(Palette.muted).lineLimit(1)
                    }
                }
                Spacer(minLength: 4)
                // Gary wrote there by himself and it was not opened since
                if session.orchestrator == true, session.unread == true, !current {
                    Circle().fill(Palette.orange).frame(width: 7, height: 7)
                        .accessibilityLabel("Unread")
                }
                if session.running == true {
                    Chip(text: "running", tone: .running)
                } else if isJobSession(session.title) {
                    Chip(text: "job", tone: .planned)
                } else {
                    Text(ago(session.updatedAt)).font(Typeface.chip).foregroundStyle(Palette.dim)
                }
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
        .listRowBackground(Color.clear)
        .listRowSeparator(.hidden)
        .listRowInsets(EdgeInsets(top: 1, leading: 8, bottom: 1, trailing: 8))
        .swipeActions(edge: .trailing, allowsFullSwipe: false) {
            Button(role: .destructive) {
                deleting = session
            } label: {
                Label("Delete", systemImage: "trash")
            }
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
        .contextMenu {
            if (app.health?.api ?? 1) >= 21 {
                Button {
                    newTitle = session.title
                    renaming = session
                } label: {
                    Label("Rename", systemImage: "pencil")
                }
            }
            pinItem(session)
            forkItem(session)
            Button(role: .destructive) {
                deleting = session
            } label: {
                Label("Delete", systemImage: "trash")
            }
        }
        .accessibilityAddTraits(current ? .isSelected : [])
        .accessibilityIdentifier(session.orchestrator == true ? "session-main" : "session-row")
    }

    /// Pin or Unpin; not there for the orchestrator, which stands first anyway.
    @ViewBuilder
    private func pinItem(_ session: SessionSummary) -> some View {
        if session.orchestrator != true {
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
        if !loaded, query.isEmpty, let kept = try? await app.kept?.sessions(limit: 60, query: nil) {
            sessions = kept
            loaded = true
        }
        guard let client = app.client else { return }
        do {
            sessions = try await client.sessions(limit: 60, query: query)
            problem = nil
            app.online = true
        } catch {
            // kept chats stay on screen without an error; with nothing to show, say why
            if sessions.isEmpty { problem = (error as? ApiError)?.message ?? error.localizedDescription }
            app.noteFailure(error)
        }
        loaded = true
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
