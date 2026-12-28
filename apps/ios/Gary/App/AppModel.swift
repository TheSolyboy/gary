import GaryKit
import Observation
import SwiftUI
import UIKit

/// The chat on screen: a session, or a new chat with an agent picked.
enum ChatRoute: Hashable {
    case session(String)
    case new(agent: String?)
}

/// What is pushed over the chat: Memory (the top-right button), and the side bar's pages (the
/// same set as the desktop's icon rail: Home, Orchestrators, Jobs, Skills, Learning, Memory,
/// Artifacts, Themes, Settings).
enum AppPage: Hashable {
    case home, orchestrators, jobs, skills, learning, memory, artifacts, themes, settings
    /// One Settings page (Settings > Features links straight to Memory, Learning, Channels).
    case setting(SettingsPage)
}

/// The app's state that every screen shares: the connection, the agents, which chat is open and
/// what is pushed over it, the side bar, and the Motion setting.
@MainActor
@Observable
final class AppModel {
    enum Phase: Equatable {
        case starting
        case connect
        case ready
    }

    var phase: Phase = .starting
    private(set) var client: GaryClient? = nil
    /// The same Gary, answered only from what this phone kept (AnswerCache): screens read it
    /// first to show the last data at once, then ask `client` for fresh data.
    private(set) var kept: GaryClient? = nil
    @ObservationIgnored private var answers: AnswerCache? = nil
    /// The whole bank's memory graph per bank, kept in Caches/ (too big for `answers`).
    @ObservationIgnored private(set) var graphs: GraphStore? = nil
    private(set) var health: Health? = nil
    var status: Status? = nil
    var agents: [Agent] = []
    var models: Models? = nil
    /// Why the model list could not be read (shown in the picker, with Retry).
    var modelsProblem: String? = nil
    var loadingModels = false
    /// The Claude plan's windows (5 hours, week), for the side bar and Settings.
    var plan: [PlanWindow] = []
    /// The Grok plan's week, or month (API 43).
    var grokPlan: [PlanWindow] = []

    func takePlans(_ usage: Usage) {
        plan = usage.plan?.windows ?? []
        grokPlan = usage.grokPlan?.windows ?? []
    }
    /// The last call to Gary failed with "down".
    var online = true
    /// The chat on screen. The app opens on a new one; a cold launch always does.
    var route: ChatRoute = .new(agent: nil)
    /// Changes with every chat opened, so the chat screen starts fresh.
    var chatKey = UUID()
    /// Goes up when a session is renamed in the side bar: the open chat reads its title again.
    var sessionRenames = 0
    /// Pages pushed over the chat (AppPage values, and a job's id inside Jobs).
    var path = NavigationPath()
    var sidebarOpen = false
    /// Goes up each time the keyboard must go down (the side bar, a sheet, a pushed page, the
    /// app going to the background); the composer clears its focus when it changes.
    private(set) var keyboardDismissals = 0
    /// The speech language for voice input: a BCP-47 identifier, or "" for the phone's own.
    private(set) var speechLanguage: String
    private(set) var motion: MotionSetting
    /// Settings > Appearance > Big animations: Quiff's jump and the text flight. Off, they are
    /// left out and everything small still moves.
    private(set) var bigMotion: Bool
    /// The connection error to show on the Connect screen when the saved one stopped working.
    var connectProblem: String? = nil
    /// Pictures of files sent from this phone, so a sent message shows them without a download.
    let thumbnails = ThumbnailCache()
    /// Files of chats (pictures, videos, anything sent) downloaded once, for previews, Save and Share.
    let chatFiles = ChatFiles()
    /// Home's composer: its text and files stay while other pages are open.
    let homeComposer = HomeComposer()
    /// Voice mode (API 25): talking with Gary hands free in the chat on screen.
    let voice: VoiceModeModel
    /// Home's talk button opened a new chat: it opens voice mode when it appears. Taken once.
    @ObservationIgnored private var voiceAsked = false
    /// Goes up when a picture in a chat has loaded (and grown): the chat keeps the newest in view.
    private(set) var picturesLoaded = 0

    func pictureLoaded() {
        picturesLoaded += 1
    }

    let launch = LaunchOptions()
    /// The keyboard's own clock, for KeyboardTests (`-garyDemo keyboard-probe`, a debug build only).
    @ObservationIgnored private(set) var keyboardProbe: KeyboardProbe? = nil
    /// How much of the transcript shows, for ScrollTests (`-garyDemo scroll-probe`, a debug build only).
    @ObservationIgnored private(set) var scrollProbe: ScrollProbe? = nil
    let store: ConnectionStore
    /// Push for this phone; set by the app delegate.
    @ObservationIgnored var push: PushCenter? = nil

    /// The app's one model. The car can start the app with no window on the phone, so it is not made
    /// by the window (CarPlay, Car/CarScene.swift).
    static let shared = AppModel()

