import Foundation

// The chat transcript as the app draws it, built from stored messages and from live turn events.
// A port of apps/desktop/src/lib/transcript.ts: value types and pure functions, so the whole flow
// (stream, approval, interrupt, reconnect) is tested without a screen.

/// The prefix gary/store.py puts on a compaction summary stored as a user message.
public let summaryPrefix =
    "[Context compaction] Earlier turns of this conversation were summarized to save space. "
    + "The summary below is a record of what happened, not a new request. The full original "
    + "history is still stored and searchable.\n\n"

/// How the memories recall added to a message begin (RECALL_HEADER in gary/memory/manager.py).
public let recallPrefix = "[Memories from earlier sessions"
/// What a note from Gary about a background process starts with (gary/processes.py).
public let notePrefix = "[Gary note] "

public enum ToolStatus: String, Sendable, Equatable {
    case running, waiting, ok, error, denied, stopped
}

public enum ApprovalState: String, Sendable, Equatable {
    case pending, sending, approved, denied
}

public struct Approval: Sendable, Equatable {
    public var reason: String
    public var state: ApprovalState

    public init(reason: String, state: ApprovalState) {
        self.reason = reason
        self.state = state
    }
}

public enum QuestionState: String, Sendable, Equatable {
    case pending, sending, answered
}

/// A question the model asked with the clarify tool, and the answer once there is one.
public struct Question: Sendable, Equatable {
    public var text: String
    public var choices: [String]
    public var state: QuestionState
    public var answer: String?

    public init(text: String, choices: [String], state: QuestionState, answer: String? = nil) {
        self.text = text
        self.choices = choices
        self.state = state
        self.answer = answer
    }
}

/// The tool that puts a file from disk in the chat (gary/tools/send_file.py).
public let sendFileTool = "send_file"

/// The files a send_file result carries: the attachment blocks inside its content (live, the
/// `sent` field of tool_finished has the same blocks).
func sentFiles(_ content: JSONValue?) -> [AttachmentRef] {
    (content?.arrayValue ?? []).compactMap { part in
        guard let block = part.objectValue, block["type"]?.stringValue == "attachment",
            let id = block["id"]?.stringValue
        else { return nil }
        return AttachmentRef(
            id: id, name: block["name"]?.stringValue ?? "file",
            mediaType: block["media_type"]?.stringValue ?? "",
            size: Int(block["size"]?.numberValue ?? 0), kind: block["kind"]?.stringValue ?? "file")
    }
}

/// The model's words for an answer, as the clarify tool hands it back (gary/tools/clarify.py).
func clarifyAnswer(_ text: String) -> String {
    let said = "The user answered: "
    if text.hasPrefix(said) { return String(text.dropFirst(said.count)) }
    return "left to Gary"
}

public struct ToolRow: Sendable, Equatable, Identifiable {
    public var id: String
    public var name: String
    public var summary: String
    public var status: ToolStatus
    public var seconds: Double?
    public var preview: String?
    /// Present while, and after, the tool waited for the user.
    public var approval: Approval?
    /// Present while, and after, a clarify call waited for the user's answer.
    public var question: Question?
    /// When the row started, by the phone's clock, for the running timer.
    public var startedAt: Date?

    public init(
        id: String, name: String, summary: String = "", status: ToolStatus, seconds: Double? = nil,
        preview: String? = nil, approval: Approval? = nil, startedAt: Date? = nil
    ) {
        self.id = id
        self.name = name
        self.summary = summary
        self.status = status
        self.seconds = seconds
        self.preview = preview
        self.approval = approval
        self.startedAt = startedAt
    }

    /// A failed call: still shown when its group is folded.
    public var failed: Bool { status == .error || status == .denied }

    /// A call that must not hide: it runs, waits for an answer, or failed.
    public var mustShow: Bool {
        status == .running || status == .waiting || failed || approval?.state == .pending
            || question?.state == .pending
    }
}

public enum NoticeTone: String, Sendable, Equatable {
    case error, muted
}

