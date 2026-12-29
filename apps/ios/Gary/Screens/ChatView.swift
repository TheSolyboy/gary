import GaryKit
import SwiftUI

extension View {
    @ViewBuilder
    fileprivate func garyChatScrollEdge() -> some View {
        if #available(iOS 26, *) {
            scrollEdgeEffectStyle(.hard, for: .top)
        } else {
            toolbarBackground(.regularMaterial, for: .navigationBar)
                .toolbarBackground(.visible, for: .navigationBar)
        }
    }

    /// A bar of the chat's own over the transcript, under the title bar. iOS 18 has no scroll
    /// edge to join it to, so there it wears the title bar's material.
    @ViewBuilder
    func garyTopBar(@ViewBuilder _ bar: () -> some View) -> some View {
        if #available(iOS 26, *) {
            safeAreaBar(edge: .top, spacing: 0, content: bar)
        } else {
            safeAreaInset(edge: .top, spacing: 0) {
                bar().background(.regularMaterial, ignoresSafeAreaEdges: [])
            }
        }
    }
}

/// The chat: the app's one main screen. Opens the session with everything so far and attaches to
/// a turn that runs there, also one started on the PC; reads it all again when the app comes
/// back from the background. A new chat stores nothing until its first message.
struct ChatView: View {
    let route: ChatRoute
    @Environment(AppModel.self) private var app
    @State private var chat: ChatModel?

    var body: some View {
        Group {
            if let chat {
                ChatScreen(chat: chat)
            } else {
                Color.clear
            }
        }
        // the pixels are out at the edges only: they keep out of the transcript (garyCalm)
        .garyChatScreen()
        .task {
            guard chat == nil else { return }
            let model = ChatModel(app: app, route: route)
            // a message from Home's composer, Home's quick start, else what was typed here last
            // time and not sent
            let stored = !model.isNew
            let unsent = Drafts().load(model.draftKey)
            let start = app.takeStart()
            model.text = start?.text ?? app.takeDraft() ?? unsent
            if let start { model.files = start.files }
            chat = model
            // in a task of its own: while Home gives way, this view can go and come back, which
            // ends the view's task, and the message must not end with it ("Stopped.")
            await Task {
                await model.open()
                if start != nil { await model.begin(setAside: stored ? unsent : "") }
            }.value
            // Home's talk button opened this stored chat for voice mode: now that it is read
            if stored, app.takeVoiceRequest() {
                if let why = talkWhy(app.talk(busy: model.transcript.running)) {
                    model.voiceBlocked = why
                } else {
                    app.voice.open(in: model, app: app)
                }
            }
            demo(model)
        }
        .onChange(of: app.sessionRenames) {
            Task { await chat?.refreshSession() }
        }
    }

    /// The states the screenshots show (see apps/ios/ci/screenshots.sh).
    private func demo(_ model: ChatModel) {
        switch app.launch.demo {
        case "fork":
            // Fork, as the chat's menu in the side bar does it (screenshots.sh); the fork it
            // opens does not fork again
            if model.session?.forkedFrom == nil, let id = model.session?.id {
                Task { _ = await app.fork(session: id) }
            }
        case "attachments":
            model.text = "Compare these two, please."
            model.files = [
                PendingFile(name: "receipt.jpg", size: 482_113, kind: .image, preview: DemoImages.receipt, state: .ready),
                PendingFile(name: "invoice-1124.pdf", size: 88_213, kind: .pdf, state: .ready),
                PendingFile(name: "IMG_2210.HEIC", size: 2_410_000, kind: .image, preview: DemoImages.photo, state: .uploading),
            ]
        default:
            break
        }
    }
}

