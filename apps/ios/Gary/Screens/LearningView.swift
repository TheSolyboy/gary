import GaryKit
import SwiftUI

/// Learning (from the side bar): what Gary learned and the log of every change, where the person
/// corrects it, as on the desktop. The rules in the prompt can be edited, retired and brought
/// back; any log entry can be undone where that is possible; Dream now. Nothing about learning is
/// announced anywhere else: this page is the place.
struct LearningView: View {
    @Environment(AppModel.self) private var app
    @State private var agent: String?
    @State private var data: LearningState?
    @State private var older: [LogEntry] = []
    @State private var problem: String?
    @State private var busy: String?
    @State private var editing: Lesson?
    @State private var sure: LogEntry?

    var body: some View {
        List {
            if let problem {
                NoteRow(icon: "exclamationmark.triangle", text: problem, error: true)
                    .listRowBackground(Palette.error.opacity(0.08))
                    .onTapGesture { self.problem = nil }
                    .accessibilityIdentifier("learning-problem")
            }
            if let data {
                agentPicker(data)
                rules(data)
                dreaming(data)
                log(data)
            } else if problem == nil {
                HStack(spacing: 8) {
                    ProgressView().tint(Palette.orange)
                    Text("Reading what Gary learned…").font(Typeface.small).foregroundStyle(Palette.muted)
                }
                .listRowBackground(Color.clear)
            }
        }
        .listStyle(.insetGrouped)
        .garyScreen(covered: editing != nil)
        .navigationTitle("Learning")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if let data {
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        act("dream") { try await $0.dreamNow(agent: data.agent) }
                    } label: {
                        if data.dreaming || busy == "dream" {
                            ProgressView().tint(Palette.orange)
                        } else {
                            Label("Dream now", systemImage: "sparkles")
                        }
                    }
                    .disabled(data.dreaming || busy != nil)
                    .accessibilityIdentifier("dream-now")
                }
            }
        }
        .task(id: agent) { await load() }
        .refreshable { await load() }
        .sheet(item: $editing) { lesson in
            LessonEditor(lesson: lesson) { text in
                act("l\(lesson.id)") { try await $0.changeLesson(lesson.id, text: text) }
            }
        }
        .confirmationDialog(
            sure?.undoState.note == nil ? "Undo this change?" : "Undo anyway?",
            isPresented: Binding(get: { sure != nil }, set: { if !$0 { sure = nil } }),
            titleVisibility: .visible, presenting: sure
        ) { entry in
            Button("Undo", role: .destructive) { undo(entry) }
        } message: { entry in
            Text(entry.undoState.note ?? "An undo cannot be undone.")
        }
    }

    // --- the parts -----------------------------------------------------------------------------

    /// Every agent's learning is its own; the picker shows with one agent too.
    private func agentPicker(_ data: LearningState) -> some View {
        Section {
            Picker("Agent", selection: Binding(get: { data.agent }, set: { agent = $0 })) {
                ForEach(data.agents.isEmpty ? [LearningState.AgentRef(id: data.agent, name: app.agent(data.agent).name)] : data.agents) { ref in
                    Text(ref.name).tag(ref.id)
                }
            }
            .accessibilityIdentifier("learning-agent")
            if data.agents.count <= 1 {
                NavigationLink(value: AppPage.setting(.agents)) {
                    Text("Add an agent").font(Typeface.small).foregroundStyle(Palette.orange)
                }
            }
        }
        .listRowBackground(Palette.hi.opacity(0.05))
    }

    @ViewBuilder
    private func rules(_ data: LearningState) -> some View {
        let live = data.lessons.filter { $0.status != "retired" }
        let retired = data.lessons.filter { $0.status == "retired" }
        Section {
            if live.isEmpty {
                Text("No rules yet.").font(Typeface.small).foregroundStyle(Palette.muted)
            }
            ForEach(live) { lesson in
                LessonRow(lesson: lesson, busy: busy == "l\(lesson.id)", open: open)
                    .swipeActions(edge: .trailing) {
                        Button {
                            act("l\(lesson.id)") { try await $0.changeLesson(lesson.id, status: "retired") }
                        } label: {
                            Label("Retire", systemImage: "minus.circle")
                        }
                        .tint(Palette.planned)
                    }
                    .swipeActions(edge: .leading) {
                        Button { editing = lesson } label: { Label("Edit", systemImage: "pencil") }
                            .tint(Palette.orange)
                    }
                    .contextMenu {
                        Button { editing = lesson } label: { Label("Edit", systemImage: "pencil") }
                        Button {
                            act("l\(lesson.id)") { try await $0.changeLesson(lesson.id, status: "retired") }
                        } label: {
                            Label("Retire", systemImage: "minus.circle")
                        }
                    }
            }
        } header: {
            HStack {
                Text("Rules in the prompt")
                Spacer()
                Text("\(live.filter(\.inPrompt).count)").font(Typeface.chip)
            }
        } footer: {
            Text("New sessions start with these (\(data.capLine)). A rule you edit, retire or bring back is yours: dreaming leaves it alone. Swipe to edit or retire.")
        }
        .listRowBackground(Palette.hi.opacity(0.05))

        if !retired.isEmpty {
            Section {
                DisclosureGroup("Retired · \(retired.count)") {
                    ForEach(retired) { lesson in
                        VStack(alignment: .leading, spacing: 6) {
                            LessonRow(lesson: lesson, busy: busy == "l\(lesson.id)", open: open)
                            Button {
                                act("l\(lesson.id)") { try await $0.changeLesson(lesson.id, status: "active") }
                            } label: {
                                Label("Bring back", systemImage: "arrow.uturn.backward")
                                    .font(Typeface.small)
                            }
                            .buttonStyle(.borderless)
                        }
                    }
                }
                .accessibilityIdentifier("learning-retired")
            }
            .listRowBackground(Palette.hi.opacity(0.05))
        }
    }

    private func dreaming(_ data: LearningState) -> some View {
        Section {
            let on = data.settings?.dream ?? false
            Text(on
                ? "Every night at \(data.settings?.dreamAt ?? "03:30") Gary looks over the sessions since the last dream and tidies lessons, skills\(data.memory ? " and memory" : "")."
                : "Nightly dreaming is off.")
                .font(Typeface.small)
                .foregroundStyle(Palette.muted)
            NavigationLink(value: AppPage.setting(.learning)) {
                Text("Learning settings").font(Typeface.small)
            }
            if data.dreams.isEmpty {
                Text("No dreams yet.").font(Typeface.small).foregroundStyle(Palette.dim)
            }
            ForEach(data.dreams) { dream in
                VStack(alignment: .leading, spacing: 6) {
                    HStack(spacing: 8) {
                        Chip(text: dream.status, tone: dream.status == "failed" ? .error : dream.status == "running" ? .running : dream.status == "skipped" ? .plain : .ok)
                        Text(ago(dream.startedAt)).font(Typeface.chip).foregroundStyle(Palette.dim)
                        Spacer()
                    }
                    Text(dream.line(changes: data.changes(of: dream))).font(Typeface.callout)
                    if !dream.summary.isEmpty, dream.status != "skipped" {
                        Text(dream.summary).font(Typeface.small).foregroundStyle(Palette.muted).lineLimit(5)
                    }
                    if let session = dream.sessionID, dream.status != "skipped" {
                        Button("Read the dream") { app.open(session: session) }
                            .font(Typeface.small)
                            .buttonStyle(.borderless)
                    }
                }
                .padding(.vertical, 2)
            }
        } header: {
            HStack {
                Text("Dreaming")
                Spacer()
                Text(data.settings?.dream == true ? (data.nextDream.map { "next \(clockTime($0))" } ?? "on") : "off")
                    .font(Typeface.chip)
            }
        }
        .listRowBackground(Palette.hi.opacity(0.05))
    }

    private func log(_ data: LearningState) -> some View {
        let entries = data.log + older
        return Section {
            if entries.isEmpty {
                Text("Nothing learned yet. When you correct Gary, it saves the rule here, and every night dreaming looks over the day's sessions. You can change or undo all of it.")
                    .font(Typeface.small)
                    .foregroundStyle(Palette.muted)
            }
            ForEach(entries) { entry in
                EntryRow(entry: entry, busy: busy == "undo\(entry.id)", open: open) {
                    // with a theme's picture under the app every undo asks first (it cannot be undone)
                    if entry.undoState.note != nil || Look.shared.asksFirst { sure = entry } else { undo(entry) }
                }
            }
            if data.log.count >= 50, let last = entries.last {
                Button("Show older") {
                    Task {
                        guard let client = app.client else { return }
                        if let page = try? await client.learningLog(agent: data.agent, before: last.id) { older += page }
                    }
                }
            }
        } header: {
            Text("Log")
        } footer: {
            Text("Every change live learning and dreaming made, newest first.")
        }
        .listRowBackground(Palette.hi.opacity(0.05))
    }

    // --- calls ---------------------------------------------------------------------------------

    private func open(_ session: String) {
        app.open(session: session)
    }

    private func undo(_ entry: LogEntry) {
        sure = nil
        act("undo\(entry.id)") { try await $0.undoEntry(entry.id) }
    }

    private func load() async {
        // the learning kept from last time first, then fresh
        if data == nil || data?.agent != agent, let kept = try? await app.kept?.learning(agent: agent) { data = kept }
        guard let client = app.client else { return }
        do {
            data = try await client.learning(agent: agent)
            older = []
            problem = nil
        } catch {
            if data == nil { problem = (error as? ApiError)?.message ?? error.localizedDescription }
            app.noteFailure(error)
        }
    }

    private func act(_ key: String, _ work: @escaping @MainActor (GaryClient) async throws -> LearningState) {
        guard let client = app.client else { return }
        busy = key
        problem = nil
        Task { @MainActor in
            defer { busy = nil }
            do {
                _ = try await work(client)
                app.forget("/v1/learning")
                await load()
            } catch {
                problem = (error as? ApiError)?.message ?? error.localizedDescription
            }
        }
    }
}