public enum Item: Sendable, Equatable, Identifiable {
    case user(key: String, text: String, attachments: [AttachmentRef])
    case text(key: String, text: String)
    case tools(key: String, rows: [ToolRow])
    case recall(key: String, ms: Int, results: Int, outcome: String)
    case compacted(key: String, before: Int, after: Int, summarized: Bool)
    /// "/name" at the start of the message loaded that skill before it.
    case skill(key: String, name: String)
    case summary(key: String, text: String)
    case notice(key: String, tone: NoticeTone, text: String)
    /// The artifact tool made or changed an artifact: a card that opens it (API 15).
    case artifact(key: String, card: ArtifactCard)
    /// Files the model sent to the chat with send_file: an image shows big.
    case sent(key: String, files: [AttachmentRef])
    /// Review after build: a separate reviewer checked the code the turn changed (API 20).
    case review(key: String, review: ReviewRound)
    /// Next steps the model offered (suggest), as buttons under the last answer only (API 20).
    case steps(key: String, steps: [NextStep])
    /// The fast model handed the message to the smart one (Auto, API 34): one line, not a tool row.
    case handover(key: String, hand: HandOver)

    public var id: String {
        switch self {
        case .user(let key, _, _), .text(let key, _), .tools(let key, _),
            .recall(let key, _, _, _), .compacted(let key, _, _, _), .summary(let key, _),
            .skill(let key, _),
            .notice(let key, _, _), .artifact(let key, _), .sent(let key, _), .review(let key, _),
            .steps(let key, _), .handover(let key, _):
            return key
        }
    }

    /// The kind, as a word (for tests and accessibility identifiers).
    public var kind: String {
        switch self {
        case .user: "user"
        case .text: "text"
        case .tools: "tools"
        case .recall: "recall"
        case .compacted: "compacted"
        case .skill: "skill"
        case .summary: "summary"
        case .notice: "notice"
        case .artifact: "artifact"
        case .sent: "sent"
        case .review: "review"
        case .steps: "steps"
        case .handover: "handover"
        }
    }
}

public struct Transcript: Sendable, Equatable {
    public var items: [Item] = []
    /// A turn is streaming into this transcript.
    public var running = false
    /// The number of the last event applied, for attaching again with /events?after=N.
    public var seq = 0
    /// Tokens the last model request was sent: the context in use.
    public var contextTokens: Int?
    /// Tokens used by the requests seen live in this transcript.
    public var turnTokens = 0
    /// The model that wrote each text, tool call and artifact, by item id (API 30): from
    /// `step_started` in a live turn and `meta.model` in history. Nothing is noted for a daemon
    /// that does not say, so the header then names the chat's model as it always did.
    public var models: [String: String] = [:]
    /// The model of the step that is running (`step_started`).
    public var step: String?
    /// The messages the owner overruled Auto for: the user item's key and "smart" or "fast"
    /// (`meta.route` in history, the composer's choice live).
    public var routes: [String: String] = [:]
    /// The user items that are "ask the smart model instead", not words he wrote (`meta.again`).
    public var agains: Set<String> = []
    /// The smart model of the turn that runs (the `auto` event), for the hand-over line.
    public var autoSmart: String?
    var nextKey = 0

    public init() {}

    /// Note which model wrote the items from `from` on.
    mutating func stamp(from: Int, model: String?) {
        guard let model, !model.isEmpty, from < items.count else { return }
        for item in items[from...] {
            switch item {
            case .text, .tools, .artifact:
                if models[item.id] == nil { models[item.id] = model }
            default:
                break
            }
        }
    }

    /// The models that wrote the items of one answer, in order, each once.
    public func writers(of items: [Item]) -> [String] {
        var out: [String] = []
        for item in items {
            if let model = models[item.id], !out.contains(model) { out.append(model) }
        }
        return out
    }

    /// What the header over an answer names: the model that wrote it (nil: the daemon did not
    /// say, so the chat's own), and the last one when a second model wrote on ("answered by").
    public func answerModels(of items: [Item]) -> (model: String?, by: String?) {
        let wrote = writers(of: items)
        return (wrote.first, wrote.count > 1 ? wrote.last : nil)
    }