struct ChatScreen: View {
    @Bindable var chat: ChatModel
    @Environment(AppModel.self) private var app
    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.garyMotion) private var motion
    @State private var position = ScrollPosition(edge: .bottom)
    @State private var atBottom = true
    /// The newest is kept in view. Only his own finger ends it (a scroll up to read), and it is on
    /// again when he is back at the bottom, taps the arrow or sends a message.
    @State private var follow = true
    /// The part of the chat that is laid out, with real heights (see TranscriptWindow).
    @State private var window = TranscriptWindow()
    @State private var hold = ScrollHold()
    /// Where he is in what is laid out: older messages come in when he nears its top.
    @State private var top = Top.far
    @State private var phase = ScrollPhase.idle
    /// Older messages are on their way in.
    @State private var asking: Task<Void, Never>?
    @State private var appeared = false
    /// The app went to the background: coming back reads the chat again.
    @State private var wasAway = false
    @State private var choosing = false
    /// The artifact a card opened, in a sheet over the chat.
    @State private var artifact: ArtifactRef?
    /// Where a card of Gary's in the transcript can be read now (the approval checks it).
    @State private var readArea: CGRect?

    /// The transcript in its scroll view, with what follows the scrolling. Apart from `body`
    /// so each of the two is small enough for the compiler to type-check.
    private var scroller: some View {
        let blocks = chatBlocks(chat.transcript.items)
        // next-step buttons under the last answer only, and not while a turn runs
        let stepsIn = chat.transcript.running ? nil : blocks.last?.id
        let newest = blocks.last(where: { $0.user != nil })?.id
        let start = first(of: blocks)
        // the chat's own beginning is laid out
        let whole = start == 0 && !chat.hasOlder
        return ScrollView {
            // not lazy: a lazy stack guesses the heights it has not seen, and the bottom with them
            VStack(alignment: .leading, spacing: CGFloat(spaced(22, .messages, Look.shared.paint.theme))) {
                if chat.isNew && chat.transcript.items.isEmpty {
                    NewChatHeader(chat: chat)
                }
                if chat.hasOlder, start == lowest(of: blocks), !blocks.isEmpty {
                    HStack {
                        Spacer()
                        ProgressView().tint(Palette.orange)
                        Spacer()
                    }
                    .accessibilityLabel("Reading older messages")
                    .accessibilityIdentifier("older-messages")
                }
                if whole, let origin = chat.session?.forkedFrom {
                    ForkedFromRow(origin: origin) { id in app.open(session: id) }
                }
                if whole, chat.isMade {
                    MadeNote(
                        maker: app.makerName(chat.session?.summary), agent: chat.agent,
                        page: chat.session?.summary.orchestratorRef?.id)
                }
                ForEach(blocks[start...]) { block in
                    Group {
                        if case .fromMain(_, let text)? = block.user {
                            FromMainBubble(text: text, maker: app.makerName(chat.session?.summary))
                        } else if case .user(_, let text, let files)? = block.user {
                            // what was typed lands on the newest message as pixels
                            UserBubble(
                                text: text, attachments: files, session: chat.session?.id,
                                landing: block.id == newest ? chat : nil, named: chat.isMade)
                        } else {
                            // the newest answer has the live Quiff under it instead of a portrait
                            let who = chat.transcript.answerModels(of: block.items)
                            AgentBlock(
                                agent: chat.agent, items: block.items,
                                // the model that wrote it: the voice model's for a spoken answer,
                                // the chat's own for an old chat or a daemon that does not say
                                label: modelLabel(who.model ?? chat.currentModel), answeredBy: who.by,
                                openTools: app.launch.demo == "tools-open",
                                portrait: chat.quiffInComposer || block.id != blocks.last?.id,
                                onAnswer: { row, approved in Task { await chat.answer(row, approved: approved) } },
                                onReply: { row, answer in Task { await chat.reply(row, answer: answer) } },
                                onOpenArtifact: { ref in openArtifact(ref) },
                                session: chat.session?.id,
                                onStep: block.id == stepsIn ? { step in chat.sendStep(step) } : nil,
                                onStopChild: stopChild,
                                headed: !chat.isMain,
                                onOpenSession: { id in app.open(session: id, from: chat.isMain ? chat.id : nil) })
                        }
                    }
                    .modifier(ProbedRow(probe: app.scrollProbe, id: block.id))
                }
                if chat.loading {
                    HStack {
                        Spacer()
                        ProgressView().tint(Palette.orange)
                        Spacer()
                    }
                }
                // once the chat has started, Quiff works here, under the newest content
                // (on Gary's own page he is at the top)
                if !chat.quiffInComposer && !chat.isMain {
                    LiveQuiffRow(chat: chat)
                }
            }
            .padding(.horizontal, 16)
            .padding(.top, 12)
            .padding(.bottom, 8)
            .background { ScrollFinder(hold: hold) }
        }
        .scrollDismissesKeyboard(.interactively)
        // a picture's Save says why it failed in the problem line above the composer
        .environment(\.pictureProblem, { words in chat.problem = words })
        .environment(\.pictureGrows, { y in if !follow, hold.isAbove(y) { hold.holdForAbove() } })
        // a tap on the transcript (not on a button in it) puts the keyboard away
        .onTapGesture { app.dismissKeyboard() }
        .scrollPosition($position)
        .defaultScrollAnchor(.bottom)
        // what grows pushes up while the newest is followed; else what he reads stays where it is
        .defaultScrollAnchor(follow ? .bottom : .top, for: .sizeChanges)
        .onScrollGeometryChange(for: Bool.self) { below($0) <= 80 } action: { _, bottom in
            atBottom = bottom
        }
        .onScrollGeometryChange(for: Top.self) { geometry in
            let shown = geometry.containerSize.height
            if geometry.contentSize.height < shown * 2 { return .short }
            return geometry.contentOffset.y + geometry.contentInsets.top < shown * 1.5 ? .near : .far
        } action: { _, next in
            top = next
        }
        .onChange(of: reach(blocks)) { _, reach in
            if reach.wantsOlder || reach.wantsPage { older() }
        }
        .onChange(of: follow, initial: true) { _, follow in chat.reading = !follow }
        // followed, at rest, and yet not at the bottom (it grew by itself): there it goes; and what
        // he had scrolled up through is let go of
        .onChange(of: Rest(follow: follow && phase == .idle, bottom: atBottom), initial: true) { _, rest in
            guard rest.follow else { return }
            if !rest.bottom {
                toBottom()
            } else if blocks.count - start > TranscriptWindow.page * 3 {
                window.follow()
            }
        }
        .onScrollPhaseChange { _, next, context in
            phase = next
            app.scrollProbe?.note("phase \(next) below=\(Int(below(context.geometry)))")
            switch next {
            case .interacting, .decelerating:
                // his finger moves it, or did: nothing pulls him down meanwhile. A short flick in a
                // busy moment is told only as the second (seen when an answer had just begun).
                follow = false
                window.hold(count: blocks.count)
            case .idle:
                if !follow, below(context.geometry) <= 80 { follow = true }
            default:
                break
            }
        }
        .onScrollGeometryChange(for: ScrollGeometry.self) { $0 } action: { _, g in
            app.scrollProbe?.scrolled(g)
        }
        .onGeometryChange(for: CGRect.self) { $0.frame(in: .global) } action: { app.scrollProbe?.readable($0) }
        .onChange(of: "\(blocks.last?.id ?? "") \(newest ?? "") \(atBottom)", initial: true) { _, _ in
            app.scrollProbe?.chat(last: blocks.last?.id, newest: newest, filled: blocks.count > 6, bottom: atBottom)
        }
        .onChange(of: chat.transcript) { _, transcript in
            // keep the newest text in view, unless the user scrolled up to read
            if follow { position.scrollTo(edge: .bottom) }
            // (voice mode follows the transcript from ChatModel, never from here: an onChange
            // runs once a frame and would miss the end of a short turn)
        }
        .onChange(of: chat.link) { _, link in
            if link == .lost, app.voice.isOpen(in: chat) { app.voice.lost() }
        }
        // the messages were read (opened, or again after the app was away): show the newest;
        // a chat sometimes opened empty until it was scrolled
        .onChange(of: chat.loads) { _, _ in
            if follow { toBottom() }
        }
        .onChange(of: app.picturesLoaded) { _, _ in
            if follow { toBottom() }
        }
        // his own message is always seen, also when he had scrolled up
        .onChange(of: chat.sends) { _, _ in toBottom() }
        // the screen's glow keeps out of the transcript, and holds its frame under a sheet
        .garyCalm()
        .garyCalmCovered(artifact != nil || choosing)
        // where a card in the transcript can be read: the scroll view less its bars, the composer
        // and the keyboard (they are its safe area), in the screen's coordinates
        .onGeometryChange(for: CGRect.self) { proxy in
            readableArea(proxy)
        } action: { area in
            readArea = area
        }
        .environment(\.cardArea, readArea)
        // voice mode's panel holds the approval card while it is open (and has not failed)
        .environment(\.approvalInPanel, app.voice.isOpen(in: chat) && app.voice.state.failure == nil)
    }

    /// Stop on a subagent that works (API 36); nil against an older daemon.
    private var stopChild: ((String) -> Void)? {
        guard hasBackgroundDelegation(app.health?.api) else { return nil }
        let model = chat
        return { child in Task { await model.stopChild(child) } }
    }

    var body: some View {
        scroller
        .overlay(alignment: .bottomTrailing) {
            if !atBottom && !chat.transcript.items.isEmpty {
                Button {
                    toBottom(animated: motion)
                } label: {
                    Image(systemName: "arrow.down")
                        .font(.system(size: 15, weight: .semibold))
                        .frame(width: 40, height: 40)
                        .garyGlass(20)
                        // all of it, not the arrow's own lines: a tap beside them went to the chat
                        .contentShape(Circle())
                }
                .buttonStyle(.plain)
                .padding(.trailing, 16)
                .padding(.bottom, 10)
                .accessibilityLabel("Scroll to the newest")
                .accessibilityIdentifier("scroll-to-bottom")
                .transition(.opacity)
            }
        }
        .safeAreaInset(edge: .bottom, spacing: 0) {
            // the scroll view runs under the composer: the calm area ends at its top. Voice mode
            // takes the composer's place.
            if app.voice.isOpen(in: chat) {
                VoicePanel(chat: chat)
                    .garyCalmFloor()
            } else {
                Composer(chat: chat)
                    .garyCalmFloor()
            }
        }
        // Quiff in flight from the composer (or from under the last answer) to the new message
        .overlay {
            if let flight = chat.flight {
                QuiffFlightOverlay(chat: chat, flight: flight)
                    .id(flight.id)
            }
        }
        // what was typed, as pixels on their way from the composer to the new message
        .overlay {
            if let sent = chat.sentFlight {
                TextFlightOverlay(chat: chat, flight: sent)
                    .id(sent.id)
            }
        }
        .sheet(item: $artifact) { ref in
            NavigationStack {
                ArtifactViewer(ref: ref, inChat: true)
            }
            .presentationDetents([.large])
            .presentationDragIndicator(.visible)
        }
        .modifier(GaryPage(chat: chat, choose: choose))
        // the transcript showed through the title bar when scrolled; a hard edge keeps it clean
        .garyChatScrollEdge()
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarLeading) {
                leading
            }
            ToolbarItem(placement: .principal) {
                if !chat.isMain {
                    ChoiceChip(chat: chat, action: choose)
                }
            }
            ToolbarItemGroup(placement: .topBarTrailing) {
                Button {
                    app.newChat()
                } label: {
                    Image(systemName: "square.and.pencil")
                }
                .accessibilityLabel("New chat")
                .accessibilityIdentifier("new-chat")
                Button {
                    app.show(.memory)
                } label: {
                    Image(systemName: "circle.hexagongrid")
                }
                .accessibilityLabel("Memory")
                .accessibilityIdentifier("memory")
            }
        }
        .sheet(isPresented: $choosing) {
            ChoiceSheet(chat: chat)
                .presentationDetents(app.launch.demo?.hasPrefix("context") == true ? [.large] : [.medium, .large])
                .presentationDragIndicator(.visible)
        }
        .sensoryFeedback(.warning, trigger: chat.approvalsAsked)
        .sensoryFeedback(.success, trigger: chat.turnsDone)
        // a finished turn used some of the Claude plan: the side bar's usage row reads it again
        .onChange(of: chat.turnsDone) {
            Task { await app.refreshPlan() }
        }
        .sensoryFeedback(.error, trigger: chat.errors)
        .onAppear {
            if appeared { chat.resume() }
            appeared = true
            if app.launch.demo == "picker" || app.launch.demo?.hasPrefix("context") == true { choosing = true }
            // back from Settings > Voice: the line that sent the owner there is out of date
            chat.voiceBlocked = nil
            // a screenshot: Talk with Gary over a draft
            if app.launch.demo == "draft" { chat.text = "Remind me to call the garage tomorrow" }
            // Home's talk button opened this chat for voice mode
            if chat.isNew, app.takeVoiceRequest() { app.voice.open(in: chat, app: app) }
            voiceDemo()
            Task { await app.voice.refresh(app.client, api: app.health?.api) }
        }
        .task(id: chat.transcript.items.count) {
            // the artifact screenshot: the first card's artifact opens by itself
            guard app.launch.demo == "artifact-sheet", artifact == nil else { return }
            for item in chat.transcript.items {
                if case .artifact(_, let card) = item, let id = card.id {
                    openArtifact(ArtifactRef(id: id, version: card.version))
                    return
                }
            }
        }
        .onDisappear {
            chat.leave()
            // leaving the chat ends voice mode; the chat stays as it is
            if app.voice.isOpen(in: chat) { app.voice.close() }
        }
        .onChange(of: scenePhase) { _, phase in
            switch phase {
            case .active:
                chat.seeIfShown()
                app.push?.setWatch(nil)
                if wasAway {
                    // the phone kept a stale chat (and "Gary does not answer") until another
                    // chat was opened: ask again, then read the session as when opening it
                    wasAway = false
                    Task {
                        await app.refreshStatus()
                        await chat.reload()
                    }
                } else {
                    chat.resume()
                }
            case .background:
                wasAway = true
                app.dismissKeyboard()
                // no listening in the background: voice mode waits for him to go on
                if app.voice.isOpen(in: chat) { app.voice.pauseForBackground() }
                // a turn that ends while the app is away sends a notification (gary serve, API 10)
                app.push?.setWatch(chat.transcript.running ? chat.session?.id : nil)
            default:
                break
            }
        }
    }

    /// Model, effort and context (and on an ordinary chat the agent), in a sheet.
    private func choose() {
        app.dismissKeyboard()
        choosing = true
    }

    /// The side bar's button, or the way back: in a session opened from an orchestrator's page to
    /// that page, and from there to the list it was opened from (the side bar still opens with a
    /// swipe).
    @ViewBuilder
    private var leading: some View {
        if let page = app.cameFrom {
            Button {
                app.open(session: page)
            } label: {
                Image(systemName: "chevron.left")
            }
            .accessibilityLabel("Back to \(app.orchestrator(page)?.name ?? app.mainAgent.name)")
            .accessibilityIdentifier("back-to-gary")
        } else if app.fromList, chat.isMain {
            Button {
                app.show(.orchestrators)
            } label: {
                Image(systemName: "chevron.left")
            }
            .accessibilityLabel("Back to Orchestrators")
            .accessibilityIdentifier("back-to-orchestrators")
        } else {
            Button {
                app.setSidebar(true)
            } label: {
                Image(systemName: "sidebar.left")
            }
            .accessibilityLabel("Chats and settings")
            .accessibilityIdentifier("sidebar")
        }
    }

    /// Voice mode's states for the screenshots (apps/ios/ci/screenshots.sh): the simulator has no
    /// microphone, so a still state with a voice that is not there.
    private func voiceDemo() {
        let phases: [String: VoicePhase] = [
            "voice-listening": .listening, "voice-hearing": .hearing, "voice-thinking": .thinking,
            "voice-speaking": .speaking, "voice-waiting": .waiting, "voice-failed": .failed,
        ]
        if app.launch.demo == "voice-handover" {
            // a subagent works for the voice model
            app.voice.showDemo(
                .thinking, in: chat, helper: "A subagent is working on it · 1 task: Add milk to the list")
            return
        }
        guard let demo = app.launch.demo, let phase = phases[demo] else {
            // the Talk button tapped: voice mode, or the line saying why not
            if app.launch.demo == "voice-open" { app.voice.open(in: chat, app: app) }
            return
        }
        app.voice.showDemo(phase, in: chat)
    }

    /// To the newest, and stay there.
    private func toBottom(animated: Bool = false) {
        app.scrollProbe?.note("to the bottom")
        follow = true
        if animated, hold.toEnd(animated: true) { return }
        position.scrollTo(edge: .bottom)
    }

    /// Older messages over what he reads, which stays where it is.
    private func page() {
        let count = chatBlocks(chat.transcript.items).count
        if !follow { hold.holdForAbove() }
        _ = window.older(count: count)
    }

    /// A page of older messages when this layout is done, and the next when that page is laid out
    /// and he is still near the top: two at once would be held as one.
    private func older() {
        guard asking == nil else { return }
        asking = Task {
            try? await Task.sleep(for: .milliseconds(50))
            while !Task.isCancelled {
                if wantsOlder {
                    page()
                } else if reach(chatBlocks(chat.transcript.items)).wantsPage, let more = await chat.fetchOlder() {
                    // in one go with the window: what is laid out stays the same, but for an
                    // answer whose beginning was not here
                    if !follow { hold.holdForAbove() }
                    guard let count = chat.add(more) else { break }
                    window.prepended(count)
                } else {
                    break
                }
                try? await Task.sleep(for: .milliseconds(350))
            }
            asking = nil
        }
    }

    private var wantsOlder: Bool {
        reach(chatBlocks(chat.transcript.items)).wantsOlder && (hold.short || (!follow && hold.nearTop))
    }

    /// The first block that can be laid out. An answer whose beginning is not here yet waits for
    /// it, so that it does not change where it stands.
    private func lowest(of blocks: [ChatBlock]) -> Int {
        chat.hasOlder && blocks.count > 1 && blocks[0].user == nil ? 1 : 0
    }

    /// The first block that is laid out.
    private func first(of blocks: [ChatBlock]) -> Int {
        max(window.start(of: blocks.count), lowest(of: blocks))
    }

    private func reach(_ blocks: [ChatBlock]) -> Reach {
        Reach(
            top: top, phase: phase, above: first(of: blocks) - lowest(of: blocks), follow: follow,
            hasOlder: chat.hasOlder)
    }

    private enum Top { case far, near, short }

    private struct Reach: Equatable {
        let top: Top
        let phase: ScrollPhase
        /// How many blocks are here and not laid out.
        let above: Int
        let follow: Bool
        /// Gary has more.
        let hasOlder: Bool

        /// Not under his finger: what it holds would move.
        private var free: Bool { phase != .interacting && phase != .tracking }

        /// More of what is here is to be laid out.
        var wantsOlder: Bool {
            above > 0 && free && (top == .short || (top == .near && !follow))
        }

        /// The next part is to be fetched: he scrolls up and there is not much left, so it is here
        /// before he is.
        var wantsPage: Bool {
            hasOlder && above < TranscriptWindow.page && free && (top == .short || !follow)
        }
    }

    private struct Rest: Equatable {
        let follow: Bool
        let bottom: Bool
    }

    /// How much of the chat is under what can be read. The scroll view runs under its bars: what
    /// can be read starts its top inset below its offset. (Without the inset the chat never thought
    /// it was at the bottom under a tall bar, an orchestrator's: the arrow always showed, and a
    /// message sent was not scrolled to.)
    private func below(_ geometry: ScrollGeometry) -> CGFloat {
        geometry.contentSize.height
            - (geometry.contentOffset.y + geometry.contentInsets.top + geometry.containerSize.height)
    }

    /// Open an artifact over the chat; the keyboard goes down first.
    private func openArtifact(_ ref: ArtifactRef) {
        app.dismissKeyboard()
        artifact = ref
    }
}

