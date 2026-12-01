import GaryKit
import SwiftUI

/// Memory as a list, under the Memory screen's "List": search (the screen's field), kinds, and
/// one memory in a sheet.
struct MemoryList: View {
    let bank: String?
    let query: String
    @Environment(AppModel.self) private var app
    @State private var kind = ""
    @State private var page: MemoryPage?
    @State private var problem: String?
    @State private var open: Memory?

    private let kinds = [("", "All"), ("world", "World"), ("experience", "Experience"), ("observation", "Observation")]

    var body: some View {
        List {
            Section {
                Picker("Kind", selection: $kind) {
                    ForEach(kinds.indices, id: \.self) { index in
                        Text(kinds[index].1).tag(kinds[index].0)
                    }
                }
                .pickerStyle(.segmented)
                .listRowBackground(Color.clear)
                .listRowSeparator(.hidden)
            }
            if let problem {
                NoteRow(icon: "exclamationmark.triangle", text: problem, error: true)
                    .listRowBackground(Color.clear)
            }
            ForEach(page?.items ?? []) { memory in
                Button {
                    open = memory
                } label: {
                    MemoryRow(memory: memory)
                }
                .buttonStyle(.plain)
                .listRowBackground(Color.clear)
                .listRowSeparator(.hidden)
                .listRowInsets(EdgeInsets(top: 4, leading: 14, bottom: 4, trailing: 14))
            }
            if let page, page.items.isEmpty, problem == nil {
                Text(query.isEmpty ? "Nothing remembered here yet." : "No memory matches \"\(query)\".")
                    .font(Typeface.small)
                    .foregroundStyle(Palette.muted)
                    .listRowBackground(Color.clear)
            }
        }
        .listStyle(.plain)
        .scrollContentBackground(.hidden)
        .scrollDismissesKeyboard(.immediately)
        .task(id: "\(query)|\(kind)|\(bank ?? "")") {
            if !query.isEmpty { try? await Task.sleep(for: .milliseconds(300)) }
            guard !Task.isCancelled else { return }
            await load()
        }
        .refreshable { await load() }
        .sheet(item: $open) { memory in
            MemoryDetail(memory: memory, bank: bank)
                .presentationDetents([.medium, .large])
        }
    }

    private func load() async {
        guard let client = app.client else { return }
        do {
            page = try await client.memories(
                query: query, type: kind.isEmpty ? nil : kind, limit: 60, bank: bank)
            problem = nil
        } catch let error as ApiError where error.status == 503 {
            problem = "Memory is off or not running in this Gary."
        } catch {
            problem = (error as? ApiError)?.message ?? error.localizedDescription
        }
    }
}

struct MemoryRow: View {
    let memory: Memory

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(memory.text).font(Typeface.callout).lineLimit(3)
            HStack(spacing: 6) {
                if let type = memory.factType { Chip(text: type, tone: tone(type)) }
                if let date = memory.date { Text(date.prefix(10)).font(Typeface.chip).foregroundStyle(Palette.dim) }
                if !memory.entities.isEmpty {
                    Text(memory.entities.prefix(3).joined(separator: ", "))
                        .font(Typeface.small)
                        .foregroundStyle(Palette.muted)
                        .lineLimit(1)
                }
            }
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .garyCard(13)
    }
}

func tone(_ type: String) -> Chip.Tone {
    switch type {
    case "world": .running
    case "experience": .ok
    case "observation": .planned
    default: .plain
    }
}

/// One memory: its text, context, entities and dates; a fact (not an observation, which Gary
/// makes from the facts) can be edited or deleted, as on the desktop.
struct MemoryDetail: View {
    let memory: Memory
    var bank: String? = nil
    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss
    @State private var full: Memory?
    @State private var editing = false
    @State private var draft = ""
    @State private var deleting = false
    @State private var problem: String?
    @State private var gone = false