    /// The newest answer was written by a model other than `chatModel`: in a chat in Auto (whose
    /// model is the smart one) the fast model answered it, and "ask the smart model instead" is
    /// offered. False while nothing was answered yet, or when the daemon did not say which model
    /// wrote it (an older chat).
    public func fastAnswered(chatModel: String) -> Bool {
        guard let last = chatBlocks(items).last, last.user == nil else { return false }
        guard last.items.contains(where: { if case .text = $0 { return true } else { return false } }) else {
            return false
        }
        guard let writer = writers(of: last.items).last else { return false }
        return writer != chatModel
    }

    mutating func newKey() -> String {
        nextKey += 1
        return "k\(nextKey)"
    }

    // --- building ------------------------------------------------------------------------------

    /// The transcript of a stored session. `smart`: the smart model of a chat in Auto, for a
    /// hand-over line whose smart model no later message names (API 34).
    public static func from(messages: [StoredMessage], smart: String? = nil) -> Transcript {
        var t = Transcript()
        var cards: Set<String> = []
        // hand-over lines still waiting for the model that answered after them: item key, fast model
        var waiting: [(key: String, fast: String)] = []
        for (index, message) in messages.enumerated() {
            let before = t.items.count
            t.add(message, cards: &cards)
            if message.role == "assistant" {
                let model = message.meta?["model"]?.stringValue ?? ""
                t.stamp(from: before, model: model)
                // the first answer by another model than the one that handed over names the smart one
                if !model.isEmpty {
                    for held in waiting where held.fast != model { t.setSmart(key: held.key, model) }
                    waiting.removeAll { $0.fast != model }
                }
                for item in t.items[before...] {
                    if case .handover(let key, let hand) = item, hand.smart.isEmpty { waiting.append((key, model)) }
                }
            }
            t.after(message.meta, last: index == messages.count - 1)
        }
        if let smart, !smart.isEmpty {
            for held in waiting { t.setSmart(key: held.key, smart) }
        }
        return t
    }

    mutating func setSmart(key: String, _ model: String) {
        guard let at = items.firstIndex(where: { $0.id == key }), case .handover(_, var hand) = items[at] else { return }
        hand.smart = model
        items[at] = .handover(key: key, hand: hand)
    }

    /// What is drawn after a stored message: its review rounds, and on the last message the
    /// next steps offered with it.
    mutating func after(_ meta: JSONValue?, last: Bool) {
        guard let meta else { return }
        for raw in meta["reviews"]?.arrayValue ?? [] {
            if let fields = raw.objectValue { items.append(.review(key: newKey(), review: ReviewRound(fields))) }
        }
        let steps = last ? nextSteps(meta["suggestions"]) : []
        if !steps.isEmpty { items.append(.steps(key: newKey(), steps: steps)) }
    }

