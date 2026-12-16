import GaryKit
import Observation
import SwiftUI
import UIKit

/// A file on its way into a message: checked, uploaded at once (so sending is quick), shown as a
/// chip in the composer until the message goes.
struct PendingFile: Identifiable, Equatable {
    enum State: Equatable {
        case uploading, ready, failed
    }

    let id = UUID()
    var name: String
    var size: Int
    var kind: AttachKind
    var preview: UIImage?
    var state: State
    var ref: AttachmentRef?
    var error: String?
}

/// What the paperclip and the file chips work on: a chat's composer, or Home's. Files are
/// checked and uploaded at once (so sending is quick); the chips show how each goes.
@MainActor
protocol FileTray: AnyObject, Sendable {
    var files: [PendingFile] { get set }
    var problem: String? { get set }
    var client: GaryClient? { get }
    var thumbnails: ThumbnailCache? { get }
    /// No files can be added now (a turn runs).
    var attachLocked: Bool { get }
}

extension FileTray {
    var uploading: Bool { files.contains { $0.state == .uploading } }
    var readyFiles: [AttachmentRef] { files.compactMap { $0.state == .ready ? $0.ref : nil } }

    /// Check a file, then upload it at once; the chip shows how it goes.
    func add(data: Data, name: String, mediaType: String, preview: UIImage? = nil) {
        let count = files.filter { $0.state != .failed }.count
        let kind = attachKind(name: name, type: mediaType)
        if let why = refuseFile(name: name, size: data.count, type: mediaType, count: count) {
            refuse(name: name, size: data.count, kind: kind, preview: preview, why: why)
            return
        }
        let file = PendingFile(name: name, size: data.count, kind: kind, preview: preview, state: .uploading)
        files.append(file)
        guard let client else { return }
        let key = file.id
        let thumbnails = self.thumbnails
        Task { [weak self] in
            do {
                let ref = try await client.upload(data, name: name, mediaType: mediaType)
                self?.updateFile(key) {
                    $0.state = .ready
                    $0.ref = ref
                }
                if let preview { thumbnails?.keep(preview, for: ref.id) }
            } catch {
                let text = (error as? ApiError)?.message ?? error.localizedDescription
                self?.problem = text
                self?.updateFile(key) {
                    $0.state = .failed
                    $0.error = text
                }
            }
        }
    }

    /// A file that cannot go: why, above the composer, and a chip that shows it failed.
    func refuse(name: String, size: Int, kind: AttachKind, preview: UIImage? = nil, why: String) {
        problem = why
        files.append(PendingFile(name: name, size: size, kind: kind, preview: preview, state: .failed, error: why))
    }

    func remove(_ file: PendingFile) {
        files.removeAll { $0.id == file.id }
    }

    fileprivate func updateFile(_ key: UUID, _ change: (inout PendingFile) -> Void) {
        guard let index = files.firstIndex(where: { $0.id == key }) else { return }
        change(&files[index])
    }
}

/// What was typed, on its way as pixels from the composer to the new message (see
/// TextFlightOverlay). While it flies, the message's own text is held back.
struct SentFlight: Identifiable, Equatable {
    let id = UUID()
    let text: String
    /// Where the composer's text stood when it was sent: its box, in global coordinates.
    let from: CGRect
    let started = Date()
}

/// Quiff on its way from where it stood to under the newest message: out of the composer on a
/// new chat's first message (a jump), or down to the new message on a later one (a hop). While
/// it flies, the overlay draws it and the Quiff waiting at the end is hidden, so there is one.
struct QuiffFlight: Identifiable, Equatable {
    let id = UUID()
    /// Where Quiff stood when it took off: its view's box, in global coordinates.
    let from: CGRect
    /// jump or hop; the overlay fades instead when Motion is reduced.
    let kind: QuiffFlightKind
    /// It left the composer (the composer keeps its place until it has landed).
    let fromComposer: Bool
    let started = Date()
}

