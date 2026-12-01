import Foundation

/// A block of markdown, for a chat answer. Inline marks (bold, code, links) stay in the text and
/// the app renders them with AttributedString; this splits out what AttributedString cannot lay
/// out: code fences, headings, lists, quotes, rules and tables.
public enum MarkdownBlock: Sendable, Equatable {
    case paragraph(String)
    case heading(level: Int, text: String)
    case code(language: String?, text: String)
    case list(ordered: Bool, start: Int, items: [String])
    case quote(String)
    case rule
    case table(header: [String], rows: [[String]])
}

/// Split markdown into blocks. A code fence still open at the end (text that is still
/// streaming) is a code block up to there.
public func markdownBlocks(_ text: String) -> [MarkdownBlock] {
    var blocks: [MarkdownBlock] = []
    let lines = text.replacingOccurrences(of: "\r\n", with: "\n").components(separatedBy: "\n")
    var paragraph: [String] = []
    var index = 0

    func flush() {
        let body = paragraph.joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
        if !body.isEmpty { blocks.append(.paragraph(body)) }
        paragraph = []
    }

    while index < lines.count {
        let line = lines[index]
        let trimmed = line.trimmingCharacters(in: .whitespaces)

        // a code fence
        if trimmed.hasPrefix("```") || trimmed.hasPrefix("~~~") {
            flush()
            let fence = String(trimmed.prefix(3))
            let language = trimmed.dropFirst(3).trimmingCharacters(in: .whitespaces)
            var code: [String] = []
            index += 1
            while index < lines.count, !lines[index].trimmingCharacters(in: .whitespaces).hasPrefix(fence) {
                code.append(lines[index])
                index += 1
            }
            index += 1  // the closing fence, when there is one
            blocks.append(.code(language: language.isEmpty ? nil : language, text: code.joined(separator: "\n")))
            continue
        }

        if trimmed.isEmpty {
            flush()
            index += 1
            continue
        }

        // a heading
        if let level = headingLevel(trimmed) {
            flush()
            let body = trimmed.drop(while: { $0 == "#" }).trimmingCharacters(in: .whitespaces)
            blocks.append(.heading(level: level, text: body))
            index += 1
            continue
        }

        // a rule
        if isRule(trimmed) {
            flush()
            blocks.append(.rule)
            index += 1
            continue
        }

        // a quote
        if trimmed.hasPrefix(">") {
            flush()
            var quoted: [String] = []
            while index < lines.count {
                let t = lines[index].trimmingCharacters(in: .whitespaces)
                guard t.hasPrefix(">") else { break }
                quoted.append(t.dropFirst().trimmingCharacters(in: .whitespaces))
                index += 1
            }
            blocks.append(.quote(quoted.joined(separator: "\n")))
            continue
        }

        // a table: a row of pipes followed by a separator row
        if trimmed.hasPrefix("|"), index + 1 < lines.count, isTableSeparator(lines[index + 1]) {
            flush()
            let header = tableCells(trimmed)
            var rows: [[String]] = []
            index += 2
            while index < lines.count {
                let t = lines[index].trimmingCharacters(in: .whitespaces)
                guard t.hasPrefix("|") else { break }
                rows.append(tableCells(t))
                index += 1
            }
            blocks.append(.table(header: header, rows: rows))
            continue
        }

        // a list
        if let first = listMarker(line) {
            flush()
            var items: [String] = []
            var current = first.text
            index += 1
            while index < lines.count {
                let next = lines[index]
                if let marker = listMarker(next), marker.ordered == first.ordered {
                    items.append(current)
                    current = marker.text
                } else if next.hasPrefix("  ") || next.hasPrefix("\t"),
                    !next.trimmingCharacters(in: .whitespaces).isEmpty
                {
                    current += "\n" + next.trimmingCharacters(in: .whitespaces)
                } else {
                    break
                }
                index += 1
            }
            items.append(current)
            blocks.append(.list(ordered: first.ordered, start: first.number, items: items))
            continue
        }

        paragraph.append(line)
        index += 1
    }
    flush()
    return blocks
}

func headingLevel(_ line: String) -> Int? {
    let hashes = line.prefix(while: { $0 == "#" }).count
    guard (1...6).contains(hashes) else { return nil }
    let rest = line.dropFirst(hashes)
    return rest.isEmpty || rest.hasPrefix(" ") ? hashes : nil
}

func isRule(_ line: String) -> Bool {
    let compact = line.replacingOccurrences(of: " ", with: "")
    guard compact.count >= 3, let first = compact.first, "-*_".contains(first) else { return false }
    return compact.allSatisfy { $0 == first }
}

func isTableSeparator(_ line: String) -> Bool {
    let t = line.trimmingCharacters(in: .whitespaces)
    guard t.hasPrefix("|"), t.contains("-") else { return false }
    return t.allSatisfy { "|-: ".contains($0) }
}

func tableCells(_ line: String) -> [String] {
    var t = line.trimmingCharacters(in: .whitespaces)
    if t.hasPrefix("|") { t.removeFirst() }
    if t.hasSuffix("|") { t.removeLast() }
    return t.components(separatedBy: "|").map { $0.trimmingCharacters(in: .whitespaces) }
}

func listMarker(_ line: String) -> (ordered: Bool, number: Int, text: String)? {
    let t = line.trimmingCharacters(in: .whitespaces)
    if t.hasPrefix("- ") || t.hasPrefix("* ") || t.hasPrefix("+ ") {
        return (false, 1, String(t.dropFirst(2)))
    }
    let digits = t.prefix(while: { $0.isNumber })
    if !digits.isEmpty, digits.count <= 3 {
        let rest = t.dropFirst(digits.count)
        if rest.hasPrefix(". ") || rest.hasPrefix(") ") {
            return (true, Int(digits) ?? 1, String(rest.dropFirst(2)))
        }
    }
    return nil
}
