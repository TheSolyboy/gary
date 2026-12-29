import GaryKit
import SwiftUI

/// The way in from Jobs, shown only when there are any.
struct LeftJobChatsLink: View {
    let count: Int

    var body: some View {
        NavigationLink {
            LeftJobChatsView()
        } label: {
            HStack {
                Text("Chats without a job").font(Typeface.callout)
                Spacer()
                Text("\(count)").font(Typeface.callout).foregroundStyle(Palette.muted)
            }
            .padding(.vertical, 8)
        }
        .listRowBackground(Color.clear)
        .listRowSeparator(.hidden)
        .accessibilityIdentifier("job-chats-left")
    }
}

/// What deleted jobs left behind and never delivered, and runs too old for their job to list. No
/// other list shows them: a tap opens one, a swipe deletes it after asking.
struct LeftJobChatsView: View {
    @Environment(AppModel.self) private var app
    @State private var chats: [SessionSummary] = []
    @State private var loaded = false
    @State private var problem: String?
    @State private var deleting: SessionSummary?

    var body: some View {
        List {
            if let problem {
                NoteRow(icon: "exclamationmark.triangle", text: problem, error: true).listRowBackground(Color.clear)
            }
            Section {
                ForEach(chats) { chat in
                    Button { app.open(session: chat.id) } label: {
                        HStack {
                            Text(sessionTitle(chat.title, id: chat.id)).font(Typeface.callout).foregroundStyle(Palette.text)
                            Spacer()
                            Text(ago(chat.updatedAt)).font(Typeface.chip).foregroundStyle(Palette.dim)
                        }
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityIdentifier("job-chat-\(chat.id)")
                    .swipeActions(edge: .trailing, allowsFullSwipe: false) {
                        Button { deleting = chat } label: { Label("Delete", systemImage: "trash") }
                            .tint(Palette.error)
                            .accessibilityIdentifier("job-chat-delete")
                    }
                }
            } footer: {
                Text(loaded && chats.isEmpty ? "None left." : "From jobs that are deleted, or runs too old for their job to list. They are in no other list.")
            }
            .listRowBackground(Palette.hi.opacity(0.05))
        }
        .listStyle(.insetGrouped)
        .garyScreen()
        .navigationTitle("Chats without a job")
        .navigationBarTitleDisplayMode(.inline)
        .task { await load() }
        .refreshable { await load() }
        .confirmationDialog(
            "Delete this chat for good?", isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } }),
            titleVisibility: .visible, presenting: deleting
        ) { chat in
            Button("Delete", role: .destructive) { Task { await remove(chat) } }
        } message: { _ in
            Text("Its messages, its subagents' chats and its uploads go. It cannot be brought back.")
        }
    }

    private func load() async {
        guard let client = app.client else { return }
        do {
            chats = try await client.jobChats().chats
            loaded = true
            problem = nil
        } catch {
            problem = (error as? ApiError)?.message ?? error.localizedDescription
        }
    }

    private func remove(_ chat: SessionSummary) async {
        guard let client = app.client else { return }
        do {
            try await client.deleteSession(chat.id)
            chats.removeAll { $0.id == chat.id }
        } catch {
            problem = (error as? ApiError)?.message ?? error.localizedDescription
        }
    }
}