/// One chat: a stored session, or a new one that starts with its first message. Opens the
/// session with everything so far, attaches to a turn that runs (also one started on the PC),
/// and attaches again after the app was away or the network dropped.
@MainActor
@Observable
final class ChatModel: FileTray {
    enum Link: Equatable {
        case ok, reconnecting, lost
    }

    private(set) var id: String? = nil
    private(set) var session: SessionDetail? = nil
    var transcript = Transcript()
    var link: Link = .ok
    var problem: String? = nil
    var memory: MemoryState? = nil
    /// The save in `memory` is this window's news (a turn just ended here), not one that was
    /// already going when the chat was opened again: only news plays Quiff's memory animation.
    var memoryNews = false
    /// This window joined a turn that was already running (the chat was opened again): its
    /// recall is over, so Quiff does not play the memory animation for it.
    var joinedTurn = false
    /// The session's background processes, for the strip above the composer.
    var processes: [BackgroundProcess] = []
    @ObservationIgnored private var processWatch: Task<Void, Never>?
    var text = ""
    var files: [PendingFile] = []
    /// This chat is being compacted: this phone asked, another device did, or the agent did in the
    /// middle of a turn. The app keeps it per session (CompactionBoard), so another chat is not
    /// shown as compacting and this one is right when it is opened again.
    var compacting: Bool {
        guard let id else { return false }
        return app?.compactions.isCompacting(id) ?? false
    }
    var loading = false
    /// Goes up each time the session's messages were read in full (opened, read again), so the
    /// transcript shows the newest after each.
    var loads = 0
    /// The microphone is on and words go into `text`.
    var listening = false
    /// Said in place of the wave while the speech language is fetched (the first time only).
    var voiceNote: String? = nil
    /// What the microphone hears, for the wave over the composer. Not observed: the wave reads
    /// it once a frame.
    let meter = VoiceMeter()
    /// Why voice mode did not open, shown over the composer with the way to Settings > Voice.
    var voiceBlocked: String? = nil
    /// Counts recordings, and goes up when a message is sent: words that arrive late from an
    /// older recording are dropped instead of landing in an emptied composer.
    @ObservationIgnored private var voiceTake = 0
    /// What was typed, in flight to the new message (see SentFlight).
    private(set) var sentFlight: SentFlight? = nil
    /// Where the composer's text stands (global), written by the composer. Not observed.
    @ObservationIgnored var fieldRect: CGRect? = nil
    /// Where the newest message's text stands (global), written by its bubble, for the flight
    /// to land on. Not observed.
    @ObservationIgnored var sentRect: CGRect? = nil

    // a new chat: who answers, on which model and effort
    var draftAgent: String
    var draftModel: String? = nil
    var draftEffort: String? = nil
    /// Auto was picked for the new chat (API 34): its first message sends the model "auto".
    var draftAuto = false
    /// Who answers the next message in an Auto chat: the composer's switch, back to Auto after
    /// sending.
    var pick: AutoPick = .auto

    // for Quiff and haptics
    /// How the last turn ended, shown once (done or error) and then dropped.
    var ending: QuiffState? = nil
    /// A tool call that started, so Quiff shows it even when it ends before the next frame.
    var pulseState: QuiffState = .idle
    var pulseCount = 0
    var turnsDone = 0
    var errors = 0
    var approvalsAsked = 0
    /// When the turn on screen started, for the seconds next to Quiff.
    var turnStartedAt: Date? = nil
    /// Quiff in flight from the composer or from under the last answer (see QuiffFlight).
    private(set) var flight: QuiffFlight? = nil
    /// The chat opened as a new one: Quiff waits in the composer until the first message.
    let openedNew: Bool
    /// Where the live Quiff stands now (its view's box, global), written by the view that
    /// holds it: the composer before the first message, the transcript after. Not observed, so
    /// a scroll does not redraw the chat.
    @ObservationIgnored var quiffRect: CGRect? = nil
    /// Where the transcript's Quiff stands (global), for a flight to land on.
    @ObservationIgnored var liveRect: CGRect? = nil

