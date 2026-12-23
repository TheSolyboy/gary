import GaryKit
import SwiftUI

@main
struct GaryApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) private var delegate
    @State private var model = AppModel.shared

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(model)
                .onOpenURL { model.handle(url: $0) }
                .task {
                    delegate.attach(model)
                    await model.start()
                }
        }
    }
}

struct RootView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        Group {
            switch model.phase {
            case .starting:
                ZStack {
                    GaryBackground()
                    QuiffView(state: .idle, scale: 4)
                }
            case .connect:
                ConnectView()
            case .ready:
                MainShell().overlay(alignment: .topLeading) { KeyboardProbeMark() }
            }
        }
        .animation(.easeOut(duration: 0.2), value: model.phase)
        // a connection that came from outside is asked about in every state, over whatever shows
        .task(id: model.gate.offer?.id) {
            if let offer = model.gate.offer { await PairingPrompt.ask(offer, model: model) }
        }
        .task(id: model.pairingFailure) {
            if let why = model.pairingFailure, model.phase != .connect { await PairingPrompt.tell(why, model: model) }
        }
        // the theme's light or dark, so the status bar, the keyboard and sheets follow it
        .preferredColorScheme(Look.shared.paint.scheme)
        .environment(\.garyMotion, model.motion.allows(systemReduced: reduceMotion))
        .environment(\.garyBigMotion, model.bigMotion && model.motion.allows(systemReduced: reduceMotion))
    }
}

/// Where KeyboardTests reads the keyboard's own clock (`KeyboardProbe`): one point large, drawn in
/// no colour, and only there when the app was started with `-garyDemo keyboard-probe`.
struct KeyboardProbeMark: View {
    @Environment(AppModel.self) private var app

    var body: some View {
        if let probe = app.keyboardProbe {
            Text(probe.line)
                .font(.system(size: 1))
                .foregroundStyle(.clear)
                .frame(width: 1, height: 1)
                .clipped()
                .allowsHitTesting(false)
                .accessibilityIdentifier("keyboard-probe")
        }
    }
}

/// One chat screen, like the Claude and ChatGPT apps: no tab bar. The side bar (Home, Jobs,
/// Skills, Learning, Memory, the chats, Settings) slides in from the left, from the top-left
/// button or a drag from the left edge, and pushes the chat aside; its pages are pushed over
/// the chat.
struct MainShell: View {
    @Environment(AppModel.self) private var app
    @Environment(\.garyMotion) private var motion
    @Environment(\.scenePhase) private var scenePhase
    /// How far a drag has moved the side bar from where it rests (open or closed).
    @State private var drag: CGFloat = 0
    /// How far a sideways swipe across the chat has pulled the closed bar out. A GestureState, so
    /// it goes back to 0 by itself when the transcript's scrolling takes the touch over.
    @GestureState private var pull: CGFloat = 0
    @State private var barMounted = false