/// "03:30" as the phone's clock shows it.
func clockTime(_ timestamp: Double) -> String {
    let formatter = DateFormatter()
    formatter.dateFormat = "HH:mm"
    return formatter.string(from: Date(timeIntervalSince1970: timestamp))
}

struct LessonRow: View {
    let lesson: Lesson
    let busy: Bool
    let open: (String) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(lesson.text).font(Typeface.callout).opacity(lesson.inPrompt || lesson.status == "retired" ? 1 : 0.6)
            HStack(spacing: 6) {
                Text("#\(lesson.id)").font(Typeface.chip).foregroundStyle(Palette.dim)
                Chip(text: lesson.isYours ? "yours" : (learningSourceLabel[lesson.source] ?? lesson.source),
                     tone: lesson.isYours ? .ok : lesson.source == "dreaming" ? .planned : .running)
                Text(lesson.meta).font(Typeface.chip).foregroundStyle(Palette.dim).lineLimit(1)
                if lesson.status != "retired" && !lesson.inPrompt {
                    Text("over the cap").font(Typeface.chip).foregroundStyle(Palette.muted)
                }
                if busy { ProgressView().tint(Palette.orange).controlSize(.small) }
            }
            if let session = lesson.sessionID {
                Button("Learned in: \(lesson.sessionTitle ?? session)") { open(session) }
                    .font(Typeface.small)
                    .buttonStyle(.borderless)
                    .lineLimit(1)
            }
        }
        .padding(.vertical, 2)
        .accessibilityIdentifier("lesson-\(lesson.id)")
    }
}