    var body: some View {
        let shown = full ?? memory
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    if let problem {
                        NoteRow(icon: "exclamationmark.triangle", text: problem, error: true)
                    }
                    if gone {
                        NoteRow(icon: "trash", text: "Deleted.")
                    }
                    if editing {
                        TextEditor(text: $draft)
                            .font(Typeface.body)
                            .frame(minHeight: 140)
                            .scrollContentBackground(.hidden)
                            .padding(8)
                            .garyCard(12)
                            .accessibilityIdentifier("memory-edit-text")
                    } else {
                        Text(shown.text).font(Typeface.body).textSelection(.enabled)
                    }
                    if let context = shown.context, !context.isEmpty {
                        VStack(alignment: .leading, spacing: 4) {
                            SectionLabel(text: "Context")
                            Text(context).font(Typeface.callout).foregroundStyle(Palette.muted)
                        }
                    }
                    if !shown.entities.isEmpty {
                        VStack(alignment: .leading, spacing: 6) {
                            SectionLabel(text: "Entities")
                            FlowChips(items: shown.entities)
                        }
                    }
                    VStack(alignment: .leading, spacing: 6) {
                        if let type = shown.factType { row("Kind", type) }
                        if let date = shown.date { row("Date", String(date.prefix(10))) }
                        if let mentioned = shown.mentionedAt { row("Mentioned", String(mentioned.prefix(16)).replacingOccurrences(of: "T", with: " ")) }
                        if shown.state == "invalidated" { row("State", "forgotten") }
                    }
                }
                .padding(18)
            }
            .garyScreen()
            .navigationTitle("Memory")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                if shown.factType != "observation" && !gone {
                    if editing {
                        ToolbarItem(placement: .cancellationAction) { Button("Cancel") { editing = false } }
                        ToolbarItem(placement: .confirmationAction) {
                            Button("Save") { Task { await save() } }
                                .disabled(draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || draft == shown.text)
                        }
                    } else {
                        ToolbarItem(placement: .topBarTrailing) {
                            Menu {
                                Button {
                                    draft = shown.text
                                    editing = true
                                } label: { Label("Edit", systemImage: "pencil") }
                                Button(role: .destructive) { deleting = true } label: { Label("Delete", systemImage: "trash") }
                            } label: {
                                Image(systemName: "ellipsis.circle")
                            }
                            .accessibilityLabel("Edit or delete")
                            .accessibilityIdentifier("memory-menu")
                        }
                    }
                }
            }
            .confirmationDialog("Delete this memory?", isPresented: $deleting, titleVisibility: .visible) {
                Button("Delete", role: .destructive) { Task { await remove() } }
            } message: {
                Text("It is removed from the bank. Observations made from it stay until Gary tidies them.")
            }
        }
        .task {
            // the picture carries only the first words; Gary answers observations too (API 13)
            if shown.factType != "observation" || (app.health?.api ?? 1) >= 13 {
                full = try? await app.client?.memory(memory.id, bank: bank)
            }
        }
    }

    private func save() async {
        guard let client = app.client else { return }
        do {
            full = try await client.editMemory(memory.id, text: draft.trimmingCharacters(in: .whitespacesAndNewlines), bank: bank)
            editing = false
            problem = nil
            app.forget("/v1/memory")
        } catch {
            problem = (error as? ApiError)?.message ?? error.localizedDescription
        }
    }

    private func remove() async {
        guard let client = app.client else { return }
        do {
            try await client.deleteMemory(memory.id, bank: bank)
            app.forget("/v1/memory")
            gone = true
            try? await Task.sleep(for: .milliseconds(600))
            dismiss()
        } catch {
            problem = (error as? ApiError)?.message ?? error.localizedDescription
        }
    }

    private func row(_ label: String, _ value: String) -> some View {
        HStack {
            Text(label).font(Typeface.label).foregroundStyle(Palette.dim)
            Spacer()
            Text(value).font(Typeface.mono(13, relativeTo: .footnote))
        }
    }
}

/// Chips that wrap onto the next line.
struct FlowChips: View {
    let items: [String]

    var body: some View {
        FlowLayout(spacing: 6) {
            ForEach(items, id: \.self) { Chip(text: $0) }
        }
    }
}

struct FlowLayout: Layout {
    var spacing: CGFloat = 6

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let width = proposal.width ?? .infinity
        var x: CGFloat = 0
        var y: CGFloat = 0
        var line: CGFloat = 0
        for view in subviews {
            let size = view.sizeThatFits(.unspecified)
            if x + size.width > width, x > 0 {
                x = 0
                y += line + spacing
                line = 0
            }
            x += size.width + spacing
            line = max(line, size.height)
        }
        return CGSize(width: width == .infinity ? x : width, height: y + line)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        var x = bounds.minX
        var y = bounds.minY
        var line: CGFloat = 0
        for view in subviews {
            let size = view.sizeThatFits(.unspecified)
            if x + size.width > bounds.maxX, x > bounds.minX {
                x = bounds.minX
                y += line + spacing
                line = 0
            }
            view.place(at: CGPoint(x: x, y: y), proposal: ProposedViewSize(size))
            x += size.width + spacing
            line = max(line, size.height)
        }
    }
}