    @ObservationIgnored private weak var app: AppModel?
    @ObservationIgnored private var following: Task<Void, Never>?
    @ObservationIgnored private var memoryWatch: Task<Void, Never>?
    @ObservationIgnored private var compactionWatch: Task<Void, Never>?
    @ObservationIgnored private var endingClear: Task<Void, Never>?

    init(app: AppModel, route: ChatRoute) {
        self.app = app
        switch route {
        // draftAgent first: it has no default, and setting an @Observable property uses self
        case .session(let id):
            self.draftAgent = "gary"
            self.openedNew = false
            self.id = id
        case .new(let agent):
            self.draftAgent = agent ?? "gary"
            self.openedNew = true
        }
    }

    var client: GaryClient? { app?.client }
    var isNew: Bool { id == nil }
    var agent: Agent {
        app?.agent(session?.summary.agentID ?? draftAgent) ?? .gary
    }
    /// The model this chat runs on, as "provider/model": the session's, or for a new chat the
    /// one picked, else the agent's, else Gary's default.
    var currentModel: String {
        if let model = session?.summary.model, !model.isEmpty { return model }
        if let draftModel { return draftModel }
        if !agent.model.isEmpty { return agent.model }
        return app?.status?.model ?? ""
    }

    /// The chat is in Auto: a fast model answers, and hands hard messages to the smart one (the
    /// chat's `currentModel`). A new chat is when Auto was picked for it, or nothing was and its
    /// agent's new chats start in Auto. Never on a Gary below API 34.
    var isAuto: Bool {
        guard app?.canAuto == true else { return false }
        if let session { return session.summary.isAuto }
        return draftAuto || (draftModel == nil && agent.auto)
    }

    /// "ask the smart model instead" is offered: an Auto chat whose newest answer the fast model
    /// wrote, while no turn runs.
    var canAskSmart: Bool {
        isAuto && !transcript.running && transcript.fastAnswered(chatModel: currentModel)
    }

    /// What the menu under "/" lists for this chat: its own commands, and /smart and /fast in Auto.
    var slashCommands: [SlashRow] {
        (id == nil ? [] : ChatModel.commands) + (isAuto ? autoSlashRows : [])
    }

    /// The effort picked for this chat; nil is the default.
    var currentEffort: String? { isNew ? draftEffort : session?.summary.effort }

    /// What "Default" means here: the agent's effort, else Gary's.
    var defaultEffort: String? { agent.effort ?? app?.models?.defaultEffort }

    var title: String {
        guard let session else { return isNew ? "New chat" : "" }
        return sessionTitle(session.summary.title, id: session.id)
    }
    /// Where this chat's unsent text is kept (see Drafts): the session, or the new chat's agent.
    var draftKey: String { Drafts.key(session: id, agent: draftAgent) }

    /// Keep the unsent text, so it is there when the chat is opened again.
    func keepDraft() {
        Drafts().save(draftKey, text)
    }

    var canSend: Bool {
        !transcript.running && !uploading
            && (!text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || !readyFiles.isEmpty)
    }

    /// Quiff is in the composer: a new chat before its first message, where the agent is picked.
    /// From the first message on it is in the transcript, under the newest content.
    var quiffInComposer: Bool { openedNew && transcript.items.isEmpty }

    /// The live Quiff: the turn's state while one runs, how it ended for a moment, saving
    /// to memory, asleep when Gary does not answer, and idle otherwise.
    var quiffState: QuiffState {
        if transcript.running {
            return transcript.quiffState(memory: !joinedTurn && (memory?.enabled ?? false))
        }
        if let ending { return ending }
        if !(app?.online ?? true) { return .sleeping }
        if memoryNews, memory?.enabled == true, (memory?.saving ?? 0) > 0 { return .memory }
        return .idle
    }