    init(voice: VoiceModeModel? = nil) {
        #if DEBUG
        // the car's screen in CI, on a Mac without a microphone: one that hears nothing
        if launch.demo == "car-silent" {
            self.voice = voice ?? VoiceModeModel(mic: { SilentMic() })
        } else {
            self.voice = voice ?? VoiceModeModel()
        }
        #else
        self.voice = voice ?? VoiceModeModel()
        #endif
        store = ConnectionStore(accessGroup: Bundle.main.object(forInfoDictionaryKey: "GaryKeychainGroup") as? String)
        motion = MotionSetting(rawValue: UserDefaults.standard.string(forKey: "gary.motion") ?? "") ?? .full
        bigMotion = UserDefaults.standard.string(forKey: AppModel.bigMotionKey) != "off"
        speechLanguage = UserDefaults.standard.string(forKey: AppModel.speechKey) ?? ""
        if let forced = launch.speech { speechLanguage = forced }
        if let forced = launch.motion { motion = forced }
        homeComposer.app = self
        if launch.demo == "scroll-probe" {
            scrollProbe = ScrollProbe()
            scrollProbe?.watch()
        }
        if launch.demo == "keyboard-probe" {
            keyboardProbe = KeyboardProbe()
            keyboardProbe?.watch()
        }
    }

    var connection: Connection? { client?.connection }

    // --- connecting --------------------------------------------------------------------------

    /// At launch: the connection from the launch arguments (CI) or the Keychain, checked once.
    func start() async {
        // the phone's window and the car both ask; whoever comes second waits for the first
        if let starting { return await starting.value }
        let first = Task { await begin() }
        starting = first
        await first.value
    }

    @ObservationIgnored private var starting: Task<Void, Never>? = nil

    /// Whether Gary answers now, after asking (and connecting, when the app started without him).
    func reach() async -> Bool {
        await start()
        guard let client else { return false }
        if health == nil {
            do {
                try await connect(client.connection, save: false)
                return true
            } catch {
                noteFailure(error)
                return false
            }
        }
        do {
            health = try await client.health()
            online = true
            return true
        } catch {
            noteFailure(error)
            return false
        }
    }

    private func begin() async {
        await connectSaved()
        // CI hands the app a link as if the system had opened it (-garyOpen): the same way in
        if let link = launch.link { handle(url: link) }
    }

    private func connectSaved() async {
        guard let saved = launch.connection ?? store.load() else {
            phase = .connect
            return
        }
        // what this phone kept of this Gary: the side bar, Settings and Memory show it at once
        use(saved)
        if let kept {
            if let list = try? await kept.agents() { agents = list }
            if let usage = try? await kept.usage(days: 1) { takePlans(usage) }
        }
        do {
            try await connect(saved, save: false)
            if let session = launch.session ?? Router.takePending() { open(session: session) }
            switch launch.page {
            case "sidebar"?: sidebarOpen = true
            case "memory"?, "memory-list"?: show(.memory)
            case "jobs"?: show(.jobs)
            case "settings"?: show(.settings)
            case "home"?: show(.home)
            case "gary"?: await openGary()
            case "orchestrators"?: show(.orchestrators)
            case "skills"?: show(.skills)
            case "learning"?: show(.learning)
            case "artifacts"?: show(.artifacts)
            case "themes"?: show(.themes)
            case let page? where page.hasPrefix("artifact-"):
                show(.artifacts)
                path.append(ArtifactPageRoute(id: String(page.dropFirst("artifact-".count))))
            case let page? where page.hasPrefix("settings-"):
                if let setting = SettingsPage(rawValue: String(page.dropFirst("settings-".count))) {
                    show(.settings)
                    path.append(AppPage.setting(setting))
                }
            default: break
            }
        } catch {
            // Keep the saved connection: Gary may only be down for now.
            connectProblem = (error as? ApiError)?.message ?? error.localizedDescription
            if (error as? ApiError)?.kind == .down, client != nil {
                online = false
                phase = .ready
            } else {
                client = nil
                kept = nil
                phase = .connect
            }
        }
    }

    /// Check a connection (health, then the token) and, when it works, keep it.
    func connect(_ connection: Connection, save: Bool = true) async throws {
        let client = try GaryClient(connection: connection)
        let (health, status) = try await client.check()
        if save, launch.connection == nil { try store.save(client.connection) }
        // another Gary than the one kept: nothing of the last one may show, its theme neither
        if let current = self.client?.connection, current != client.connection {
            // another Gary than the one kept: nothing of the last one may show, its chats neither
            forgetKept()
            themeList = nil
            Look.shared.reset()
            voice.close()
            voice.settings = nil
            models = nil
            config = nil
            compactions = CompactionBoard()
            forgetOrchestrators()
            plan = []
            grokPlan = []
            previewSha = nil
            previewTried = nil
            path = NavigationPath()
            sidebarOpen = false
            route = .new(agent: nil)
            chatKey = UUID()
        }
        use(client.connection)
        self.health = health
        self.status = status
        // a theme's background picture comes from this Gary (API 27), through a client that does
        // not keep its answers in memory the way `client` does
        let pictures = hasThemeFiles(health.api) ? (try? GaryClient(connection: client.connection)) : nil
        Look.shared.pictures(from: pictures)
        online = true
        connectProblem = nil
        phase = .ready
        await refreshAgents()
        Task { await self.loadModels(force: true) }  // a reconnect may be to a restarted daemon
        Task { await self.refreshPlan() }
        Task { await self.push?.sync() }
        Task { await self.refreshThemes() }
        Task { await self.voice.refresh(self.client, api: health.api) }
    }

