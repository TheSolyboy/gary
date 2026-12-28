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
    /// A delegate call's subagents (API 36: they may work on after the call returned).
    public var children: [ChildRow] = []
    /// The approval a subagent waits for, shown as a row of its own (no tool call of this chat).
    public var childApproval = false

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
            || question?.state == .pending || children.contains(where: \.working)
    }
}

public enum NoticeTone: String, Sendable, Equatable {
    /// `note`: what Gary tells about the chat (a delegate turn's subagents, API 36)
    case error, muted, note
}

public enum Item: Sendable, Equatable, Identifiable {
    case user(key: String, text: String, attachments: [AttachmentRef])
    /// Gary wrote it from his main thread, in a session he made (API 38): not the owner's words.
    case fromMain(key: String, text: String)
    /// What came back from the sessions he made, on his own page: a card for each.
    case reports(key: String, cards: [CrewCard])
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

    public var id: String {
        switch self {
        case .user(let key, _, _), .text(let key, _), .tools(let key, _),
            .recall(let key, _, _, _), .compacted(let key, _, _, _), .summary(let key, _),
            .skill(let key, _),
            .notice(let key, _, _), .artifact(let key, _), .sent(let key, _), .review(let key, _),
            .steps(let key, _), .fromMain(let key, _), .reports(let key, _):
            return key
        }
    }

    /// A message the turn after it answers: the owner's, or Gary's own in a session he made.
    public var isMessage: Bool {
        switch self {
        case .user, .fromMain: true
        default: false
        }
    }

    /// The kind, as a word (for tests and accessibility identifiers).
    public var kind: String {
        switch self {
        case .user: "user"
        case .fromMain: "fromMain"
        case .reports: "reports"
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
    /// Gary chose to say nothing in this turn of his own (`turn_silent`, API 37): once it is over
    /// the chat is read again, and the turn is not in it.
    public var silent = false
    var nextKey = 0
    /// Of which older message the keys are now (its number in the chat): "" for what came after.
    var keyScope = ""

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

    mutating func newKey() -> String {
        nextKey += 1
        return keyScope.isEmpty ? "k\(nextKey)" : "b\(keyScope)-\(nextKey)"
    }

    // --- building ------------------------------------------------------------------------------

    /// The transcript of a stored session, or of a part of it that begins with message number
    /// `first`. What is from message `anchor` on is counted from there, and what is before it by
    /// its own number, so older messages that come in change no key of what is on screen.
    public static func from(
        messages: [StoredMessage], children: [ChildSession] = [], first: Int = 0, anchor: Int = 0
    ) -> Transcript {
        var t = Transcript()
        var cards: Set<String> = []
        for (index, message) in messages.enumerated() {
            if first + index <= anchor {
                t.keyScope = first + index < anchor ? String(first + index) : ""
                t.nextKey = 0
            }
            // a turn of Gary's own in which he said nothing
            if message.meta?["silent"]?.boolValue == true { continue }
            let before = t.items.count
            t.add(message, cards: &cards)
            if message.role == "assistant" { t.stamp(from: before, model: message.meta?["model"]?.stringValue) }
            t.after(message.meta, last: index == messages.count - 1 && first + index >= anchor)
        }
        if !t.keyScope.isEmpty {
            t.keyScope = ""
            t.nextKey = 0
        }
        if !children.isEmpty { t.attach(children) }
        return t
    }

    /// Older messages, before everything here (a turn may be running at the other end).
    public mutating func prepend(_ older: Transcript) {
        items = older.items + items
        models.merge(older.models) { mine, _ in mine }
    }

    /// The subagents of each stored delegate call, under its row (API 36).
    mutating func attach(_ children: [ChildSession]) {
        for index in items.indices {
            guard case .tools(let key, var rows) = items[index] else { continue }
            var changed = false
            for at in rows.indices where rows[at].name == "delegate" {
                let mine = children.filter { $0.parentCall == rows[at].id }
                if !mine.isEmpty {
                    rows[at].children = mine.map { ChildRow(session: $0) }
                    changed = true
                }
            }
            if changed { items[index] = .tools(key: key, rows: rows) }
        }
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
                    // a note from Gary, not the user's words; a delegate turn's is drawn as one
                    if let line = delegateNoteLine(text) { items.append(.notice(key: newKey(), tone: .note, text: line)) }
                    // and so is each job's that delivered in the orchestrator
                    for line in jobNoteLines(text) { items.append(.notice(key: newKey(), tone: .note, text: line)) }
                    // what his sessions answered: cards
                    report(storedReports(message, note: text))
                    continue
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
            } else if message.meta?["from"]?.stringValue == "orchestrator" {
                fromMain(text)
            } else if !text.isEmpty || !files.isEmpty {
                items.append(.user(key: newKey(), text: text, attachments: files))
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
            } else if part.type == "tool_use", let id = part.id {
                appendTool(
                    ToolRow(id: id, name: part.name ?? "tool", summary: part.summary ?? "", status: .ok))
            }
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
    public mutating func startTurn(text: String, attachments: [AttachmentRef] = []) {
        // the next-step buttons go once a new message is sent
        items.removeAll { $0.kind == "steps" }
        items.append(.user(key: newKey(), text: text, attachments: attachments))
        running = true
        seq = 0
        step = nil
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
        case "approval_needed" where !event.string("child_id").isEmpty:
            // a subagent waits (API 36: also after the turn that made it): a row of its own
            // with the usual card, answered through the chat
            let id = event.string("id")
            let approval = Approval(reason: "\(event.string("child")) asks. \(event.string("reason"))", state: .pending)
            updateChild(id: event.string("child_id")) { child in
                child.doing = "waiting for approval"
                child.approvalID = id
            }
            if row(id: id) == nil {
                var asked = ToolRow(
                    id: id, name: event.optionalString("name") ?? "tool", summary: event.string("summary"),
                    status: .waiting, approval: approval, startedAt: now)
                asked.childApproval = true
                appendTool(asked)
            } else {
                updateRow(id: id) { row in
                    if row.approval?.state == .pending || row.approval == nil {
                        row.status = .waiting
                        row.approval = approval
                    }
                }
            }
        case "subagent_started":
            let child = ChildRow(id: event.string("child_id"), name: event.string("name"), state: "queued")
            updateRow(id: event.string("call_id")) { row in row.children.append(child) }
        case "subagent_update":
            let doing = event.string("doing")
            var settled: String? = nil
            updateChild(id: event.string("child_id")) { child in
                child.state = "running"
                child.doing = doing
                if doing != "waiting for approval", let asked = child.approvalID {
                    settled = asked
                    child.approvalID = nil
                }
            }
            if let settled { settleApproval(id: settled, approved: true) }
        case "subagent_finished":
            let state = event.string("state")
            var settled: String? = nil
            updateChild(id: event.string("child_id")) { child in
                child.state = state.isEmpty ? "done" : state
                child.doing = ""
                settled = child.approvalID
                child.approvalID = nil
            }
            if let settled { settleApproval(id: settled, approved: false) }
        case "subagents_reported":
            let text = subagentsNote(event)
            if !noteSinceUser(text) { items.append(.notice(key: newKey(), tone: .note, text: text)) }
        case "jobs_reported":
            // a job turn in the orchestrator (API 37): what each job delivered is this turn's
            // message, drawn like a stored one, once
            for job in event["jobs"]?.arrayValue ?? [] {
                let text = job["text"]?.stringValue ?? ""
                if !text.isEmpty, !noteSinceAnswer(text) {
                    items.append(.notice(key: newKey(), tone: .note, text: text))
                }
            }
        case "sessions_reported":
            // what came back from his sessions starts this turn (API 38)
            report((event["sessions"]?.arrayValue ?? []).compactMap { CrewCard(report: $0) })
        case "from_orchestrator":
            fromMain(event.string("text"))
        case "turn_silent":
            silent = true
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
                if rows[at].childApproval, rows[at].approval?.state == .approved {
                    // a subagent's approval that was given: the subagent goes on, not this turn
                    rows[at].status = .ok
                } else {
                    rows[at].status = .stopped
                }
                // a call that was still open when its turn ended (not one that returned while its
                // subagents work in the background): its subagents ended with it
                for child in rows[at].children.indices where rows[at].children[child].working {
                    rows[at].children[child].state = "stopped"
                }
                changed = true
            }
            if changed { items[index] = .tools(key: key, rows: rows) }
        }
    }