    /// One stored message.
    mutating func add(_ message: StoredMessage, cards: inout Set<String>) {
        if message.role == "user" {
            var texts: [String] = []
            var files: [AttachmentRef] = []
            var recalled: Int? = nil
            var sent: [AttachmentRef] = []  // what send_file put in the chat, after its row
            for part in message.content {
                if part.type == "tool_result", let id = part.toolUseID {
                    let text = resultText(part.content)
                    let isError = part.isError ?? false
                    if hasHandOver(callID: id) {
                        // a hand_over that handed nothing over (the owner kept it fast): no line
                        if isError { removeHandOver(callID: id) }
                        continue
                    }
                    if !isError, row(id: id)?.name == sendFileTool {
                        sent += sentFiles(part.content)
                    }
                    if cards.contains(id) {
                        updateCard(callID: id) { $0.finish(text: text, isError: isError) }
                        continue
                    }
                    updateRow(id: id) { row in
                        if isError {
                            row.status = text.range(of: "denied|refused", options: [.regularExpression, .caseInsensitive]) != nil ? .denied : .error
                        } else {
                            row.status = .ok
                        }
                        row.preview = previewLine(text)
                    }
                } else if part.type == "text", let text = part.text, text.hasPrefix(recallPrefix) {
                    // what recall added to the message: a recall row, not words the user wrote
                    recalled = text.split(separator: "\n").filter { $0.hasPrefix("- ") }.count
                } else if part.type == "text", let text = part.text, text.hasPrefix(notePrefix) {
                    continue  // a note from Gary, not the user's words
                } else if part.type == "text", let text = part.text, !text.isEmpty {
                    texts.append(text)
                } else if let file = part.attachment {
                    files.append(file)
                }
            }
            // a tapped next step shows the label the owner chose, not the prompt behind it
            let text = message.meta?["label"]?.stringValue ?? texts.joined(separator: "\n\n")
            if message.meta?["auto"]?.stringValue != nil {
                // a review's fix message is Gary's, not the owner's: the review card says it
            } else if text.hasPrefix(summaryPrefix) {
                items.append(.summary(key: newKey(), text: String(text.dropFirst(summaryPrefix.count))))
            } else if !text.isEmpty || !files.isEmpty {
                let key = newKey()
                items.append(.user(key: key, text: text, attachments: files))
                // Auto (API 34): the owner overruled it for this message, or asked the smart model again
                if let route = message.meta?["route"]?.stringValue, route == "smart" || route == "fast" {
                    routes[key] = route
                }
                if message.meta?["again"]?.boolValue == true { agains.insert(key) }
            }
            // "/name" loaded a skill before this message: the same row the live turn showed
            for name in message.meta?["skills"]?.arrayValue ?? [] {
                if let name = name.stringValue { items.append(.skill(key: newKey(), name: name)) }
            }
            if let recalled {
                items.append(.recall(key: newKey(), ms: -1, results: recalled, outcome: "ok"))
            }
            if !sent.isEmpty { items.append(.sent(key: newKey(), files: sent)) }
            return
        }
        for part in message.content {
            if part.type == "text", let text = part.text,
                !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            {
                appendText(text, separate: true)
            } else if part.type == "tool_use", let id = part.id, part.name == artifactTool,
                let card = ArtifactCard.from(callID: id, input: part.input)
            {
                var made = card
                made.status = .ok
                cards.insert(id)
                items.append(.artifact(key: newKey(), card: made))
            } else if part.type == "tool_use", let id = part.id, part.name == handOverTool {
                let reason = part.summary ?? part.input?["reason"]?.stringValue ?? ""
                items.append(.handover(key: newKey(), hand: HandOver(callID: id, reason: reason, done: true)))
            } else if part.type == "tool_use", let id = part.id {
                appendTool(
                    ToolRow(id: id, name: part.name ?? "tool", summary: part.summary ?? "", status: .ok))
            }
        }
    }

    func hasHandOver(callID: String) -> Bool {
        items.contains { item in
            if case .handover(_, let hand) = item { return hand.callID == callID }
            return false
        }
    }

    mutating func removeHandOver(callID: String) {
        items.removeAll { item in
            if case .handover(_, let hand) = item { return hand.callID == callID }
            return false
        }
    }

    mutating func appendText(_ text: String, separate: Bool = false) {
        if case .text(let key, let existing)? = items.last {
            items[items.count - 1] = .text(key: key, text: existing + (separate ? "\n\n" + text : text))
        } else {
            items.append(.text(key: newKey(), text: text))
        }
    }

    mutating func appendTool(_ row: ToolRow) {
        if case .tools(let key, var rows)? = items.last {
            rows.append(row)
            items[items.count - 1] = .tools(key: key, rows: rows)
        } else {
            items.append(.tools(key: newKey(), rows: [row]))
        }
    }

    /// Change the newest row with this id. False when there is none.
    @discardableResult
    mutating func updateRow(id: String, _ change: (inout ToolRow) -> Void) -> Bool {
        for index in items.indices.reversed() {
            guard case .tools(let key, var rows) = items[index],
                let at = rows.lastIndex(where: { $0.id == id })
            else { continue }
            change(&rows[at])
            items[index] = .tools(key: key, rows: rows)
            return true
        }
        return false
    }

    /// Change the newest artifact card of this call. False when there is none.
    @discardableResult
    mutating func updateCard(callID: String, _ change: (inout ArtifactCard) -> Void) -> Bool {
        for index in items.indices.reversed() {
            guard case .artifact(let key, var card) = items[index], card.callID == callID else { continue }
            change(&card)
            items[index] = .artifact(key: key, card: card)
            return true
        }
        return false
    }

    public func card(callID: String) -> ArtifactCard? {
        for item in items.reversed() {
            if case .artifact(_, let card) = item, card.callID == callID { return card }
        }
        return nil
    }