    /// Talk to `connection` through a client that keeps its answers (AnswerCache), with a second
    /// client that only reads what was kept.
    private func use(_ connection: Connection) {
        // the address as the client writes it, so the folder is the same at every launch
        guard let plain = try? GaryClient(connection: connection) else {
            client = nil
            kept = nil
            return
        }
        let cache = AnswerCache(folder: AnswerCache.folder(for: plain.connection))
        answers = cache
        graphs = GraphStore(folder: GraphStore.folder(for: plain.connection))
        client = try? GaryClient(
            connection: plain.connection,
            transport: RecordingTransport(inner: URLSessionTransport.standard(), cache: cache))
        kept = try? GaryClient(connection: plain.connection, transport: ReplayTransport(cache: cache))
    }

    /// Forget every answer kept, in memory and in Caches/ (disconnect, another Gary).
    private func forgetKept() {
        answers?.clear()
        AnswerCache.removeAll()
        answers = nil
        kept = nil
        graphs?.clear()
        GraphStore.removeAll()
        graphs = nil
    }

    /// A change made from this phone (a pin, a delete, a setting): the kept answers under
    /// `path` are old now.
    func forget(_ path: String) {
        answers?.forget(path)
    }

    func disconnect() {
        voice.close()
        voice.settings = nil
        try? store.clear()
        forgetKept()
        client = nil
        health = nil
        status = nil
        agents = []
        models = nil
        config = nil
        compactions = CompactionBoard()
        forgetOrchestrators()
        plan = []
        grokPlan = []
        // signed out: back to Gary's own look, and nothing of this Gary's theme is kept
        themeList = nil
        previewSha = nil
        previewTried = nil
        Look.shared.pictures(from: nil)
        Look.shared.reset()
        path = NavigationPath()
        sidebarOpen = false
        route = .new(agent: nil)
        chatKey = UUID()
        phase = .connect
    }

    // --- shared data ---------------------------------------------------------------------------

    func refreshAgents() async {
        guard let client else { return }
        do {
            agents = try await client.agents()
            online = true
        } catch {
            noteFailure(error)
        }
    }

    func refreshStatus() async {
        guard let client else { return }
        do {
            status = try await client.status()
            online = true
        } catch {
            noteFailure(error)
        }
    }

    /// The providers' models and the efforts, for the picker. A failure is kept in
    /// `modelsProblem` so the picker can say so and try again; it is never swallowed.
    func loadModels(force: Bool = false) async {
        guard let client, !loadingModels, force || models == nil else { return }
        loadingModels = true
        defer { loadingModels = false }
        do {
            models = try await client.models()
            modelsProblem = nil
            online = true
        } catch {
            modelsProblem = (error as? ApiError)?.message ?? error.localizedDescription
            noteFailure(error)
        }
    }

    /// When the plan was last asked for: the side bar and every finished turn ask, at most once
    /// a minute.
    @ObservationIgnored private var planAskedAt: Date?

    func refreshPlan() async {
        guard let client else { return }
        if let asked = planAskedAt, Date().timeIntervalSince(asked) < 60 { return }
        planAskedAt = Date()
        if let usage = try? await client.usage(days: 1) { takePlans(usage) }
    }

    // --- themes (API 24, docs/themes.md) ---------------------------------------------------------

    /// GET /v1/themes as last read (a kept copy first), for the Themes page and Settings >
    /// Appearance. Nil below API 24.
    var themeList: ThemeList? = nil
    /// Why the themes could not be read, when there is no list to show.
    var themesProblem: String? = nil
    /// The commit of the marketplace theme being previewed, so Keep installs what was seen.
    var previewSha: String? = nil
    /// A marketplace theme installed only so it could be previewed (its picture comes from
    /// Gary): Back removes it again, Keep keeps it.
    var previewTried: String? = nil

    /// Whether this Gary has themes (API 24). Below that the app wears Gary's own look (or the
    /// one it kept) and the Themes page is not offered.
    var canTheme: Bool { hasThemes(health?.api) }

    /// Read the themes and wear the active one: at connect, when the app comes to the front
    /// (another device may have chosen another theme), and when the Themes page opens. A
    /// preview in progress is left alone.
    func refreshThemes() async {
        guard canTheme else { return }
        if themeList == nil, let kept = try? await kept?.themes() {
            themeList = kept
            Look.shared.follow(kept)
        }
        guard let client else { return }
        do {
            let list = try await client.themes()
            themeList = list
            themesProblem = nil
            Look.shared.follow(list)
            Look.shared.retryPicture()
        } catch {
            if themeList == nil { themesProblem = ThemeProblem.of(error).message }
            noteFailure(error)
        }
    }