    /// Change the subagent with this session id, under whichever delegate row it is.
    mutating func updateChild(id: String, _ change: (inout ChildRow) -> Void) {
        for index in items.indices.reversed() {
            guard case .tools(let key, var rows) = items[index] else { continue }
            for at in rows.indices {
                if let child = rows[at].children.firstIndex(where: { $0.id == id }) {
                    change(&rows[at].children[child])
                    items[index] = .tools(key: key, rows: rows)
                    return
                }
            }
        }
    }

    /// A subagent's approval row, once it moved on (approved) or ended (no longer waiting).
    mutating func settleApproval(id: String, approved: Bool) {
        updateRow(id: id) { row in
            if row.approval?.state == .pending || row.approval?.state == .sending {
                row.approval?.state = approved ? .approved : .denied
            }
            row.status = row.approval?.state == .approved ? .ok : .denied
        }
    }

    /// A note with these words stands after the last answer: the stored note of a turn being
    /// followed. The same job in an earlier turn has Gary's answer after it.
    func noteSinceAnswer(_ text: String) -> Bool {
        for item in items.reversed() {
            if case .text = item { return false }
            if case .notice(_, .note, let drawn) = item, drawn == text { return true }
        }
        return false
    }

    /// The same note was drawn since the last message of the user (a turn followed again).
    func noteSinceUser(_ text: String) -> Bool {
        for item in items.reversed() {
            if item.isMessage { return false }
            if case .notice(_, _, let drawn) = item, drawn == text { return true }
        }
        return false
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