/// The top bar's middle: the chat's title, and who answers on which model and effort. A tap
/// opens the picker.
struct ChoiceChip: View {
    @Environment(AppModel.self) private var app
    let chat: ChatModel
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            VStack(spacing: 1) {
                Text(chat.title)
                    .font(Typeface.sans(14, .semibold, relativeTo: .subheadline))
                    .lineLimit(1)
                HStack(spacing: 5) {
                    Circle().fill(Palette.agent(chat.agent)).frame(width: 7, height: 7)
                    Text(chipText)
                        .font(Typeface.chip)
                        .foregroundStyle(Palette.muted)
                        .lineLimit(1)
                    Image(systemName: "chevron.down")
                        .font(.system(size: 9, weight: .bold))
                        .foregroundStyle(Palette.dim)
                }
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 2)
            .frame(maxWidth: 230)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        // the bar has a fixed height: the chip stops growing at the largest normal size
        .dynamicTypeSize(...DynamicTypeSize.xLarge)
        .accessibilityLabel(
            "\(chat.agent.name), \(modelLabel(who.model)), effort \(who.effort ?? "default")")
        .accessibilityHint("Change agent, model or effort")
        .accessibilityIdentifier("choice-chip")
    }

    /// Who the next words go to: in voice mode the voice model, else the chat's own.
    private var who: (model: String, effort: String?) {
        let voice = app.voice.isOpen(in: chat)
            ? voiceWho(app.voice.settings ?? app.config?.voice, api: app.health?.api, chatModel: chat.currentModel) : nil
        return chatHeader(model: chat.currentModel, effort: chat.currentEffort, voice: voice)
    }

    private var chipText: String {
        var parts = [chat.agent.name]
        let model = modelLabel(who.model)
        if !model.isEmpty { parts.append(model) }
        parts.append(who.effort ?? "default")
        return parts.joined(separator: " · ")
    }
}

