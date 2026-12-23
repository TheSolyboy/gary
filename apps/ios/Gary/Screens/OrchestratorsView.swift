import GaryKit
import SwiftUI
import UIKit

// Orchestrators (docs/design/orchestrator.md, API 40), from the side bar: the list of them, and the
// form for a new one and for one's settings. One opens as its page in the chat (CrewViews.swift).

/// Every orchestrator: what it does now, what has not been seen, how many of its sessions wait.
/// Swipe or a long press for archive and delete; the archived are under the others.
struct OrchestratorsView: View {
    @Environment(AppModel.self) private var app
    @State private var editing: OrchestratorEdit?
    @State private var deleting: Orchestrator?
    @State private var archiving: Orchestrator?
    @State private var showArchived = false
    @State private var problem: String?
    @State private var loaded = false

    var body: some View {
        let split = splitArchived(app.orchestrators ?? [])
        List {
            if let problem {
                NoteRow(icon: "exclamationmark.triangle", text: problem, error: true)
                    .listRowBackground(Color.clear)
                    .listRowSeparator(.hidden)
                    .onTapGesture { self.problem = nil }
            }
            if app.canOrchestrate {
                ForEach(split.open) { one in
                    row(one)
                }
                if split.open.isEmpty, loaded { empty }
                if !split.archived.isEmpty { archived(split.archived) }
            } else {
                off
            }
        }
        .listStyle(.plain)
        .garyScreen()
        .navigationTitle("Orchestrators")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                if app.canOrchestrate {
                    Button {
                        editing = OrchestratorEdit(made: nil)
                    } label: {
                        Image(systemName: "plus")
                    }
                    .accessibilityLabel("New orchestrator")
                    .accessibilityIdentifier("orchestrator-new")
                }
            }
        }
        .modifier(OrchestratorPresentations(
            editing: $editing, deleting: $deleting, archiving: $archiving, problem: $problem))
        .refreshable { await load() }
        .task {
            await app.loadConfig()
            await load()
            loaded = true
            if app.launch.demo == "orchestrator-new" { editing = OrchestratorEdit(made: nil) }
            // the marks follow what they do while the list is on screen
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(4))
                guard !Task.isCancelled, UIApplication.shared.applicationState == .active else { continue }
                await app.refreshOrchestrators()
            }
        }
    }

    private func load() async {
        let why = await app.refreshOrchestrators()
        // a kept list stays on screen without an error
        if why == nil || app.orchestrators == nil { problem = why }
    }

    // --- the parts ----------------------------------------------------------------------------

    private var empty: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("An orchestrator is one standing conversation about one project.")
                .font(Typeface.sans(19, .semibold, relativeTo: .title3))
            Text("Tell it what you need; it starts sessions that do the work and tells you what comes of them.")
                .font(Typeface.callout)
                .foregroundStyle(Palette.muted)
            Button("New orchestrator") { editing = OrchestratorEdit(made: nil) }
                .buttonStyle(GaryButtonStyle(kind: .orange))
                .accessibilityIdentifier("orchestrator-first")
        }
        .fixedSize(horizontal: false, vertical: true)
        .padding(.top, 28)
        .listRowBackground(Color.clear)
        .listRowSeparator(.hidden)
    }

    private var off: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Orchestrators are off. Nothing is deleted.").font(Typeface.callout).foregroundStyle(Palette.muted)
            Button("Turn them on") {
                Task {
                    await app.changeConfig(["orchestrator": .object(["enabled": .bool(true)])])
                    await load()
                }
            }
            .buttonStyle(GaryButtonStyle(kind: .quiet))
        }
        .padding(.top, 20)
        .listRowBackground(Color.clear)
        .listRowSeparator(.hidden)
    }

    private func archived(_ list: [Orchestrator]) -> some View {
        Section {
            if showArchived {
                ForEach(list) { one in
                    row(one)
                }
            }
        } header: {
            Button {
                showArchived.toggle()
            } label: {
                HStack(spacing: 6) {
                    Text("Archived").font(Typeface.label)
                    Text("\(list.count)").font(Typeface.chip)
                    Image(systemName: "chevron.right")
                        .font(.system(size: 10, weight: .semibold))
                        .rotationEffect(.degrees(showArchived ? 90 : 0))
                    Spacer(minLength: 0)
                }
                .foregroundStyle(Palette.dim)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityValue(showArchived ? "Open" : "Closed")
            .accessibilityIdentifier("orchestrators-archived")
        }
    }

    private func row(_ one: Orchestrator) -> some View {
        Button {
            app.open(session: one.id, list: true)
        } label: {
            OrchestratorRow(one: one)
        }
        .buttonStyle(.plain)
        .listRowBackground(Color.clear)
        .listRowSeparator(.hidden)
        .listRowInsets(EdgeInsets(top: 4, leading: 14, bottom: 4, trailing: 14))
        .swipeActions(edge: .trailing, allowsFullSwipe: false) {
            deleteButton(one)
            archiveButton(one).tint(Palette.planned)
        }
        .contextMenu {
            Button {
                editing = OrchestratorEdit(made: one)
            } label: {
                Label("Settings", systemImage: "gearshape")
            }
            archiveButton(one)
            deleteButton(one)
        }
        .accessibilityLabel(one.label)
        .accessibilityValue(one.line)
        .accessibilityIdentifier("orchestrator-row")
    }

    private func deleteButton(_ one: Orchestrator) -> some View {
        Button(role: .destructive) {
            deleting = one
        } label: {
            Label("Delete", systemImage: "trash")
        }
    }

    /// Archive (asked first while something runs there), or Bring back.
    private func archiveButton(_ one: Orchestrator) -> some View {
        Button {
            if !one.archived, one.counts.working + one.counts.waiting > 0 {
                archiving = one
            } else {
                Task { problem = await app.archive(one, !one.archived) }
            }
        } label: {
            Label(one.archived ? "Bring back" : "Archive", systemImage: one.archived ? "tray.and.arrow.up" : "archivebox")
        }
    }
}