    var body: some View {
        @Bindable var app = app
        GeometryReader { proxy in
            let width = min(330, proxy.size.width * 0.84)
            let shown = min(max((app.sidebarOpen ? width : 0) + drag + pull, 0), width)
            ZStack(alignment: .leading) {
                NavigationStack(path: $app.path) {
                    ChatView(route: app.route)
                        .id(app.chatKey)
                        .navigationDestination(for: AppPage.self) { page in
                            switch page {
                            case .home: HomeView()
                            case .orchestrators: OrchestratorsView()
                            case .jobs: JobsView()
                            case .skills: SkillsView()
                            case .learning: LearningView()
                            case .memory: MemoryScreen()
                            case .artifacts: ArtifactsView()
                            case .themes: ThemesView()
                            case .settings: SettingsView()
                            case .setting(let section): SettingsPageView(page: section)
                            }
                        }
                        // an artifact from the Artifacts page (and -garyPage artifact-<id>)
                        .navigationDestination(for: ArtifactPageRoute.self) { route in
                            ArtifactViewer(ref: ArtifactRef(id: route.id))
                        }
                }
                .tint(Palette.orange)
                // a theme being previewed: the whole app wears it, with Keep and Back
                .safeAreaInset(edge: .bottom, spacing: 0) {
                    if Look.shared.previewing != nil {
                        PreviewBar()
                    }
                }
                .overlay {
                    // the chat dims while the side bar is out; a tap on it closes the bar. Only
                    // there while the bar shows: a clear layer left over the chat made the
                    // composer and every button under it unreachable for VoiceOver and tests.
                    if shown > 0 {
                        Palette.shade
                            .opacity(0.5 * shown / width)
                            .ignoresSafeArea()
                            .allowsHitTesting(app.sidebarOpen)
                            .onTapGesture { close() }
                            .accessibilityHidden(true)
                            .transition(.opacity)
                    }
                }
                .offset(x: shown)
                .accessibilityHidden(app.sidebarOpen)

                // Mounted while it shows or slides; taken out once it is closed, for the same
                // reason as the dimming above.
                if barMounted || shown > 0 {
                    SideBar(edge: min(1, Double(shown) / 48))
                        .frame(width: width)
                        .offset(x: shown - width)
                        .accessibilityHidden(!app.sidebarOpen)
                        .transition(.move(edge: .leading))
                }
            }
            // a swipe right anywhere on the chat opens the bar too; on the ZStack, so a drag that
            // starts on the edge strip below is not counted twice
            .simultaneousGesture(
                openDrag(width, height: proxy.size.height),
                including: !app.sidebarOpen && app.path.isEmpty ? .all : .subviews
            )
            .overlay(alignment: .leading) {
                // a drag from the left edge opens the bar; only on the chat itself, since on a
                // pushed page the same edge swipe goes back
                if !app.sidebarOpen && app.path.isEmpty {
                    Color.clear
                        .frame(width: 16)
                        .padding(.top, 110)
                        .padding(.bottom, 130)
                        .contentShape(Rectangle())
                        .gesture(edgeDrag(width))
                }
            }
            .simultaneousGesture(closeDrag(width), including: app.sidebarOpen ? .all : .subviews)
            // the keyboard never stays up over the side bar or a pushed page (see dismissKeyboard)
            .onChange(of: app.sidebarOpen) { _, open in
                if open {
                    app.dismissKeyboard()
                    barMounted = true
                } else {
                    // after the slide out
                    Task { @MainActor in
                        try? await Task.sleep(for: .milliseconds(450))
                        if !app.sidebarOpen && drag == 0 && pull == 0 { barMounted = false }
                    }
                }
            }
            .onChange(of: app.path) { _, _ in app.dismissKeyboard() }
            .onChange(of: scenePhase) { _, phase in
                if phase == .background { app.dismissKeyboard() }
                // back to the front: another device may have chosen another theme
                // and Gary may have been updated, or may not have answered when the app started
                if phase == .active {
                    Task {
                        await app.refreshHealth()
                        await app.refreshThemes()
                    }
                }
            }
            .animation(motion ? .spring(duration: 0.32, bounce: 0.08) : nil, value: app.sidebarOpen)
            .animation(motion ? .interactiveSpring() : nil, value: drag)
            .animation(motion ? .interactiveSpring() : nil, value: pull)
        }
    }

    private func close() {
        app.sidebarOpen = false
    }

    private func edgeDrag(_ width: CGFloat) -> some Gesture {
        DragGesture(minimumDistance: 8)
            .onChanged { value in
                if drag == 0 { app.dismissKeyboard() }
                drag = max(0, value.translation.width)
            }
            .onEnded { value in
                let open = value.translation.width > width * 0.35 || value.predictedEndTranslation.width > width * 0.6
                drag = 0
                app.setSidebar(open)
            }
    }

    /// A clearly sideways swipe to the right across the chat (not one that starts on the
    /// composer, where a drag moves the text selection): the bar follows the finger and opens on
    /// release past a short distance. A vertical scroll of the transcript never moves it.
    private func openDrag(_ width: CGFloat, height: CGFloat) -> some Gesture {
        DragGesture(minimumDistance: 20)
            .updating($pull) { value, pull, _ in
                let move = value.translation
                guard value.startLocation.y < height - 130, move.width > 0, move.width > abs(move.height) * 1.5
                else {
                    pull = 0
                    return
                }
                pull = move.width
            }
            .onEnded { value in
                let move = value.translation
                guard value.startLocation.y < height - 130, move.width > 60, move.width > abs(move.height) * 1.5
                else { return }
                if move.width > width * 0.3 || value.predictedEndTranslation.width > width * 0.5 {
                    app.setSidebar(true)
                }
            }
    }

    private func closeDrag(_ width: CGFloat) -> some Gesture {
        DragGesture(minimumDistance: 18)
            .onChanged { value in
                // only a sideways drag to the left moves the bar; a scroll in the list does not
                guard abs(value.translation.width) > abs(value.translation.height) else { return }
                drag = min(0, value.translation.width)
            }
            .onEnded { value in
                let shut = value.translation.width < -width * 0.3 || value.predictedEndTranslation.width < -width * 0.5
                drag = 0
                if shut && abs(value.translation.width) > abs(value.translation.height) { close() }
            }
    }
}