    // --- opening -----------------------------------------------------------------------------

    /// Draw what is stored, and attach to the session's turn if one runs.
    func open() async {
        guard let id, let client else { return }
        loading = transcript.items.isEmpty
        defer { loading = false }
        do {
            let detail = try await client.session(id, messages: true)
            session = detail
            problem = nil
            app?.compactions.seed(id, compacting: detail.compacting)
            watchProcesses()
            if compactionWatch == nil { watchCompaction() }
            if detail.running {
                var t = Transcript.from(
                    messages: Transcript.beforeRunningTurn(detail.messages), smart: autoSmart(detail))
                t.running = true
                joinedTurn = true
                transcript = t
                if turnStartedAt == nil { turnStartedAt = Date() }
                follow(client.attach(id, after: 0), after: 0)
                loads += 1
            } else {
                // no turn runs: a stream still open from before the app was away is stale
                following?.cancel()
                link = .ok
                transcript = Transcript.from(messages: detail.messages, smart: autoSmart(detail))
                watchMemory(news: false)
                loads += 1
            }
        } catch {
            problem = message(error)
            app?.noteFailure(error)
        }
    }

    /// The smart model of a chat in Auto (its model), for a hand-over line no answer names.
    private func autoSmart(_ detail: SessionDetail) -> String? {
        detail.summary.isAuto ? detail.summary.model : nil
    }

    /// The app came back to the foreground, or the network did: attach again from the last
    /// event seen, so nothing is drawn twice and nothing is missed.
    func resume() {
        guard let id, let client else { return }
        watchCompaction()
        if transcript.running {
            follow(client.attach(id, after: transcript.seq), after: transcript.seq)
        } else if session?.running == true || link == .lost {
            Task { await open() }
        }
    }

    /// The app was in the background (the PC may have been used meanwhile): read the session
    /// again and attach to its turn if one runs, the same way as opening it.
    func reload() async {
        await open()
    }

    func leave() {
        processWatch?.cancel()
        following?.cancel()
        memoryWatch?.cancel()
        compactionWatch?.cancel()
        compactionWatch = nil
        endingClear?.cancel()
    }

    // --- a turn ------------------------------------------------------------------------------

    /// A recording starts: its number, to hand back with what it hears.
    func beginVoice() -> Int {
        voiceTake += 1
        return voiceTake
    }

    /// Everything recording `take` has heard so far, for the composer.
    func heard(_ words: String, take: Int) {
        if take == voiceTake { text = words }
    }

    /// Recording `take` has to fetch its language first.
    func preparingVoice(_ take: Int) {
        if take == voiceTake, listening { voiceNote = "Getting this language ready. The first time takes a moment." }
    }

    /// Recording `take` is over.
    func endVoice(_ take: Int) {
        guard take == voiceTake else { return }
        listening = false
        voiceNote = nil
    }

    /// The flight of what was typed has landed: the message shows its own text.
    func endSentFlight(_ id: UUID) {
        if sentFlight?.id == id { sentFlight = nil }
    }

    /// What the chat does itself when it is sent (see `send`); the skills join them in the menu.
    static let commands = [SlashRow(name: "compress", about: "Compact this chat now", kind: .command)]