/// One in the list: its mark, its name, one line of what it does, and how many wait.
struct OrchestratorRow: View {
    let one: Orchestrator
    @Environment(\.dynamicTypeSize) private var size

    private var line: some View {
        Text(one.line).font(Typeface.small).foregroundStyle(Palette.muted)
    }

    /// What is at work, and how much waits; under the line at the largest text sizes.
    private var counts: some View {
        HStack(alignment: .center, spacing: 8) {
            if one.counts.working > 0 { Chip(text: "\(one.counts.working) working", tone: .running) }
            if one.waitingOn != nil { Chip(text: "asks you", tone: .running) }
            if one.counts.waiting > 0 { WaitingBadge(count: one.counts.waiting) }
        }
        .lineLimit(1)
        .fixedSize()
    }

    var body: some View {
        HStack(alignment: .center, spacing: 12) {
            StateMark(mark: one.mark, made: true).frame(width: 24)
            VStack(alignment: .leading, spacing: 3) {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text(one.name)
                        .font(Typeface.sans(17, one.mark.unseen ? .semibold : .medium, relativeTo: .body))
                        .lineLimit(1)
                    Spacer(minLength: 4)
                    if one.lastActivity > 0 {
                        Text(ago(one.lastActivity)).font(Typeface.chip).foregroundStyle(Palette.dim)
                    }
                }
                if size.isAccessibilitySize {
                    line.lineLimit(3)
                    counts
                } else {
                    HStack(alignment: .center, spacing: 8) {
                        line.lineLimit(1)
                        Spacer(minLength: 4)
                        counts
                    }
                }
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 12)
        .garyCard(14, selected: one.counts.waiting > 0 && !one.archived)
        .opacity(one.archived ? 0.7 : 1)
        .contentShape(Rectangle())
    }
}

/// The form and the questions, on the list and not on a row (see AgentPresentations).
private struct OrchestratorPresentations: ViewModifier {
    @Binding var editing: OrchestratorEdit?
    @Binding var deleting: Orchestrator?
    @Binding var archiving: Orchestrator?
    @Binding var problem: String?
    @Environment(AppModel.self) private var app