struct EntryRow: View {
    let entry: LogEntry
    let busy: Bool
    let open: (String) -> Void
    let undo: () -> Void

    var body: some View {
        let change = entry.change
        let state = entry.undoState
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 6) {
                Chip(text: learningSourceLabel[entry.source] ?? entry.source,
                     tone: entry.source == "you" ? .ok : entry.source == "dreaming" ? .planned : .running)
                Text(ago(entry.at)).font(Typeface.chip).foregroundStyle(Palette.dim)
                Spacer()
                if state.can {
                    Button {
                        undo()
                    } label: {
                        if busy { ProgressView().tint(Palette.orange) } else { Label("Undo", systemImage: "arrow.uturn.backward").font(Typeface.small) }
                    }
                    .buttonStyle(.borderless)
                    .disabled(busy)
                    .accessibilityIdentifier("undo-\(entry.id)")
                } else if !state.label.isEmpty {
                    Chip(text: state.label)
                }
            }
            Text(entry.title).font(Typeface.sans(14, .semibold, relativeTo: .subheadline)).lineLimit(2)
            if !change.before.isEmpty || !change.after.isEmpty {
                VStack(alignment: .leading, spacing: 3) {
                    ForEach(change.before.indices, id: \.self) { index in
                        Text("− " + change.before[index]).font(Typeface.small).foregroundStyle(Palette.error).strikethrough()
                    }
                    ForEach(change.after.indices, id: \.self) { index in
                        Text("+ " + change.after[index]).font(Typeface.small).foregroundStyle(Palette.ok)
                    }
                }
                .padding(8)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(RoundedRectangle(cornerRadius: Corners.of(8)).fill(Palette.lo.opacity(0.2)))
            }
            if !entry.note.isEmpty, entry.action != "undo" {
                Text(entry.note).font(Typeface.small).foregroundStyle(Palette.muted)
            }
            if let session = entry.sessionID, entry.action != "undo" {
                Button("\(entry.sessionKind == "dream" ? "The dream" : "Evidence"): \(entry.sessionTitle ?? session)") { open(session) }
                    .font(Typeface.small)
                    .buttonStyle(.borderless)
                    .lineLimit(1)
            }
            if let note = state.note, entry.undoneAt == nil {
                Text(note).font(Typeface.chip).foregroundStyle(Palette.dim)
            }
        }
        .opacity(entry.undoneAt != nil ? 0.55 : 1)
        .padding(.vertical, 2)
        .accessibilityIdentifier("log-entry-\(entry.id)")
    }
}

struct LessonEditor: View {
    let lesson: Lesson
    let save: (String) -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var text = ""

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextEditor(text: $text)
                        .font(Typeface.callout)
                        .frame(minHeight: 120)
                        .scrollContentBackground(.hidden)
                        .onChange(of: text) { _, now in if now.count > 300 { text = String(now.prefix(300)) } }
                } footer: {
                    Text("\(text.count) of 300. An edited rule is yours: dreaming leaves it alone.")
                }
                .listRowBackground(Palette.hi.opacity(0.05))
            }
            .scrollContentBackground(.hidden)
            .garyScreen()
            .navigationTitle("Lesson #\(lesson.id)")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") {
                        save(text.trimmingCharacters(in: .whitespacesAndNewlines))
                        dismiss()
                    }
                    .disabled(text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || text == lesson.text)
                }
            }
        }
        .presentationDetents([.medium, .large])
        .onAppear { text = lesson.text }
    }
}