    /// Remove the theme installed only to be previewed (Back, or another preview or theme chosen
    /// instead), unless it is `keeping`. Done before the next preview starts, since the list Gary
    /// answers with ends any preview.
    func dropTried(except keeping: String? = nil) async {
        guard let tried = previewTried, tried != keeping else { return }
        previewTried = nil
        guard let client else { return }
        do {
            tookThemes(try await client.removeTheme(tried))
        } catch {
            noteFailure(error)
        }
    }

    /// A list Gary answered with after a change made here (Use, Keep, Remove): wear it (a
    /// preview ends) and keep it.
    func tookThemes(_ list: ThemeList) {
        themeList = list
        themesProblem = nil
        forget("/v1/themes")
        Look.shared.follow(list, ending: true)
    }

    // --- settings (gary serve's config.toml, shared by every Settings page) -------------------

    /// GET /v1/config as last read or changed; nil until the first answer (or a kept one).
    var config: ConfigState? = nil
    /// Which chats are being compacted: kept here, not per chat screen, so a chat opened again
    /// (or another one) shows what is true for that chat.
    var compactions = CompactionBoard()
    /// Why the settings could not be read or a change was refused, for the page on screen.
    var configProblem: String? = nil
    var savingConfig = false

    /// The kept settings at once, then fresh ones.
    func loadConfig() async {
        if config == nil, let kept = try? await kept?.config() { config = kept }
        guard let client else { return }
        do {
            config = try await client.config()
            configProblem = nil
            online = true
        } catch {
            // a kept copy stays on screen when the refresh fails
            if config == nil {
                configProblem = "Could not read gary serve's settings: " + ((error as? ApiError)?.message ?? error.localizedDescription)
            }
            noteFailure(error)
        }
    }

    /// Send one change (PATCH /v1/config); the pages show what Gary then holds. Answers whether
    /// Gary took it.
    @discardableResult
    func changeConfig(_ changes: [String: JSONValue]) async -> Bool {
        guard let client else { return false }
        savingConfig = true
        defer { savingConfig = false }
        do {
            config = try await client.changeConfig(changes)
            configProblem = nil
            // agents, banks, models and the kept settings may have changed with it
            forget("/v1/config")
            forget("/v1/agents")
            forget("/v1/memory/banks")
            await refreshAgents()
            return true
        } catch {
            configProblem = (error as? ApiError)?.message ?? error.localizedDescription
            return false
        }
    }

    /// Set (a value) or remove (nil) a secret in gary serve's .env. Gary never sends one back.
    @discardableResult
    func setSecret(_ name: String, value: String?) async -> Bool {
        guard let client else { return false }
        do {
            config = try await client.setSecret(name, value: value)
            configProblem = nil
            forget("/v1/config")
            return true
        } catch {
            configProblem = (error as? ApiError)?.message ?? error.localizedDescription
            return false
        }
    }

    // --- a message to start with ---------------------------------------------------------------

    /// Text a new chat opens with in its composer (Home's quick actions); taken once.
    private var draft: String? = nil

    func newChat(agent: String? = nil, draft text: String) {
        newChat(agent: agent)
        draft = text
    }

    func takeDraft() -> String? {
        defer { draft = nil }
        return draft
    }

    /// The session Home writes in (docs/design/orchestrator.md): from API 40 the orchestrator
    /// chosen there, before that the only one. Nil is a new chat: that is what was chosen, or
    /// they are hidden, or this Gary has none. Throws when Gary does not answer, or when the
    /// chosen one is gone, so the message stays where it was written.
    func mainThread() async throws -> String? {
        guard let client, hasOrchestrator(health?.api) else { return nil }
        if hasOrchestrators(health?.api) {
            // a message sent before the list was read: ask first, so it goes where it was chosen to
            if homeID != nil, orchestrators == nil, let why = await refreshOrchestrators() { throw ApiError(.down, why) }
            guard let chosen = homeChoice else { return nil }
            do {
                let found = try await client.orchestrator(chosen.id)
                if !found.archived { return found.id }
            } catch let error as ApiError where error.status == 409 || error.status == 404 {
                // said below
            }
            await refreshOrchestrators()
            chooseHome(nil)
            throw ApiError(.http, "\(chosen.name) is not there any more. Send again for a new chat, or choose another.")
        }
        do {
            let id = try await client.orchestrator().id
            mainID = id
            return id
        } catch let error as ApiError where error.status == 409 || error.status == 404 {
            return nil
        }
    }

    private func openMain() async throws {
        if let main = try await mainThread() {
            open(session: main)
        } else {
            newChat()
        }
    }

    /// `-garyPage gary`: the page of the first orchestrator.
    private func openGary() async {
        guard canOrchestrate else {
            try? await openMain()
            return
        }
        await refreshOrchestrators()
        if let first = openOrchestrators.first(where: { $0.name == "Gary" }) ?? openOrchestrators.first {
            open(session: first.id)
        }
    }