    /// Send what is in the composer. `fly`: what was typed flies up to the new message as pixels
    /// (the composer passes Motion; never with Motion reduced).
    func send(fly: Bool = false) async {
        let prompt = text.trimmingCharacters(in: .whitespacesAndNewlines)
        let attachments = readyFiles
        guard canSend, let client else { return }
        // the chat's own command (the menu under "/" lists it); "/skill" goes to the daemon
        if id != nil, attachments.isEmpty, prompt.lowercased() == "/compress" {
            Drafts().save(draftKey, "")
            text = ""
            await compact()
            return
        }
        // the draft goes with the message (a new chat's is under its agent, not the new id)
        let drafted = draftKey
        if id == nil {
            do {
                let created = try await client.startSession(
                    ChatChoice(agent: draftAgent, model: draftModel, effort: draftEffort, auto: draftAuto))
                // the same chat goes on with the new session: no new screen, so nothing is lost
                id = created.id
                session = created
            } catch {
                problem = message(error)
                errors += 1
                return
            }
        }
        guard let id else { return }
        Drafts().save(drafted, "")
        // Auto: the composer's switch or /smart and /fast overrule it for this message only
        let overrule = autoOverrule(prompt)
        pick = .auto
        // anything a recording still has to say stays out of the emptied composer
        voiceTake += 1
        sentRect = nil
        // what lands on the new message is what it shows: the words after /smart, not the command
        let typed = overrule.route == "again" ? "" : overrule.text
        if fly, let from = fieldRect, !typed.isEmpty, typed.count <= 600 {
            sentFlight = SentFlight(text: typed, from: from)
        } else {
            sentFlight = nil
        }
        text = ""
        files = []
        if overrule.route == "again" {
            show(askSmartLabel, attachments: [], route: "smart", again: true)
        } else {
            show(overrule.text, attachments: attachments, route: overrule.route)
        }
        follow(
            client.turn(id, text: overrule.text, attachments: attachments.map(\.id), auto: overrule.route),
            after: 0)
        // The first message names the session; show the title while the turn runs.
        Task {
            try? await Task.sleep(for: .milliseconds(900))
            await refreshSession()
        }
        Task { await app?.push?.askIfNeeded() }
    }

    /// What he said in voice mode, sent as his message with `voice: true` (API 25): for this turn
    /// the model answers in short spoken sentences. The composer's text stays as it is. False
    /// when it could not be sent (the problem line says why). `language`: the short code his words
    /// were heard in (API 29; "" on an older Gary), so the model answers in it.
    func sendSpoken(_ words: String, language: String = "") async -> Bool {
        let prompt = words.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !prompt.isEmpty, !transcript.running, let client else { return false }
        if id == nil {
            do {
                let created = try await client.startSession(
                    ChatChoice(agent: draftAgent, model: draftModel, effort: draftEffort, auto: draftAuto))
                // the same chat goes on with the new session
                id = created.id
                session = created
            } catch {
                problem = message(error)
                errors += 1
                return false
            }
        }
        guard let id else { return false }
        sentRect = nil
        sentFlight = nil
        show(prompt, attachments: [])
        follow(client.turn(id, text: prompt, voice: true, language: language), after: 0)
        Task {
            try? await Task.sleep(for: .milliseconds(900))
            await refreshSession()
        }
        return true
    }

    /// A next-step button under the last answer: the label is the owner's message in the chat,
    /// the prompt (the daemon expands a quality gate) is what the model gets. The composer's
    /// text stays as it is.
    func sendStep(_ step: NextStep) {
        guard let id, let client, !transcript.running else { return }
        show(step.label, attachments: [])
        follow(client.turn(id, text: step.prompt, step: step), after: 0)
    }

    /// What goes to the daemon for `prompt` in this chat: its text and `auto`. `/smart ...` and
    /// `/fast ...` typed in an Auto chat are read here, as the daemon would read them, so the
    /// message shows as he meant it; otherwise the composer's switch decides.
    func autoOverrule(_ prompt: String) -> (text: String, route: String?) {
        guard isAuto else { return (prompt, nil) }
        if let slash = autoSlash(prompt), id != nil || slash.route != "again" {
            return (slash.text, slash.route)
        }
        return (prompt, pick.route)
    }

    /// "Ask the smart model instead" under a fast answer: the smart model answers the last message
    /// again (API 34). The chat shows it as a small row.
    func askSmart() {
        guard let id, let client, canAskSmart else { return }
        show(askSmartLabel, attachments: [], route: "smart", again: true)
        follow(client.turn(id, text: "", auto: "again"), after: 0)
    }