    public func row(id: String) -> ToolRow? {
        for item in items.reversed() {
            if case .tools(_, let rows) = item, let row = rows.last(where: { $0.id == id }) {
                return row
            }
        }
        return nil
    }

    // --- a live turn ---------------------------------------------------------------------------

    /// The user sent a message: show it at once, before the server has answered.
    /// `route` ("smart" or "fast"): the owner overruled Auto for this message. `again`: it is "ask
    /// the smart model instead", shown as a small row with `text` as its label.
    public mutating func startTurn(
        text: String, attachments: [AttachmentRef] = [], route: String? = nil, again: Bool = false
    ) {
        // the next-step buttons go once a new message is sent
        items.removeAll { $0.kind == "steps" }
        let key = newKey()
        items.append(.user(key: key, text: text, attachments: attachments))
        if let route, route == "smart" || route == "fast" { routes[key] = route }
        if again { agains.insert(key) }
        running = true
        seq = 0
        step = nil
        autoSmart = nil
    }

    /// One event from the stream. Events at or below the last applied number are ignored, so a
    /// stream attached again from an earlier point does not draw anything twice.
    public mutating func apply(_ event: WireEvent, now: Date = Date()) {
        if event.seq > 0, event.seq <= seq { return }
        if event.seq > 0 { seq = event.seq }
        let before = items.count
        defer { stamp(from: before, model: step) }
        switch event.type {
        case "step_started":
            let model = event.string("model")
            step = model.isEmpty ? nil : model
        case "auto":
            // an Auto turn begins (API 34): which model a hand-over would go to
            let smart = event.string("smart")
            autoSmart = smart.isEmpty ? nil : smart
        case "tool_started" where event.string("name") == handOverTool:
            // the fast model hands the message over: a line, not a tool row
            items.append(
                .handover(
                    key: newKey(),
                    hand: HandOver(
                        callID: event.string("id"), smart: autoSmart ?? "", reason: event.string("summary"))))
        case "tool_finished" where event.string("name") == handOverTool:
            // an error means nothing was handed over (the owner kept it fast): the line goes
            if event.bool("is_error") { removeHandOver(callID: event.string("id")) }
        case "handed_over":
            let smart = event.string("smart")
            let reason = event.string("reason")
            if let at = items.lastIndex(where: { item in
                if case .handover(_, let hand) = item { return !hand.done }
                return false
            }), case .handover(let key, var hand) = items[at] {
                hand.done = true
                if !smart.isEmpty { hand.smart = smart }
                if !reason.isEmpty { hand.reason = reason }
                items[at] = .handover(key: key, hand: hand)
            } else {
                items.append(
                    .handover(
                        key: newKey(), hand: HandOver(callID: "", smart: smart, reason: reason, done: true)))
            }
        case "text_delta":
            appendText(event.string("text"))
        case "tool_writing":
            // only the artifact tool says so early: its card shows "writing…" while the model
            // writes the content
            let id = event.string("id")
            guard event.string("name") == artifactTool, card(callID: id) == nil else { break }
            items.append(.artifact(key: newKey(), card: ArtifactCard(callID: id, status: .writing)))
        case "tool_started" where event.string("name") == artifactTool:
            let id = event.string("id")
            let summary = event.string("summary")
            if summary.hasPrefix("create ") || summary.hasPrefix("update ") {
                let found = updateCard(callID: id) { card in
                    card.status = .running
                    card.learn(summary: summary)
                }
                if !found {
                    var card = ArtifactCard(callID: id, status: .running)
                    card.learn(summary: summary)
                    items.append(.artifact(key: newKey(), card: card))
                }
                break
            }
            // list or read: a tool row like any other, and no card
            items.removeAll { item in
                if case .artifact(_, let card) = item { return card.callID == id }
                return false
            }
            appendTool(
                ToolRow(id: id, name: artifactTool, summary: summary, status: .running, startedAt: now))
        case "tool_started":
            appendTool(
                ToolRow(
                    id: event.string("id"), name: event.optionalString("name") ?? "tool",
                    summary: event.string("summary"), status: .running, startedAt: now))
        case "approval_needed":
            let reason = event.string("reason")
            if row(id: event.string("id")) == nil, card(callID: event.string("id")) != nil {
                // an artifact call the trust check asks about: the approval needs a row to sit in
                appendTool(
                    ToolRow(
                        id: event.string("id"), name: artifactTool, summary: event.string("summary"),
                        status: .waiting, startedAt: now))
            }
            updateRow(id: event.string("id")) { row in
                row.status = .waiting
                row.approval = Approval(reason: reason, state: .pending)
            }
        case "clarify_needed":
            let question = Question(
                text: event.string("question"),
                choices: (event["choices"]?.arrayValue ?? []).compactMap { $0.stringValue },
                state: .pending)
            if row(id: event.string("id")) == nil {
                appendTool(
                    ToolRow(
                        id: event.string("id"), name: "clarify", summary: question.text, status: .waiting,
                        startedAt: now))
            }
            updateRow(id: event.string("id")) { row in
                row.status = .waiting
                row.question = question
            }
        case "tool_finished":
            let isError = event.bool("is_error")
            let seconds = event.double("seconds")
            if event.string("name") == artifactTool {
                let preview = event.string("preview")
                updateCard(callID: event.string("id")) { card in
                    if let made = event["artifact"]?.objectValue, !isError {
                        card.made(made)
                    } else {
                        card.finish(text: preview, isError: isError)
                    }
                }
            }
            let text = previewLine(event.string("preview"))
            updateRow(id: event.string("id")) { row in
                let denied = row.approval?.state == .denied
                row.status = denied ? .denied : (isError ? .error : .ok)
                if row.approval != nil, row.approval?.state != .denied { row.approval?.state = .approved }
                if row.question != nil {
                    row.question?.state = .answered
                    row.question?.answer = clarifyAnswer(event.string("preview"))
                }
                row.seconds = seconds
                row.preview = text
            }
            let sent = sentFiles(event["sent"])
            if !sent.isEmpty { items.append(.sent(key: newKey(), files: sent)) }
        case "step_usage":
            let total =
                event.int("input_tokens") + event.int("cache_read_tokens")
                + event.int("cache_write_tokens") + event.int("output_tokens")
            contextTokens = total
            turnTokens += total
        case "memory_recalled":
            // a turn joined while it runs: its message, read from history, already has the row
            if case .recall(let key, _, let results, _)? = items.last {
                items[items.count - 1] = .recall(
                    key: key, ms: event.int("ms"), results: max(results, event.int("results")),
                    outcome: event.optionalString("outcome") ?? "ok")
                break
            }
            items.append(
                .recall(
                    key: newKey(), ms: event.int("ms"), results: event.int("results"),
                    outcome: event.optionalString("outcome") ?? "ok"))
        case "skill_loaded":
            items.append(.skill(key: newKey(), name: event.string("name")))
        case "context_compacted":
            items.append(
                .compacted(
                    key: newKey(), before: event.int("tokens_before"), after: event.int("tokens_after"),
                    summarized: event.bool("summarized")))
            // why the compaction could not make enough room, when it could not (API 32)
            if let notice = event.optionalString("notice"), !notice.isEmpty {
                items.append(.notice(key: newKey(), tone: .muted, text: notice))
            }
        case "review_started":
            items.append(.review(key: newKey(), review: ReviewRound(event.fields, verdict: "checking")))
        case "review_finished":
            var done = ReviewRound(event.fields)
            let round = done.round
            let at = items.lastIndex { item in
                if case .review(_, let review) = item { return review.round == round && review.verdict == "checking" }
                return false
            }
            if let at, case .review(let key, let checking) = items[at] {
                done.files = checking.files
                items[at] = .review(key: key, review: done)
            } else {
                items.append(.review(key: newKey(), review: done))
            }
        case "suggestions":
            let steps = nextSteps(event["steps"])
            items.removeAll { $0.kind == "steps" }
            if !steps.isEmpty { items.append(.steps(key: newKey(), steps: steps)) }
        case "turn_done":
            let reason = event.optionalString("stop_reason") ?? "end_turn"
            if reason != "end_turn", reason != "tool_use" {
                let detail = event.optionalString("detail").map { ": \($0)" } ?? ""
                items.append(.notice(key: newKey(), tone: .muted, text: "Stopped (\(reason))\(detail)"))
            }
        case "turn_error":
            items.append(.notice(key: newKey(), tone: .error, text: event.string("message")))
        case "interrupted":
            stopRunning()
            items.append(.notice(key: newKey(), tone: .muted, text: "Interrupted."))
            running = false
        case "stream_end":
            stopRunning()
            running = false
            step = nil
        default:
            break
        }
    }