    func body(content: Content) -> some View {
        content
            .sheet(item: $editing) { edit in
                OrchestratorForm(edit: edit)
            }
            .confirmationDialog(
                "Delete \(deleting?.name ?? "")?",
                isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } }),
                titleVisibility: .visible, presenting: deleting
            ) { one in
                Button("Delete", role: .destructive) {
                    Task { problem = await app.delete(one) }
                }
            } message: { one in
                Text(one.deleteWords)
            }
            .confirmationDialog(
                "Archive \(archiving?.name ?? "")?",
                isPresented: Binding(get: { archiving != nil }, set: { if !$0 { archiving = nil } }),
                titleVisibility: .visible, presenting: archiving
            ) { one in
                Button("Archive") {
                    Task { problem = await app.archive(one, true) }
                }
            } message: { one in
                Text(one.archiveWords)
            }
    }
}

// --- the form -----------------------------------------------------------------------------------------

/// What the form is open for: a new one, or one's settings.
struct OrchestratorEdit: Identifiable, Equatable {
    let made: Orchestrator?
    var id: String { made?.id ?? "+new" }
}

/// A new orchestrator (name, instructions, folder, the model it runs on and its sessions' model),
/// or one's settings: those, and Archive and Delete.
struct OrchestratorForm: View {
    let edit: OrchestratorEdit
    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss
    @State private var draft = OrchestratorDraft()
    @State private var filled = false
    @State private var saving = false
    @State private var problem: String?
    @State private var deleting = false
    @State private var archiving = false

    private var others: [Orchestrator] { app.orchestrators ?? [] }
    private var efforts: [String] { app.models?.efforts ?? app.config?.efforts ?? [] }
    private var ground: Color { Palette.hi.opacity(0.05) }