    /// Home's quick start: `text` in the orchestrator's composer (a new chat's without one).
    func startMain(draft text: String) async throws {
        try await openMain()
        draft = text
    }

    /// A message from Home's composer for the chat it opens, sent at once; taken once.
    struct ChatStart {
        var text: String
        var files: [PendingFile]
    }

    @ObservationIgnored private var start: ChatStart? = nil

    /// Open the orchestrator (or a new chat) and send `text` and the (uploaded) `files` there.
    func startChat(text: String, files: [PendingFile]) async throws {
        try await openMain()
        start = ChatStart(text: text, files: files)
    }

    func takeStart() -> ChatStart? {
        defer { start = nil }
        return start
    }

    /// Home's talk button: the orchestrator (or a new chat) opens in voice mode, or says why it
    /// cannot.
    func startVoiceChat() async throws {
        try await openMain()
        voiceAsked = true
    }

    func takeVoiceRequest() -> Bool {
        defer { voiceAsked = false }
        return voiceAsked
    }

    /// Whether this Gary has voice mode (API 25).
    var canVoice: Bool { hasVoiceMode(health?.api) }

    /// Where the Talk with Gary button stands. The composer's own state (a draft, files, a
    /// dictation) is not asked: the button is drawn in every chat and on Home whatever they hold.
    func talk(busy: Bool) -> TalkState {
        talkState(health: health, settings: voice.settings ?? config?.voice, busy: busy)
    }

    /// Read Gary's health again (it needs no token): Gary may have been down when the app
    /// started, or been updated since.
    func refreshHealth() async {
        guard let client else { return }
        if let fresh = try? await client.health() {
            health = fresh
            online = true
            if hasVoiceMode(fresh.api), voice.settings == nil { await voice.refresh(client, api: fresh.api) }
        }
    }

    /// The state of Talk at the moment of a tap, after asking Gary again for what may have
    /// changed since the app last asked (an update, voice switched on from another device).
    func talkAfterAsking(busy: Bool) async -> TalkState {
        if health == nil || !canVoice { await refreshHealth() }
        if canVoice { await voice.refresh(client, api: health?.api) }
        return talk(busy: busy)
    }

    func agent(_ id: String?) -> Agent {
        Agent.of(agents, id: id)
    }

    /// Goes up when an artifact was made, changed, renamed, pinned or deleted: the Artifacts
    /// page reloads, and the side bar's count with it.
    private(set) var artifactsVersion = 0
    /// The artifact a chat made or changed last, and a count that goes up with each: a viewer
    /// showing that artifact moves to its newest version.
    private(set) var madeArtifact: ArtifactRef? = nil
    private(set) var artifactsMade = 0

    func artifactsChanged(made: ArtifactRef? = nil) {
        forget("/v1/artifacts")
        artifactsVersion += 1
        if let made {
            madeArtifact = made
            artifactsMade += 1
        }
        Task { await refreshStatus() }
    }

    /// Remember that Gary did not answer, so screens can say so.
    func noteFailure(_ error: any Error) {
        if let error = error as? ApiError, error.kind == .down { online = false }
    }

    // --- the keyboard ---------------------------------------------------------------------------