    /// The message just sent, at once, with Quiff on its way to it.
    private func show(_ shown: String, attachments: [AttachmentRef], route: String? = nil, again: Bool = false) {
        problem = nil
        ending = nil
        // Quiff jumps out of the composer (the first message) or hops down to the new message
        let fromComposer = quiffInComposer
        if let from = quiffRect {
            flight = QuiffFlight(from: from, kind: fromComposer ? .jump : .hop, fromComposer: fromComposer)
        }
        turnStartedAt = Date()
        joinedTurn = false
        transcript.startTurn(text: shown, attachments: attachments, route: route, again: again)
        tellVoice()
    }

    /// The flight has landed: the Quiff at the end shows.
    func endFlight(_ id: UUID) {
        if flight?.id == id { flight = nil }
    }

    /// Read a turn's events until it ends, attaching again if the stream drops.
    private func follow(_ first: AsyncThrowingStream<WireEvent, any Error>, after: Int) {
        following?.cancel()
        guard let id, let client else { return }
        if processWatch == nil { watchProcesses() }  // a new chat has its id from now on
        if compactionWatch == nil { watchCompaction() }
        link = .ok
        following = Task { [weak self] in
            do {
                let end = try await followTurn(
                    first, after: after,
                    attach: { client.attach(id, after: $0) },
                    onEvent: { event in self?.apply(event) },
                    onReconnecting: { _, _ in self?.link = .reconnecting },
                    onReconnected: { self?.link = .ok })
                guard let self, !Task.isCancelled, end != .aborted else { return }
                self.link = end == .lost ? .lost : .ok
                if end == .lost { self.transcript.running = false }
            } catch {
                guard let self, !Task.isCancelled else { return }
                self.transcript.fail(self.message(error))
                self.transcript.running = false
                self.errors += 1
            }
            guard let self, !Task.isCancelled else { return }
            self.turnEnded()
        }
    }

    /// Voice mode hears of every change to the transcript from here, where it is made. It used to
    /// hear from a view's `onChange`, which SwiftUI runs once a frame at most: when a turn's last
    /// events came together (a short spoken answer does: its text, `turn_done` and `stream_end`
    /// in one read) the change that said the turn was over was dropped, and voice mode waited in
    /// Thinking for good.
    private func tellVoice() {
        guard let app, app.voice.isOpen(in: self) else { return }
        app.voice.follow(transcript)
    }

    private func apply(_ event: WireEvent) {
        let pendingBefore = transcript.pendingApprovals.count
        transcript.apply(event)
        tellVoice()
        switch event.type {
        case "tool_started":
            pulseState = quiffToolState(event.string("name"))
            pulseCount += 1
        case "approval_needed":
            if transcript.pendingApprovals.count > pendingBefore { approvalsAsked += 1 }
        case "turn_error":
            errors += 1
        case "session_title":
            // the titles model named this chat (API 23); the sidebar has it with its next load
            let title = event.string("title")
            if !title.isEmpty { session?.summary.title = title }
        case "tool_finished" where event.string("name") == artifactTool:
            if let made = event["artifact"]?.objectValue, let id = made["id"]?.stringValue {
                app?.artifactsChanged(made: ArtifactRef(id: id, version: made["version"]?.numberValue.map { Int($0) }))
            }
        default:
            break
        }
    }

    private func turnEnded() {
        transcript.running = false
        tellVoice()
        ending = transcript.quiffEndState
        if ending == .done { turnsDone += 1 }
        endingClear?.cancel()
        endingClear = Task { [weak self] in
            try? await Task.sleep(for: .seconds(2))
            guard !Task.isCancelled else { return }
            self?.ending = nil
        }
        Task { await refreshSession() }
        watchMemory()
        Task { await app?.refreshAgents() }
    }

