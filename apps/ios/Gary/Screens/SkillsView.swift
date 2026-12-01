import GaryKit
import SwiftUI

/// Skills (from the side bar): what is installed, by category, with a filter; a tap opens the
/// skill's SKILL.md rendered, its front matter and its files. Read only, like the desktop's.
struct SkillsView: View {
    @Environment(AppModel.self) private var app
    @State private var list: SkillList?
    @State private var query = ""
    @State private var problem: String?

    var body: some View {
        List {
            if let problem {
                NoteRow(icon: "exclamationmark.triangle", text: problem, error: true)
                    .listRowBackground(Color.clear)
            }
            if let list {
                let groups = groupSkills(list.skills, query: query)
                if list.skills.isEmpty {
                    Text("No skills yet. Put a folder with a SKILL.md in \(homePath(list.root)).")
                        .font(Typeface.small).foregroundStyle(Palette.muted)
                        .listRowBackground(Color.clear)
                } else if groups.isEmpty {
                    Text("Nothing matches \"\(query)\".").font(Typeface.small).foregroundStyle(Palette.muted)
                        .listRowBackground(Color.clear)
                }
                ForEach(groups.indices, id: \.self) { index in
                    let group = groups[index]
                    Section {
                        ForEach(group.skills) { skill in
                            NavigationLink(value: SkillRoute(name: skill.name)) {
                                VStack(alignment: .leading, spacing: 3) {
                                    Text(skill.name).font(Typeface.sans(15, .semibold, relativeTo: .body))
                                    Text(skill.description).font(Typeface.small).foregroundStyle(Palette.muted).lineLimit(2)
                                }
                                .padding(.vertical, 2)
                            }
                            .listRowBackground(Color.white.opacity(0.04))
                            .accessibilityIdentifier("skill-\(skill.name)")
                        }
                    } header: {
                        if !group.category.isEmpty {
                            Text(group.category).font(Typeface.label).foregroundStyle(Palette.dim)
                        }
                    }
                }
            } else if problem == nil {
                HStack(spacing: 8) {
                    ProgressView().tint(Palette.orange)
                    Text("Reading the skills…").font(Typeface.small).foregroundStyle(Palette.muted)
                }
                .listRowBackground(Color.clear)
            }
        }
        .listStyle(.insetGrouped)
        .searchable(text: $query, placement: .navigationBarDrawer(displayMode: .always), prompt: "Filter skills")
        .garyScreen()
        .navigationTitle("Skills")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if let list {
                ToolbarItem(placement: .topBarTrailing) {
                    Text("\(list.skills.count)").font(Typeface.chip).foregroundStyle(Palette.muted)
                }
            }
        }
        .navigationDestination(for: SkillRoute.self) { route in
            SkillDetailView(name: route.name)
        }
        .task { await load() }
        .refreshable { await load() }
    }

    private func load() async {
        if list == nil, let kept = try? await app.kept?.skills() { list = kept }
        guard let client = app.client else { return }
        do {
            list = try await client.skills()
            problem = nil
        } catch {
            if list == nil { problem = (error as? ApiError)?.message ?? error.localizedDescription }
            app.noteFailure(error)
        }
    }
}

struct SkillRoute: Hashable {
    let name: String
}

struct SkillDetailView: View {
    let name: String
    @Environment(AppModel.self) private var app
    @State private var skill: SkillDetail?
    @State private var problem: String?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                if let problem {
                    NoteRow(icon: "exclamationmark.triangle", text: problem, error: true)
                }
                if let skill {
                    VStack(alignment: .leading, spacing: 8) {
                        Text(skill.name).font(Typeface.sans(22, .semibold, relativeTo: .title2))
                        if !skill.description.isEmpty {
                            Text(skill.description).font(Typeface.callout).foregroundStyle(Palette.muted)
                        }
                        HStack(spacing: 8) {
                            if let category = skill.category { Chip(text: category, tone: .planned) }
                            Text(homePath(skill.path)).font(Typeface.chip).foregroundStyle(Palette.dim).lineLimit(1)
                        }
                    }
                    if !skill.extraMeta.isEmpty || !skill.files.isEmpty {
                        VStack(alignment: .leading, spacing: 8) {
                            let meta = skill.extraMeta
                            ForEach(meta.indices, id: \.self) { index in
                                let item = meta[index]
                                HStack(alignment: .top) {
                                    Text(item.key).font(Typeface.label).foregroundStyle(Palette.dim).frame(width: 90, alignment: .leading)
                                    Text(item.value).font(Typeface.mono(12, relativeTo: .footnote)).textSelection(.enabled)
                                }
                            }
                            if !skill.files.isEmpty {
                                HStack(alignment: .top) {
                                    Text("Files").font(Typeface.label).foregroundStyle(Palette.dim).frame(width: 90, alignment: .leading)
                                    VStack(alignment: .leading, spacing: 3) {
                                        ForEach(skill.files, id: \.self) { file in
                                            Label(file, systemImage: "doc").font(Typeface.mono(12, relativeTo: .footnote))
                                        }
                                    }
                                }
                            }
                        }
                        .padding(14)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .garyCard(14)
                    }
                    MarkdownView(source: skill.body)
                        .textSelection(.enabled)
                } else if problem == nil {
                    HStack(spacing: 8) {
                        ProgressView().tint(Palette.orange)
                        Text("Reading \(name)…").font(Typeface.small).foregroundStyle(Palette.muted)
                    }
                }
            }
            .padding(16)
        }
        .garyScreen()
        .navigationTitle(name)
        .navigationBarTitleDisplayMode(.inline)
        .task {
            if skill == nil, let kept = try? await app.kept?.skill(name) { skill = kept }
            guard let client = app.client else { return }
            do {
                skill = try await client.skill(name)
                problem = nil
            } catch {
                if skill == nil { problem = (error as? ApiError)?.message ?? error.localizedDescription }
            }
        }
    }
}