    /// Put the keyboard away before anything covers the chat. A keyboard left up while the chat
    /// is pushed off screen came back over a chat that no longer made room for it: the composer
    /// sat under the keyboard (round 3). So focus never outlives the chat being on screen.
    func dismissKeyboard() {
        keyboardDismissals += 1
        keyboardProbe?.note("dismiss")
        if #unavailable(iOS 26) {
            // on iOS 18 the first responder is not always in the chain an action without a target
            // walks, so the window is asked first
            let window = UIApplication.shared.connectedScenes
                .compactMap { $0 as? UIWindowScene }
                .first { $0.activationState == .foregroundActive }?.keyWindow
            if window?.endEditing(true) == true { return }
        }
        UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil)
    }

    /// Open or close the side bar; opening it puts the keyboard away first.
    func setSidebar(_ open: Bool) {
        if open { keyboardProbe?.note("sidebar") }
        if open { dismissKeyboard() }
        sidebarOpen = open
    }

    // --- Gary's own page (docs/design/orchestrator.md) ---------------------------------------------

    /// Each orchestrator's sessions, by state, under its id: its page's stream keeps them fresh.
    var crews: [String: CrewPanel] = [:]
    /// The one orchestrator of a Gary below API 40, once a list or its page named it.
    var mainID: String? = nil
    /// The orchestrator's page, when the open session was opened from it: the way back.
    private(set) var cameFrom: String? = nil
    /// The orchestrator's page was opened from the list of them: the way back is the list.
    private(set) var fromList = false
    /// The chat that was on screen before he went in among the orchestrators from their list: the
    /// list stands over it, so back from the list leads out and not into the one he came from.
    private var outside: (route: ChatRoute, cameFrom: String?)? = nil

    /// The orchestrators as Gary last sent them, the archived too; nil until the first answer.
    private(set) var orchestrators: [Orchestrator]? = nil
    /// Home's choice of where a message goes, kept on this phone (nil is a new chat).
    private(set) var homeID: String? = HomeTarget().id

    /// This Gary has them (API 40) and they are not switched off in Settings.
    var canOrchestrate: Bool {
        hasOrchestrators(health?.api) && config?.orchestrator?.enabled != false
    }

    var openOrchestrators: [Orchestrator] { canOrchestrate ? splitArchived(orchestrators ?? []).open : [] }

    /// How many of their sessions wait on the owner, for the side bar.
    var orchestratorsWaiting: Int {
        guard canOrchestrate else { return 0 }
        guard orchestrators != nil else { return status?.orchestratorsWaiting ?? 0 }
        return openOrchestrators.reduce(0) { $0 + $1.counts.waiting }
    }

    /// Where Home's message goes: an orchestrator, or nil for a new chat.
    var homeChoice: Orchestrator? { homeTarget(homeID, among: openOrchestrators) }

    func chooseHome(_ id: String?) {
        homeID = id
        HomeTarget().save(id)
    }

    func orchestrator(_ id: String?) -> Orchestrator? {
        orchestrators?.first { $0.id == id }
    }

    /// Read them again: what this phone kept first, so the list and Home's choice are there at
    /// once. Says what went wrong, or nil.
    @discardableResult
    func refreshOrchestrators() async -> String? {
        guard hasOrchestrators(health?.api) else { return nil }
        if orchestrators == nil, let old = try? await kept?.orchestrators(archived: true) { orchestrators = old }
        guard let client else { return nil }
        do {
            let list = try await client.orchestrators(archived: true)
            if list != orchestrators { orchestrators = list }
            online = true
            return nil
        } catch {
            noteFailure(error)
            return (error as? ApiError)?.message ?? error.localizedDescription
        }
    }

    /// One Gary answered with (made or changed here): it takes its place in the list.
    func tookOrchestrator(_ made: Orchestrator) {
        var list = orchestrators ?? []
        if let at = list.firstIndex(where: { $0.id == made.id }) {
            list[at] = made
        } else {
            list.insert(made, at: 0)
        }
        orchestrators = list
        forget("/v1/orchestrators")
        forget("/v1/sessions/\(made.id)")
        sessionRenames += 1  // its open page reads the name and the model again
    }

    /// Archive or bring back. Says what went wrong, or nil.
    func archive(_ one: Orchestrator, _ archived: Bool) async -> String? {
        guard let client else { return nil }
        do {
            tookOrchestrator(try await client.changeOrchestrator(one.id, ["archived": .bool(archived)]))
            if archived { leaveOrchestrator(one.id) }
            await refreshStatus()
            return nil
        } catch {
            return (error as? ApiError)?.message ?? error.localizedDescription
        }
    }

    /// Delete it and its sessions. Says what went wrong, or nil.
    func delete(_ one: Orchestrator) async -> String? {
        guard let client else { return nil }
        do {
            try await client.deleteOrchestrator(one.id)
            orchestrators?.removeAll { $0.id == one.id }
            crews[one.id] = nil
            forget("/v1/orchestrators")
            forget("/v1/sessions")
            leaveOrchestrator(one.id)
            await refreshStatus()
            return nil
        } catch {
            return (error as? ApiError)?.message ?? error.localizedDescription
        }
    }

    /// Its page, or a session opened from it, is not left on screen when it is put away.
    private func leaveOrchestrator(_ id: String) {
        if homeID == id { chooseHome(nil) }
        guard route == .session(id) || cameFrom == id else { return }
        let onPage = path.isEmpty
        route = .new(agent: nil)
        chatKey = UUID()
        cameFrom = nil
        fromList = false
        outside = nil
        if onPage { show(.orchestrators) }
    }

    private func forgetOrchestrators() {
        crews = [:]
        mainID = nil
        orchestrators = nil
        cameFrom = nil
        fromList = false
        outside = nil
    }

    /// Whose session it is, by name: the orchestrator that made it, before API 40 Gary himself.
    func makerName(_ session: SessionSummary?) -> String {
        guard let ref = session?.orchestratorRef else { return mainAgent.name }
        return orchestrator(ref.id)?.name ?? ref.name
    }

    /// The agent whose page it is.
    var mainAgent: Agent { agent("gary") }

    /// The chat shows: no page is pushed over it and the side bar is closed. With the app in
    /// front as well, what ends there is seen.
    var chatOnScreen: Bool { path.isEmpty && !sidebarOpen }

    /// Read an orchestrator's sessions again (`nil`: the only one of a Gary below API 40).
    func refreshCrew(_ id: String? = nil) async {
        guard let client, hasCrew(health?.api), let id = id ?? mainID else { return }
        let panel: CrewPanel
        do {
            if hasOrchestrators(health?.api) {
                panel = try await client.orchestratorSessions(id)
            } else {
                panel = try await client.madeSessions()
            }
        } catch {
            return  // what is on screen stays
        }
        if crews[id] != panel { crews[id] = panel }
    }

    /// Resolve or reopen a session in an orchestrator's sheet. Says what went wrong, or nil.
    func resolve(_ session: String, _ resolved: Bool, of id: String) async -> String? {
        guard let client else { return nil }
        do {
            try await client.resolve(session, resolved)
            await refreshCrew(id)
            await refreshStatus()
            return nil
        } catch {
            return (error as? ApiError)?.message ?? error.localizedDescription
        }
    }

    // --- navigation ----------------------------------------------------------------------------

    /// Open a session (from the side bar, a notification, a job run or a deep link; `from`: from
    /// an orchestrator's page, which it then leads back to; `list`: an orchestrator from the list
    /// of them).
    func open(session: String, from page: String? = nil, list: Bool = false) {
        dismissKeyboard()
        // a session opened from a page that came from the list, and the way back to that page
        let within = page != nil || (cameFrom != nil && cameFrom == session)
        if list, !fromList { outside = amongOrchestrators ? (.new(agent: nil), nil) : (route, cameFrom) }
        fromList = list || (within && fromList)
        if !fromList { outside = nil }
        cameFrom = page
        route = .session(session)
        chatKey = UUID()
        path = NavigationPath()
        sidebarOpen = false
    }

    /// Fork a chat from its menu in the side bar (docs/design/fork.md): the whole chat, from its
    /// last answer; the new chat opens, at the top of the list. Says what went wrong, or nil.
    func fork(session id: String) async -> String? {
        guard let client else { return nil }
        do {
            let made = try await client.forkSession(id)
            forget("/v1/sessions")
            open(session: made.id)
            return nil
        } catch {
            let failure = error as? ApiError
            return failure?.status == 409 ? forkRunning : (failure?.message ?? error.localizedDescription)
        }
    }

    /// A fresh new chat; nothing is stored until its first message.
    func newChat(agent: String? = nil) {
        dismissKeyboard()
        cameFrom = nil
        fromList = false
        outside = nil
        route = .new(agent: agent)
        chatKey = UUID()
        path = NavigationPath()
        sidebarOpen = false
    }

    /// An orchestrator's page is on screen, or a session that was opened from one.
    private var amongOrchestrators: Bool {
        guard case .session(let id) = route else { return false }
        return cameFrom != nil || id == mainID || orchestrator(id) != nil
    }

    /// Push a page over the chat (from the side bar, or Memory from the top bar).
    func show(_ page: AppPage) {
        keyboardProbe?.note("show")
        dismissKeyboard()
        sidebarOpen = false
        // the list is one level up from the page he opened from it, whichever way he takes there:
        // under it is the chat from before, not that page
        if page == .orchestrators, fromList {
            let under = outside
            fromList = false
            outside = nil
            cameFrom = under?.cameFrom
            route = under?.route ?? .new(agent: nil)
            chatKey = UUID()
        }
        path = NavigationPath()
        path.append(page)
        shownPage = page
    }

    /// The page show() last pushed (the side bar marks it while it is still open).
    private(set) var shownPage: AppPage? = nil

    /// A gary:// link opened the app. A connect link (a pairing code scanned by the Camera app,
    /// or anyone's link) is only offered: see `PairingGate`. gary://session/<id> opens a chat of
    /// the Gary this phone is connected to; it names no server.
    func handle(url: URL) {
        switch parseGaryLink(url) {
        case .connect(let connection):
            offerPairing(connection, from: .link)
        case .session(let id):
            if phase == .ready {
                open(session: id)
            } else if phase == .starting {
                Router.pendingSession = id  // taken once the saved connection has answered
            }
        case .unknown:
            break
        }
    }

    // --- a connection that arrived from outside ---------------------------------------------------

    /// The one offer waiting for an answer (a link, a scanned code, pasted text). The root view
    /// asks the person whenever it changes, whatever is on screen.
    private(set) var gate = PairingGate()
    /// An agreed connection is being checked.
    private(set) var pairingChecking = false
    /// Why an agreed connection could not be made, to tell the person when no Connect screen shows.
    var pairingFailure: String? = nil

    /// What this phone is connected to, or has kept: what an offer would replace.
    var keptConnection: Connection? { client?.connection ?? launch.connection ?? store.load() }

    /// Offer a connection that came from outside. Nothing is stored and nothing is sent to its
    /// server until the person agrees. Answers whether it names a server the phone could use.
    @discardableResult
    func offerPairing(_ connection: Connection, from source: PairingSource) -> Bool {
        gate.receive(connection, from: source, current: keptConnection) != nil
    }

    func declinePairing(_ id: UUID) {
        gate.decline(id)
    }

    /// The person agreed to the offer `id`: now, and only now, the server is asked. The connection
    /// is kept only when it answers; when it does not, what was connected before stays.
    func agreePairing(_ id: UUID) async {
        guard let connection = gate.agree(id) else { return }
        // the saved connection is still being checked: let it finish, so it cannot land after this
        while phase == .starting { try? await Task.sleep(for: .milliseconds(100)) }
        pairingChecking = true
        defer { pairingChecking = false }
        do {
            try await self.connect(connection)
        } catch {
            let why = (error as? ApiError)?.message ?? error.localizedDescription
            if phase == .connect {
                connectProblem = why
            } else {
                pairingFailure = "Could not connect to \(connection.url). \(why)\n\nYour connection is unchanged."
            }
        }
    }

    // --- motion --------------------------------------------------------------------------------

    func setMotion(_ value: MotionSetting) {
        motion = value
        UserDefaults.standard.set(value.rawValue, forKey: "gary.motion")
    }

    /// "off" when the big animations are switched off (the same key as the desktop app's).
    static let bigMotionKey = "gary.motion.big"

    func setBigMotion(_ on: Bool) {
        bigMotion = on
        UserDefaults.standard.set(on ? "on" : "off", forKey: AppModel.bigMotionKey)
    }

    // --- voice ---------------------------------------------------------------------------------

    static let speechKey = "gary.speechLanguage"

    /// Choose the speech language for every recording ("" is the phone's own language).
    func setSpeechLanguage(_ id: String) {
        speechLanguage = id
        UserDefaults.standard.set(id, forKey: AppModel.speechKey)
    }
}