    func refreshSession() async {
        guard let id, let client else { return }
        if let detail = try? await client.session(id) {
            session = detail
            app?.compactions.seed(id, compacting: detail.compacting)
        }
    }

    /// Follow this session's own events (API 32) for as long as the chat is open: they say when
    /// a compaction starts and ends, whoever started it. The stream's first event says whether
    /// one is going now, so a chat opened mid-compaction is right at once. Starts again with a
    /// pause when the stream drops.
    func watchCompaction() {
        compactionWatch?.cancel()
        compactionWatch = nil
        guard let id, let client else { return }
        // a daemon that is known to be older says nothing of compaction
        if let api = app?.health?.api, !hasCompaction(api) { return }
        compactionWatch = Task { [weak self] in
            while !Task.isCancelled {
                do {
                    for try await event in client.watch(id) {
                        guard let self, !Task.isCancelled else { return }
                        self.compactionEvent(event, session: id)
                    }
                } catch {
                    // dropped: try again below
                }
                try? await Task.sleep(for: .seconds(3))
            }
        }
    }

    private func compactionEvent(_ event: WireEvent, session watched: String) {
        guard watched == id else { return }  // not this chat's: never touches it
        let own = app?.compactions.isAsked(watched) ?? false
        app?.compactions.apply(event, session: watched)
        guard event.type == "compaction_ended" else { return }
        // the size changed: the meter reads it again, and a compaction that was not this phone's
        // (another device, the agent between two steps) shows in the transcript when no turn
        // runs here to draw it
        Task { [weak self] in
            await self?.refreshSession()
            guard let self, !own, !self.transcript.running, event["result"]?.objectValue != nil else { return }
            await self.open()
        }
    }

    /// Keep the background processes fresh while the chat is open: often while a turn or a
    /// process runs, now and then otherwise.
    func watchProcesses() {
        processWatch?.cancel()
        guard let id, let client else { return }
        processWatch = Task { [weak self] in
            while !Task.isCancelled {
                if let found = try? await client.processes(id) {
                    guard let self, !Task.isCancelled else { return }
                    if found != self.processes { self.processes = found }
                }
                let busy = self.map { $0.transcript.running || $0.processes.contains(where: \.running) } ?? false
                try? await Task.sleep(for: .seconds(busy ? 3 : 15))
            }
        }
    }

    func killProcess(_ process: BackgroundProcess) async {
        guard let id, let client else { return }
        do {
            try await client.killProcess(session: id, process: process.id)
            if let found = try? await client.processes(id) { processes = found }
        } catch {
            problem = message(error)
        }
    }

    /// While a finished turn is saved to memory, ask how it goes, every second.
    private func watchMemory(news: Bool = true) {
        memoryWatch?.cancel()
        memoryNews = news
        guard let id, let client else { return }
        memoryWatch = Task { [weak self] in
            for _ in 0..<30 {
                guard let state = try? await client.memoryState(id) else { return }
                guard let self, !Task.isCancelled else { return }
                self.memory = state
                let saving = state.enabled && (state.saving ?? 0) > 0
                if !saving { return }
                try? await Task.sleep(for: .seconds(1))
            }
        }
    }

    func interrupt() async {
        guard let id, let client else { return }
        do {
            try await client.interrupt(id)
        } catch {
            problem = message(error)
        }
    }

    func answer(_ row: ToolRow, approved: Bool) async {
        guard let id, let client else { return }
        transcript.answerApproval(id: row.id, approved: approved)
        tellVoice()
        do {
            try await client.answer(session: id, approval: row.id, approved: approved)
        } catch {
            transcript.approvalFailed(id: row.id)
            tellVoice()
            problem =
                (error as? ApiError)?.status == 404 ? "That approval is no longer waiting." : message(error)
            errors += 1
        }
    }

