import GaryKit
import SwiftUI

/// The menu of a composer while its text is "/…": the app's own commands and the installed
/// skills, filtered as the name is typed. A tap fills the name in; "/name" loads that skill
/// before the message (the daemon does that, the same for every client).
struct SlashMenu: View {
    @Binding var text: String
    var commands: [SlashRow] = []
    @Environment(AppModel.self) private var app
    @State private var skills: [SlashRow]?

    private let rowHeight: CGFloat = 44

    var body: some View {
        if let query = slashQuery(text) {
            let rows = slashRows(query, commands: commands, skills: skills ?? [])
            Group {
                if rows.isEmpty {
                    Text(skills == nil ? "Looking for skills…" : "Nothing is named /\(query).")
                        .font(Typeface.small)
                        .foregroundStyle(Palette.muted)
                        .padding(10)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .accessibilityIdentifier("slash-none")
                } else {
                    ScrollView {
                        VStack(alignment: .leading, spacing: 0) {
                            ForEach(rows) { row in
                                Button {
                                    text = "/\(row.name) "
                                } label: {
                                    self.row(row)
                                }
                                .buttonStyle(.plain)
                                .accessibilityIdentifier("slash-row-\(row.name)")
                            }
                        }
                    }
                    .frame(height: min(CGFloat(rows.count) * rowHeight, rowHeight * 5))
                }
            }
            .background(RoundedRectangle(cornerRadius: Corners.of(12)).fill(Palette.hi.opacity(0.05)))
            .overlay(RoundedRectangle(cornerRadius: Corners.of(12)).strokeBorder(Palette.line2, lineWidth: 1))
            .accessibilityIdentifier("slash-menu")
            .task { await load() }
        }
    }

    private func row(_ row: SlashRow) -> some View {
        HStack(spacing: 8) {
            Image(systemName: row.kind == .skill ? "book.closed" : "terminal")
                .font(.system(size: 12))
                .foregroundStyle(Palette.muted)
                .frame(width: 18)
            Text("/\(row.name)")
                .font(Typeface.code)
                .foregroundStyle(Palette.text)
                .lineLimit(1)
                .layoutPriority(1)
            Text(row.about)
                .font(Typeface.small)
                .foregroundStyle(Palette.muted)
                .lineLimit(1)
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 10)
        .frame(height: rowHeight)
        .contentShape(Rectangle())
    }

    /// The skills are read each time the menu opens.
    private func load() async {
        guard let client = app.client else {
            skills = skills ?? []
            return
        }
        do {
            let list = try await client.skills()
            skills = list.skills.map { SlashRow(name: $0.name, about: $0.description, kind: .skill) }
        } catch {
            skills = skills ?? []
        }
    }
}