    /// An error the app itself hit (the stream broke for good, the send failed).
    public mutating func fail(_ message: String) {
        items.append(.notice(key: newKey(), tone: .error, text: message))
    }

    mutating func stopRunning() {
        // a hand-over that never finished is no hand-over
        items.removeAll { item in
            if case .handover(_, let hand) = item { return !hand.done }
            return false
        }
        for index in items.indices {
            if case .review(let key, var review) = items[index], review.verdict == "checking" {
                review.verdict = "stopped"
                items[index] = .review(key: key, review: review)
                continue
            }
            if case .artifact(let key, var card) = items[index], card.status == .writing || card.status == .running {
                card.status = .error
                card.error = "Stopped before it was made."
                items[index] = .artifact(key: key, card: card)
                continue
            }
            guard case .tools(let key, var rows) = items[index] else { continue }
            var changed = false
            for at in rows.indices where rows[at].status == .running || rows[at].status == .waiting {
                rows[at].status = .stopped
                changed = true
            }
            if changed { items[index] = .tools(key: key, rows: rows) }
        }
    }

    /// The user pressed Approve or Deny; the request is on its way.
    public mutating func answerApproval(id: String, approved: Bool) {
        updateRow(id: id) { row in
            guard row.approval != nil else { return }
            row.approval?.state = approved ? .approved : .denied
            if row.status == .waiting { row.status = approved ? .running : .denied }
        }
    }