    func reply(_ row: ToolRow, answer: String?) async {
        guard let id, let client else { return }
        transcript.answerQuestion(id: row.id, answer: answer)
        tellVoice()
        do {
            try await client.answer(session: id, question: row.id, answer: answer)
        } catch {
            transcript.questionFailed(id: row.id)
            tellVoice()
            problem =
                (error as? ApiError)?.status == 404 ? "That question is no longer waiting." : message(error)
            errors += 1
        }
    }

    /// The answer to the question with this id, as the question card would send it (voice mode).
    func reply(question id: String, answer: String) async {
        for item in transcript.items {
            guard case .tools(_, let rows) = item, let row = rows.first(where: { $0.id == id }) else { continue }
            await reply(row, answer: answer)
            return
        }
    }

    func compact() async {
        guard let id, let client, let app, app.compactions.ask(id) else { return }
        problem = nil
        defer { app.compactions.answered(id) }
        do {
            let answer = try await client.compact(id)
            // the answer can come after the owner went to another chat: it is for this one only
            guard self.id == id else { return }
            if let result = answer.result {
                transcript.apply(
                    WireEvent(
                        "context_compacted",
                        [
                            "tokens_before": .number(Double(result.tokensBefore)),
                            "tokens_after": .number(Double(result.tokensAfter)),
                            "summarized": .bool(result.summarized),
                        ]))
                transcript.contextTokens = result.tokensAfter
            } else {
                problem = "Nothing to compact yet: the session is already small."
            }
            await refreshSession()
        } catch {
            guard self.id == id else { return }
            problem = message(error)
        }
    }

    /// Pick the model: kept as a draft on a new chat (sent with the first message), set on the
    /// session otherwise. False, with `problem` set, when Gary refused it.
    @discardableResult
    func setModel(_ model: String) async -> Bool {
        guard let id, let client else {
            draftModel = model
            draftAuto = false
            return true
        }
        do {
            session = try await client.setModel(id, model: model)
            problem = nil
            return true
        } catch {
            problem = "Could not switch to \(modelLabel(model)): \(message(error))"
            errors += 1
            app?.noteFailure(error)
            return false
        }
    }

    /// Pick Auto (API 34), the same way as a model: a draft on a new chat, a change of the
    /// session otherwise. Taken out of Auto again by picking any model.
    @discardableResult
    func setAuto() async -> Bool {
        guard let id, let client else {
            draftAuto = true
            draftModel = nil
            return true
        }
        do {
            session = try await client.setModel(id, model: autoModelWord)
            problem = nil
            return true
        } catch {
            problem = "Could not switch to Auto: \(message(error))"
            errors += 1
            app?.noteFailure(error)
            return false
        }
    }

    /// Pick the effort (nil = the default), the same way as the model.
    @discardableResult
    func setEffort(_ effort: String?) async -> Bool {
        guard let id, let client else {
            draftEffort = effort
            return true
        }
        do {
            session = try await client.setEffort(id, effort: effort)
            problem = nil
            return true
        } catch {
            problem = "Could not set effort to \(effort ?? "default"): \(message(error))"
            errors += 1
            app?.noteFailure(error)
            return false
        }
    }

    /// Who answers. A new chat just changes its draft (and drops a model picked for the other
    /// agent); a chat that has started belongs to its agent, so another agent starts a new chat.
    func chooseAgent(_ agent: String) {
        if isNew {
            if agent != draftAgent {
                draftModel = nil
                draftAuto = false
            }
            draftAgent = agent
        } else if agent != session?.summary.agentID {
            app?.newChat(agent: agent)
        }
    }

    // --- files (FileTray: add, remove, uploading and readyFiles are shared with Home) ---------

    var thumbnails: ThumbnailCache? { app?.thumbnails }
    /// No files are added while a turn runs.
    var attachLocked: Bool { transcript.running }

    func message(_ error: any Error) -> String {
        (error as? ApiError)?.message ?? error.localizedDescription
    }
}