/// Agent, model and effort for this chat (and compacting, once it has started). On a new chat
/// the choice is a draft the first message sends; on a started one it is set at once, and a
/// refusal is shown here instead of closing.
struct ChoiceSheet: View {
    @Bindable var chat: ChatModel
    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss
    @State private var busy: String?
    @State private var problem: String?

    var body: some View {
        NavigationStack {
            ScrollViewReader { proxy in
                List {
                    if let problem {
                        NoteRow(icon: "exclamationmark.triangle", text: problem, error: true)
                            .listRowBackground(Palette.error.opacity(0.08))
                            .accessibilityIdentifier("choice-problem")
                    }
                    // his own page is his: no other agent answers there
                    if !chat.isMain { agents }
                    models
                    efforts
                    if !chat.isNew { ContextSection(chat: chat) }
                }
                // a screenshot of the context part opens the sheet scrolled to it
                .task {
                    guard app.launch.demo?.hasPrefix("context") == true else { return }
                    try? await Task.sleep(for: .seconds(1.5))
                    proxy.scrollTo("context", anchor: .center)
                }
            }
            .listStyle(.insetGrouped)
            .garyScreen()
            .navigationTitle(chat.isNew ? "New chat" : "This chat")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") { dismiss() }
                }
            }
        }
        // asked again every time the sheet opens: the list on the daemon changes (a provider set
        // up, a model added in config.toml) while the app stays open for days
        .task { await app.loadModels(force: true) }
        // the context part sets the compaction threshold: the config's `compression` says where
        // it may go
        .task { await app.loadConfig() }
    }

    private var agents: some View {
        Section {
            ForEach(app.agents.isEmpty ? [Agent.gary] : app.agents) { agent in
                Button {
                    let started = !chat.isNew
                    chat.chooseAgent(agent.id)
                    if started { dismiss() }
                } label: {
                    HStack(spacing: 10) {
                        Circle().fill(Palette.agent(agent)).frame(width: 9, height: 9)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(agent.name).font(Typeface.callout)
                            Text(modelLabel(agent.model)).font(Typeface.chip).foregroundStyle(Palette.dim)
                        }
                        Spacer()
                        if agent.id == chat.agent.id { check }
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(agent.id == chat.agent.id ? .isSelected : [])
            }
        } header: {
            Text("Agent")
        } footer: {
            Text(chat.isNew ? "Who answers this chat." : "A chat belongs to its agent: another agent starts a new chat.")
        }
        .listRowBackground(Palette.hi.opacity(0.05))
    }

    @ViewBuilder
    private var models: some View {
        if let groups = app.models?.providers, !groups.isEmpty {
            ForEach(groups, id: \.name) { group in
                Section {
                    ForEach(group.specs, id: \.self) { spec in
                        modelRow(spec)
                    }
                } header: {
                    HStack {
                        Text("Model · \(group.name)")
                        if let access = group.access { Chip(text: access) }
                    }
                }
                .listRowBackground(Palette.hi.opacity(0.05))
            }
        } else {
            Section("Model") {
                if let failed = app.modelsProblem {
                    NoteRow(icon: "exclamationmark.triangle", text: "Could not read the models: \(failed)", error: true)
                    Button("Try again") { Task { await app.loadModels(force: true) } }
                } else if app.loadingModels || app.models == nil {
                    HStack(spacing: 8) {
                        ProgressView().tint(Palette.orange)
                        Text("Asking the providers…").font(Typeface.small).foregroundStyle(Palette.muted)
                    }
                } else {
                    Text("No provider is set up in this Gary.").font(Typeface.small).foregroundStyle(Palette.muted)
                }
            }
            .listRowBackground(Palette.hi.opacity(0.05))
        }
    }

    private func modelRow(_ spec: String) -> some View {
        let current = spec == chat.currentModel
        return Button {
            pick(spec) { await chat.setModel(spec) }
        } label: {
            HStack {
                VStack(alignment: .leading, spacing: 2) {
                    Text(modelLabel(spec)).font(Typeface.callout)
                    Text(spec).font(Typeface.chip).foregroundStyle(Palette.dim)
                }
                Spacer()
                if busy == spec {
                    ProgressView().tint(Palette.orange)
                } else if current {
                    check
                }
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(busy != nil || chat.transcript.running)
        .accessibilityAddTraits(current ? .isSelected : [])
        .accessibilityIdentifier("model-\(spec)")
    }

    private var efforts: some View {
        Section {
            effortRow(nil, label: "Default" + (chat.defaultEffort.map { " (\($0))" } ?? ""))
            ForEach(app.models?.efforts ?? [], id: \.self) { effort in
                effortRow(effort, label: effort.capitalized)
            }
        } header: {
            Text("Effort")
        } footer: {
            Text("How hard the model thinks before it answers.")
        }
        .listRowBackground(Palette.hi.opacity(0.05))
    }

    private func effortRow(_ effort: String?, label: String) -> some View {
        let key = "effort:" + (effort ?? "")
        let current = effort == chat.currentEffort
        return Button {
            pick(key) { await chat.setEffort(effort) }
        } label: {
            HStack {
                Text(label).font(Typeface.callout)
                Spacer()
                if busy == key {
                    ProgressView().tint(Palette.orange)
                } else if current {
                    check
                }
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(busy != nil || chat.transcript.running)
        .accessibilityAddTraits(current ? .isSelected : [])
        .accessibilityIdentifier("effort-\(effort ?? "default")")
    }

    private var check: some View {
        Image(systemName: "checkmark")
            .font(.system(size: 14, weight: .semibold))
            .foregroundStyle(Palette.orange)
    }

    /// Run a change. On a new chat it only changes the draft and the sheet stays open for the
    /// next pick; on a started chat it goes to Gary, closes when done, and a refusal stays here.
    private func pick(_ key: String, _ change: @escaping @MainActor () async -> Bool) {
        busy = key
        problem = nil
        Task { @MainActor in
            let ok = await change()
            busy = nil
            if !ok {
                problem = chat.problem ?? "Gary refused that."
            } else if !chat.isNew {
                dismiss()
            }
        }
    }
}

/// A new chat before its first message: a line, and a few things to ask. Quiff waits in the
/// composer (one per screen) and jumps into the chat with the first message.
struct NewChatHeader: View {
    @Bindable var chat: ChatModel

    private let suggestions = [
        "What needs my attention today?",
        "Check the server's disk space",
        "Summarise my last chat",
    ]

    var body: some View {
        let words = greeting(hour: Calendar.current.component(.hour, from: Date()))
        VStack(alignment: .leading, spacing: 16) {
            Text(words.hello)
                .font(Typeface.label)
                .foregroundStyle(Palette.muted)
            Text("\(words.first) \(Text(words.second).foregroundStyle(Palette.orangeLight))")
                .font(Typeface.sans(32, .regular, relativeTo: .largeTitle))
                .tracking(-0.8)
                .accessibilityAddTraits(.isHeader)
            Text("Type, tap the mic to dictate, or tap the wave beside it to talk with \(chat.agent.name).")
                .font(Typeface.callout)
                .foregroundStyle(Palette.muted)
            VStack(alignment: .leading, spacing: 8) {
                ForEach(suggestions, id: \.self) { suggestion in
                    Button {
                        chat.text = suggestion
                    } label: {
                        Text(suggestion)
                            .font(Typeface.callout)
                            .multilineTextAlignment(.leading)
                            .padding(.horizontal, 13)
                            .padding(.vertical, 9)
                            .garyCard(12)
                    }
                    .buttonStyle(.plain)
                }
            }
        }
        .padding(.top, 36)
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// Where a message is written: Quiff before a new chat's first message (after that it works in
/// the transcript), the connection's notes, the files, then attach, the text (up to six lines),
/// voice and Send (white) or Stop in one row.
struct Composer: View {
    @Bindable var chat: ChatModel
    @Environment(AppModel.self) private var app
    @Environment(\.garyBigMotion) private var big
    @State private var focused = false

    /// Something to say about the connection.
    private var linkNote: Bool { chat.link != .ok || !app.online }
    /// Where Talk with Gary stands. The composer's own state (a draft, files, a dictation) is not
    /// asked: the button is drawn whatever they hold.
    private var talkNow: TalkState { app.talk(busy: chat.transcript.running) }
    /// Quiff jumped out of here and is still in the air: keep its place so nothing moves under
    /// the jump.
    private var leaving: Bool { chat.flight?.fromComposer == true }

    /// A tap on Talk with Gary: ask Gary again for what may have changed, then open voice mode, or
    /// say in one line why it cannot open. A draft, files and a dictation stay as they are.
    private func talk() async {
        let state = await app.talkAfterAsking(busy: chat.transcript.running)
        if let why = talkWhy(state) {
            chat.voiceBlocked = why
            return
        }
        chat.voiceBlocked = nil
        chat.listening = false
        app.voice.open(in: chat, app: app)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if chat.quiffInComposer || leaving || linkNote {
                HStack(spacing: 8) {
                    // while the jump out of the composer flies, the flight is the only Quiff:
                    // the dock leaves its place empty even before the message shows up
                    if chat.quiffInComposer && !leaving {
                        QuiffDock(chat: chat)
                    } else if leaving {
                        Color.clear
                            .frame(width: chat.flight?.from.width ?? 62, height: chat.flight?.from.height ?? 38)
                            .accessibilityHidden(true)
                    }
                    Spacer(minLength: 4)
                    switch chat.link {
                    case .reconnecting:
                        Chip(text: "reconnecting", tone: .running)
                    case .lost:
                        Button("Reload") { Task { await chat.open() } }
                            .font(Typeface.chip)
                            .foregroundStyle(Palette.error)
                    case .ok:
                        if !app.online { Chip(text: "Gary does not answer", tone: .error) }
                    }
                }
            }
            ProcessStrip(chat: chat)
            if chat.isMain, let id = chat.id { CrewStrip(id: id, name: chat.mainName) }
            if chat.compacting {
                HStack(spacing: 8) {
                    ProgressView().controlSize(.small).tint(Palette.orange)
                    Text("Compacting this chat…").font(Typeface.small).foregroundStyle(Palette.muted)
                    Spacer(minLength: 0)
                }
                .accessibilityElement(children: .combine)
                .accessibilityIdentifier("chat-compacting")
            }
            if chat.waits {
                Text("Sends when this turn ends.")
                    .font(Typeface.small)
                    .foregroundStyle(Palette.muted)
                    .accessibilityIdentifier("message-waits")
            }
            if !chat.files.isEmpty {
                PendingFilesRow(tray: chat)
            }
            if let problem = chat.problem {
                HStack(alignment: .top, spacing: 6) {
                    Image(systemName: "exclamationmark.triangle").font(.system(size: 12))
                    Text(problem)
                        .font(Typeface.small)
                        .fixedSize(horizontal: false, vertical: true)
                    Spacer(minLength: 0)
                    Image(systemName: "xmark").font(.system(size: 10, weight: .bold))
                }
                .foregroundStyle(Palette.error)
                .padding(8)
                .background(RoundedRectangle(cornerRadius: Corners.of(9)).fill(Palette.error.opacity(0.1)))
                .contentShape(Rectangle())
                .onTapGesture { chat.problem = nil }
                .accessibilityIdentifier("chat-problem")
            }
            if let why = chat.voiceBlocked {
                VoiceBlockedNote(
                    text: why,
                    showsSettings: voiceLineLeadsToSettings(why),
                    settings: {
                        chat.voiceBlocked = nil
                        app.show(.setting(.voice))
                    },
                    dismiss: { chat.voiceBlocked = nil })
            }
            if chat.listening {
                // the mic is on: a wave of pixels that rises with the voice
                Group {
                    if let note = chat.voiceNote {
                        Text(note)
                            .font(Typeface.small)
                            .foregroundStyle(Palette.muted)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    } else {
                        VoiceWave(meter: chat.meter)
                    }
                }
                .transition(.opacity)
            }
            // "/" lists what the chat can do itself and the skills; a tap fills the name in
            SlashMenu(
                text: $chat.text,
                commands: chat.id == nil ? [] : ChatModel.commands)
            HStack(alignment: .bottom, spacing: 8) {
                AttachButton(tray: chat)
                ComposerField(
                    placeholder: "Message \(chat.agent.name)", text: $chat.text, focused: $focused,
                    identifier: "composer"
                ) { images in
                    chat.addPasted(images)
                }
                // where the typed text stands, for its flight to the new message
                .onGeometryChange(for: CGRect.self) { $0.frame(in: .global) } action: { rect in
                    chat.fieldRect = rect
                }
                .padding(.vertical, 8)
                VoiceButton(chat: chat)
                // the way into voice mode: always here, a draft or a dictation does not hide it
                TalkButton(state: talkNow) {
                    Task { await talk() }
                }
                if chat.transcript.running {
                    Button {
                        Task { await chat.interrupt() }
                    } label: {
                        Image(systemName: "stop.fill")
                            .font(.system(size: 15, weight: .bold))
                            .frame(width: 38, height: 38)
                            .background(Circle().fill(Palette.hi.opacity(0.1)))
                            .overlay(Circle().strokeBorder(Palette.line2, lineWidth: 1))
                    }
                    .accessibilityLabel("Stop")
                    .accessibilityIdentifier("stop")
                } else {
                    Button {
                        let fly = big
                        Task { await chat.send(fly: fly) }
                    } label: {
                        Image(systemName: "arrow.up")
                            .font(.system(size: 16, weight: .bold))
                            .foregroundStyle(Palette.onWhite)
                            .frame(width: 38, height: 38)
                            .background(Circle().fill(Palette.whiteButton))
                            .opacity(chat.canSend ? 1 : 0.4)
                    }
                    .disabled(!chat.canSend)
                    .accessibilityLabel("Send")
                    .accessibilityIdentifier("send")
                }
            }
        }
        .padding(CGFloat(spaced(12, .composer, Look.shared.paint.theme)))
        .garyGlass(20)
        .padding(.horizontal, 10)
        .padding(.bottom, 6)
        // what is typed stays when the chat is left (or the app is closed) and opened again
        .onChange(of: chat.text) { _, _ in chat.keepDraft() }
        // the side bar, a sheet or a pushed page asked for the keyboard to go down
        .onChange(of: app.keyboardDismissals) { _, _ in focused = false }
        // never keep focus while the chat is off screen: SwiftUI would bring the keyboard back
        // over a chat that no longer makes room for it
        .onDisappear { focused = false }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("composer-box")
    }
}

/// Where a card in the transcript can be read: the scroll view less its bars, the composer and
/// the keyboard (they are its safe area), in the screen's coordinates.
private func readableArea(_ proxy: GeometryProxy) -> CGRect {
    let frame = proxy.frame(in: .global)
    let inset = proxy.safeAreaInsets
    return CGRect(
        x: frame.minX + inset.leading, y: frame.minY + inset.top,
        width: max(0, frame.width - inset.leading - inset.trailing),
        height: max(0, frame.height - inset.top - inset.bottom))
}