    /// The user answered a question (nil: left it to Gary); the answer is on its way.
    public mutating func answerQuestion(id: String, answer: String?) {
        updateRow(id: id) { row in
            guard row.question != nil else { return }
            row.question?.state = .sending
            let typed = answer?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            row.question?.answer = typed.isEmpty ? "left to Gary" : typed
            if row.status == .waiting { row.status = .running }
        }
    }

    /// The question's answer did not reach the server: ask again.
    public mutating func questionFailed(id: String) {
        updateRow(id: id) { row in
            guard row.question != nil else { return }
            row.question?.state = .pending
            row.question?.answer = nil
            row.status = .waiting
        }
    }

    /// The answer did not reach the server: ask again.
    public mutating func approvalFailed(id: String) {
        updateRow(id: id) { row in
            guard row.approval != nil else { return }
            row.approval?.state = .pending
            row.status = .waiting
        }
    }

    public var pendingApprovals: [ToolRow] {
        items.flatMap { item -> [ToolRow] in
            if case .tools(_, let rows) = item { return rows.filter { $0.approval?.state == .pending } }
            return []
        }
    }

    /// How many calls of each tool, the busiest first. MCP tools count under their server.
    public var toolCounts: [(String, Int)] {
        var counts: [String: Int] = [:]
        for item in items {
            guard case .tools(_, let rows) = item else { continue }
            for row in rows {
                var name = row.name
                if row.name == "mcp_call" {
                    let server = row.summary.split(whereSeparator: { $0 == "." || $0 == "/" || $0 == " " }).first
                    name = server.map(String.init) ?? row.name
                }
                counts[name, default: 0] += 1
            }
        }
        return counts.sorted { $0.value != $1.value ? $0.value > $1.value : $0.key < $1.key }
            .map { ($0.key, $0.value) }
    }

    /// Split a stored transcript where the running turn begins, so the live events of that turn
    /// (replayed from the start with /events?after=0) are not drawn twice: keep everything up to
    /// and including the last message the user typed, and let the replay draw the rest.
    public static func beforeRunningTurn(_ messages: [StoredMessage]) -> [StoredMessage] {
        for index in messages.indices.reversed() {
            let message = messages[index]
            guard message.role == "user" else { continue }
            // a review's automatic fix message is part of the turn: it began with the owner's
            if message.meta?["auto"]?.stringValue != nil { continue }
            let typed = message.content.contains { block in
                (block.type == "text" && !(block.text ?? "").isEmpty) || block.type == "attachment"
            }
            if typed { return Array(messages[...index]) }
        }
        return messages
    }
}

