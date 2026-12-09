import GaryKit
import SwiftUI
import UIKit

/// A chat answer in markdown: blocks from GaryKit, inline marks (bold, italics, code, links)
/// through AttributedString. No dependency: what an agent writes is mostly paragraphs, lists
/// and code.
struct MarkdownView: View {
    let source: String
    var font: Font = Typeface.body

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            ForEach(Array(markdownBlocks(source).enumerated()), id: \.offset) { _, block in
                view(for: block)
            }
        }
        .textSelection(.enabled)
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    @ViewBuilder
    private func view(for block: MarkdownBlock) -> some View {
        switch block {
        case .paragraph(let text):
            Text(inline(text)).font(font).lineSpacing(3).fixedSize(horizontal: false, vertical: true)
        case .heading(let level, let text):
            Text(inline(text))
                .font(Typeface.sans(level <= 1 ? 21 : level == 2 ? 18 : 16, .semibold, relativeTo: .headline))
                .padding(.top, 4)
        case .code(let language, let text):
            CodeBlock(language: language, code: text)
        case .list(let ordered, let start, let items):
            VStack(alignment: .leading, spacing: 6) {
                ForEach(Array(items.enumerated()), id: \.offset) { index, item in
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(ordered ? "\(start + index)." : "•")
                            .font(ordered ? Typeface.mono(13, relativeTo: .body) : font)
                            .foregroundStyle(Palette.orangeLight)
                            .frame(minWidth: 16, alignment: .trailing)
                        Text(inline(item)).font(font).fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
        case .quote(let text):
            QuoteBlock(text: inline(text), font: font)
        case .rule:
            Rectangle().fill(Palette.line2).frame(height: 1).padding(.vertical, 4)
        case .table(let header, let rows):
            ScrollView(.horizontal, showsIndicators: false) {
                Grid(alignment: .leading, horizontalSpacing: 14, verticalSpacing: 6) {
                    GridRow {
                        ForEach(Array(header.enumerated()), id: \.offset) { _, cell in
                            Text(inline(cell)).font(Typeface.sans(14, .semibold, relativeTo: .subheadline))
                        }
                    }
                    Divider().gridCellUnsizedAxes(.horizontal)
                    ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
                        GridRow {
                            ForEach(Array(row.enumerated()), id: \.offset) { _, cell in
                                Text(inline(cell)).font(Typeface.sans(14, relativeTo: .subheadline))
                            }
                        }
                    }
                }
                .padding(12)
            }
            .garyCard(12)
        }
    }

    private func inline(_ text: String) -> AttributedString {
        let options = AttributedString.MarkdownParsingOptions(
            interpretedSyntax: .inlineOnlyPreservingWhitespace, failurePolicy: .returnPartiallyParsedIfPossible)
        var out = (try? AttributedString(markdown: text, options: options)) ?? AttributedString(text)
        // inline code in Geist Mono with a faint ground
        for run in out.runs {
            if let intent = run.inlinePresentationIntent, intent.contains(.code) {
                out[run.range].font = Typeface.mono(14, relativeTo: .body)
                out[run.range].foregroundColor = Palette.orangeLight
            }
            if run.link != nil {
                out[run.range].foregroundColor = Palette.orangeLight
            }
        }
        return out
    }
}

/// A quote (often a message drafted for the owner to send) with a Copy button that copies its
/// words as they read, without the markdown.
struct QuoteBlock: View {
    let text: AttributedString
    let font: Font
    @State private var copied = 0

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            RoundedRectangle(cornerRadius: 1.5).fill(Palette.orange.opacity(0.6)).frame(width: 3)
            VStack(alignment: .leading, spacing: 8) {
                Text(text).font(font).foregroundStyle(Palette.muted).fixedSize(horizontal: false, vertical: true)
                Button {
                    UIPasteboard.general.string = String(text.characters).trimmingCharacters(in: .whitespacesAndNewlines)
                    copied += 1
                } label: {
                    Label(copied > 0 ? "Copied" : "Copy", systemImage: copied > 0 ? "checkmark" : "doc.on.doc")
                        .font(Typeface.chip)
                        .foregroundStyle(Palette.muted)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 5)
                        .overlay(RoundedRectangle(cornerRadius: Corners.of(8)).strokeBorder(Palette.line2, lineWidth: 1))
                        .pixelSweep(trigger: copied, color: Palette.ok.opacity(0.4))
                        .clipShape(RoundedRectangle(cornerRadius: Corners.of(8)))
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Copy quote")
            }
        }
        .sensoryFeedback(.success, trigger: copied)
    }
}

/// A code block: mono, scrolls sideways, its language and a copy button above it.
struct CodeBlock: View {
    let language: String?
    let code: String
    @State private var copied = 0

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text(language ?? "code").font(Typeface.chip).foregroundStyle(Palette.dim)
                Spacer()
                Button {
                    UIPasteboard.general.string = code
                    copied += 1
                } label: {
                    Image(systemName: copied > 0 ? "checkmark" : "doc.on.doc")
                        .font(.system(size: 13))
                        .foregroundStyle(Palette.muted)
                }
                .accessibilityLabel("Copy code")
            }
            .padding(.horizontal, 12)
            .padding(.top, 8)
            .pixelSweep(trigger: copied, color: Palette.ok.opacity(0.35))
            // a row of pixels under the header, in the code's own top padding: no added height
            .overlay(alignment: .bottom) { PixelRule(color: Palette.line).offset(y: 6) }
            ScrollView(.horizontal, showsIndicators: false) {
                Text(code)
                    .font(Typeface.code)
                    .foregroundStyle(Palette.text)
                    .padding(12)
                    .fixedSize(horizontal: true, vertical: false)
            }
        }
        .background(RoundedRectangle(cornerRadius: Corners.of(12)).fill(Palette.lo.opacity(0.35)))
        .clipShape(RoundedRectangle(cornerRadius: Corners.of(12)))
        .overlay(RoundedRectangle(cornerRadius: Corners.of(12)).strokeBorder(Palette.line, lineWidth: 1))
        .sensoryFeedback(.success, trigger: copied)
    }
}