/// When the keyboard was asked to go and when it went, on the app's own clock. A UI test cannot
/// time this from outside: on a loaded simulator one look at the screen takes seconds, so its
/// "the keyboard is still up" may be seconds old. Only there when the app is started with
/// `-garyDemo keyboard-probe` (launch arguments are read in a debug build only); KeyboardTests
/// reads `line` from an element that is one point large.
@MainActor
@Observable
final class KeyboardProbe {
    /// The last events as "word@milliseconds since the first one", oldest first.
    private(set) var line = ""
    @ObservationIgnored private var events: [String] = []
    @ObservationIgnored private var start: Date? = nil
    @ObservationIgnored private var watching: [any NSObjectProtocol] = []

    func watch() {
        let names: [(Notification.Name, String)] = [
            (UIResponder.keyboardWillShowNotification, "willShow"),
            (UIResponder.keyboardDidShowNotification, "didShow"),
            (UIResponder.keyboardWillHideNotification, "willHide"),
            (UIResponder.keyboardDidHideNotification, "didHide"),
        ]
        for (name, word) in names {
            let token = NotificationCenter.default.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated { self?.note(word) }
            }
            watching.append(token)
        }
    }

    func note(_ word: String) {
        let now = Date()
        if start == nil { start = now }
        let ms = Int((now.timeIntervalSince(start ?? now) * 1000).rounded())
        events.append("\(word)@\(ms)")
        if events.count > 60 { events.removeFirst(events.count - 60) }
        line = events.joined(separator: " ")
    }
}