func resultText(_ content: JSONValue?) -> String {
    guard let content else { return "" }
    if let text = content.stringValue { return text }
    if let parts = content.arrayValue {
        return parts.map { $0["text"]?.text ?? "" }.joined(separator: "\n")
    }
    return ""
}

/// The first line of a tool's output that says something, without a line number from read_file.
public func previewLine(_ text: String) -> String {
    let line = text.split(separator: "\n", omittingEmptySubsequences: false)
        .first { !$0.trimmingCharacters(in: .whitespaces).isEmpty } ?? ""
    let stripped = String(line).replacingOccurrences(
        of: "^\\s*\\d+\\t", with: "", options: .regularExpression)
    return String(stripped.trimmingCharacters(in: .whitespaces).prefix(160))
}

// --- a run of tool calls, shown as one group --------------------------------------------------

/// A run of this many calls or more is shown as one group; fewer stay plain rows.
public let groupFrom = 2

private struct KindWords {
    let one: String
    let many: String
    let doing: String
}

private let kindWords: [String: KindWords] = [
    "command": KindWords(one: "ran 1 command", many: "ran {n} commands", doing: "running"),
    "read": KindWords(one: "read 1 file", many: "read {n} files", doing: "reading"),
    "write": KindWords(one: "wrote 1 file", many: "wrote {n} files", doing: "writing"),
    "edit": KindWords(one: "edited 1 file", many: "edited {n} files", doing: "editing"),
    "search": KindWords(one: "searched files once", many: "searched files {n} times", doing: "searching"),
    "web": KindWords(
        one: "searched the web once", many: "searched the web {n} times", doing: "searching the web"),
    "fetch": KindWords(one: "fetched 1 page", many: "fetched {n} pages", doing: "fetching"),
    "skill": KindWords(one: "loaded 1 skill", many: "loaded {n} skills", doing: "loading a skill"),
    "memory": KindWords(one: "used memory once", many: "used memory {n} times", doing: "using memory"),
    "mcp": KindWords(one: "called 1 MCP tool", many: "called {n} MCP tools", doing: "calling MCP"),
    "other": KindWords(one: "used 1 tool", many: "used {n} tools", doing: "working"),
]

private let kindOrder = [
    "command", "read", "edit", "write", "search", "web", "fetch", "skill", "memory", "mcp", "other",
]

public func toolKind(_ name: String) -> String {
    switch name {
    case "terminal", "process": return "command"
    case "read_file": return "read"
    case "write_file": return "write"
    case "patch_file": return "edit"
    case "search_files", "session_search": return "search"
    case "web_search": return "web"
    case "web_fetch": return "fetch"
    case "skill_view", "skills_list": return "skill"
    case "mcp_call", "mcp_describe": return "mcp"
    default: return name.hasPrefix("memory_") ? "memory" : "other"
    }
}

/// One line for a run of tool calls: "Ran 3 commands, read 2 files".
public func groupSummary(_ rows: [ToolRow]) -> String {
    var counts: [String: Int] = [:]
    for row in rows { counts[toolKind(row.name), default: 0] += 1 }
    let parts = kindOrder.compactMap { kind -> String? in
        guard let n = counts[kind], let words = kindWords[kind] else { return nil }
        return n == 1 ? words.one : words.many.replacingOccurrences(of: "{n}", with: String(n))
    }
    let text = parts.joined(separator: ", ")
    return text.prefix(1).uppercased() + text.dropFirst()
}

/// What the running call is doing, for the live group line ("running", "reading").
public func groupDoing(_ rows: [ToolRow]) -> String? {
    guard let active = rows.last(where: { $0.status == .running || $0.status == .waiting }) else {
        return nil
    }
    if active.status == .waiting { return "waiting for approval" }
    return kindWords[toolKind(active.name)]?.doing ?? "working"
}

/// The rows a group shows. Open: all of them. Folded: only what must not hide, which is a call
/// that runs or waits (its approval buttons), and a call that failed.
public func visibleRows(_ rows: [ToolRow], open: Bool) -> [ToolRow] {
    if open || rows.count < groupFrom { return rows }
    return rows.filter(\.mustShow)
}