    var body: some View {
        NavigationStack {
            Form {
                if let problem {
                    NoteRow(icon: "exclamationmark.triangle", text: problem, error: true)
                        .listRowBackground(Palette.error.opacity(0.08))
                        .accessibilityIdentifier("orchestrator-problem")
                }
                nameSection
                instructionsSection
                folderSection
                ownSection
                sessionsSection
                if let made = edit.made { endSection(made) }
            }
            .scrollContentBackground(.hidden)
            .garyScreen(guarded: true)
            .navigationTitle(edit.made == nil ? "New orchestrator" : "Settings")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button(edit.made == nil ? "Create" : "Save") { Task { await save() } }
                        .disabled(saving || !draft.canSave(among: others, editing: edit.made?.id))
                        .accessibilityIdentifier("orchestrator-save")
                }
            }
        }
        .onAppear {
            guard !filled else { return }  // back from a pushed list of models
            filled = true
            if let made = edit.made { draft = OrchestratorDraft(made) }
            takeModel()
        }
        .onChange(of: usual) { takeModel() }
        .task { await app.loadModels() }
    }

    /// Gary's own model.
    private var usual: String {
        let mine = app.agent(nil).model
        return mine.isEmpty ? app.status?.model ?? "" : mine
    }

    /// An orchestrator's own model is always a real one: Gary's, until another is picked.
    private func takeModel() {
        if draft.model == nil, !usual.isEmpty { draft.model = usual }
    }

    private var nameSection: some View {
        Section {
            TextField("Name", text: $draft.name)
                .font(Typeface.callout)
                .submitLabel(.done)
                .accessibilityIdentifier("orchestrator-name")
        } header: {
            Text("Name")
        } footer: {
            Text(draft.problem(among: others, editing: edit.made?.id) ?? "The project it is for.")
        }
        .listRowBackground(ground)
    }

    private var instructionsSection: some View {
        Section {
            TextEditor(text: $draft.instructions)
                .font(Typeface.callout)
                .frame(minHeight: 120)
                .scrollContentBackground(.hidden)
                .accessibilityIdentifier("orchestrator-instructions")
        } header: {
            Text("Instructions")
        } footer: {
            Text("What it and every session it starts must know about the project. \(draft.length) of \(instructionsLimit) characters.")
        }
        .listRowBackground(ground)
    }

    private var folderSection: some View {
        Section {
            TextField("Not set", text: $draft.folder)
                .font(Typeface.mono(14, relativeTo: .body))
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .submitLabel(.done)
                .accessibilityIdentifier("orchestrator-folder")
        } header: {
            Text("Folder")
        } footer: {
            Text("On the machine Gary runs on. New sessions start here unless it says otherwise.")
        }
        .listRowBackground(ground)
    }

    private var sessionsSection: some View {
        Section {
            ModelChoice(title: "Model", selection: draft.sessionModel, allowDefault: "Auto") { draft.sessionModel = $0 }
                .accessibilityIdentifier("orchestrator-session-model")
            effortPicker("Effort", none: "Auto", $draft.sessionEffort)
                .accessibilityIdentifier("orchestrator-session-effort")
        } header: {
            Text("Its sessions")
        } footer: {
            Text(sessionsNote)
        }
        .listRowBackground(ground)
    }

    private var sessionsNote: String {
        let auto = "Auto: it picks for each piece of work."
        guard edit.made != nil else { return auto }
        return auto + " A change of the instructions, the model or the folder reaches new sessions, not those that exist."
    }

    private var ownSection: some View {
        Section {
            ModelChoice(title: "Model", selection: draft.model) { draft.model = $0 }
                .accessibilityIdentifier("orchestrator-model")
            effortPicker("Effort", none: "Default", $draft.effort)
                .accessibilityIdentifier("orchestrator-effort")
        } header: {
            Text("The orchestrator itself")
        } footer: {
            Text("What it runs on when it talks with you and hands out the work.")
        }
        .listRowBackground(ground)
    }

    private func effortPicker(_ title: String, none: String, _ value: Binding<String?>) -> some View {
        Picker(selection: Binding(
            get: { value.wrappedValue ?? "" }, set: { value.wrappedValue = $0.isEmpty ? nil : $0 }
        )) {
            Text(none).tag("")
            ForEach(efforts, id: \.self) { Text($0.capitalized).tag($0) }
        } label: {
            Text(title).font(Typeface.callout)
        }
    }

    private func endSection(_ made: Orchestrator) -> some View {
        Section {
            Button(made.archived ? "Bring back" : "Archive") {
                if made.archived {
                    Task { await archive(made, false) }
                } else {
                    archiving = true
                }
            }
            .foregroundStyle(Palette.text)
            .accessibilityIdentifier("orchestrator-archive")
            .confirmationDialog("Archive \(made.name)?", isPresented: $archiving, titleVisibility: .visible) {
                Button("Archive") { Task { await archive(made, true) } }
            } message: {
                Text(archiveNote(made))
            }
            Button("Delete", role: .destructive) { deleting = true }
                .foregroundStyle(Palette.error)
                .accessibilityIdentifier("orchestrator-delete")
                .confirmationDialog("Delete \(made.name)?", isPresented: $deleting, titleVisibility: .visible) {
                    Button("Delete", role: .destructive) { Task { await delete(made) } }
                } message: {
                    Text(now(made).deleteWords)
                }
        } footer: {
            Text("Archived, it is hidden, its sessions stop, and its jobs deliver to the Inbox.")
        }
        .listRowBackground(ground)
    }

    /// As Gary last sent it: its sessions may have changed since the form opened.
    private func now(_ made: Orchestrator) -> Orchestrator { app.orchestrator(made.id) ?? made }

    private func archiveNote(_ made: Orchestrator) -> String {
        let one = now(made)
        return one.counts.working + one.counts.waiting > 0 ? one.archiveWords : "You can bring it back from the list."
    }

    // --- calls --------------------------------------------------------------------------------

    private func save() async {
        guard let client = app.client else { return }
        saving = true
        defer { saving = false }
        do {
            if let made = edit.made {
                let fields = draft.changes(from: made)
                if !fields.isEmpty { app.tookOrchestrator(try await client.changeOrchestrator(made.id, fields)) }
                dismiss()
            } else {
                let made = try await client.createOrchestrator(draft)
                app.tookOrchestrator(made)
                dismiss()
                app.open(session: made.id, list: true)
            }
        } catch {
            problem = (error as? ApiError)?.message ?? error.localizedDescription
        }
    }

    private func archive(_ made: Orchestrator, _ archived: Bool) async {
        problem = await app.archive(made, archived)
        if problem == nil { dismiss() }
    }

    private func delete(_ made: Orchestrator) async {
        problem = await app.delete(made)
        if problem == nil { dismiss() }
    }
}