/// What the app was launched with: in CI the screenshots start the app pointed at a fake daemon
/// on the runner, on a given screen, without typing. Read from launch arguments
/// (`-garyURL http://127.0.0.1:7517 -garyToken t -garyPage memory -garySession s1 -garyDemo x`).
struct LaunchOptions {
    let connection: Connection?
    /// sidebar, gary (the first orchestrator's page), orchestrators, home, jobs, skills, learning, memory, memory-list, artifacts, artifact-<id>,
    /// settings or settings-<page>.
    let page: String?
    let session: String?
    /// A state a screen should open in for a screenshot (tools-open, attachments, voice, ...).
    let demo: String?
    let motion: MotionSetting?
    /// A speech language to start with (`-garySpeech nb-NO`), for the Voice screenshot.
    let speech: String?
    /// A link the app is handed at start as if the system had opened it (`-garyOpen gary://...`),
    /// to show and test what a stranger's link does.
    let link: URL?

    /// Only a debug build (CI, Xcode) reads the launch arguments: a build that ships ignores
    /// them, so nothing handed to the process can point it at a server.
    init(defaults: UserDefaults = .standard) {
        #if DEBUG
        let read = { (key: String) -> String? in defaults.string(forKey: key) }
        #else
        let read = { (_: String) -> String? in nil }
        #endif
        if let url = read("garyURL"), let token = read("garyToken") {
            connection = Connection(url: url, token: token)
        } else {
            connection = nil
        }
        page = read("garyPage")
        session = read("garySession")
        demo = read("garyDemo")
        motion = read("garyMotion").flatMap(MotionSetting.init(rawValue:))
        speech = read("garySpeech")
        link = read("garyOpen").flatMap(URL.init(string:))
    }
}

/// Small pictures of attachments: the ones this phone sent, and the ones downloaded once.
@MainActor
final class ThumbnailCache {
    private let cache = NSCache<NSString, UIImage>()

    init() {
        cache.countLimit = 120
    }

    func keep(_ image: UIImage, for id: String) {
        cache.setObject(image, forKey: id as NSString)
    }

    func image(for id: String) -> UIImage? {
        cache.object(forKey: id as NSString)
    }
}
