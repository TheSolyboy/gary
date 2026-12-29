// CarPlay's screen for Gary. Only in builds made with GARY_CARPLAY=YES (carplay.yml): Apple gives
// the right to it for each app, and a build that asks for it without having it cannot be signed.
// Everything else about the car is in CarTalk.swift and is built and tested always.
#if GARY_CARPLAY
import CarPlay
import GaryKit
import Observation
import UIKit

/// Connected by CarPlay, also when the app has no window on the phone (it is locked, or was not
/// running): the app's model is shared, not the window's.
final class CarSceneDelegate: UIResponder, CPTemplateApplicationSceneDelegate {
    private var screen: CarScreenController?

    func templateApplicationScene(
        _ scene: CPTemplateApplicationScene, didConnect interface: CPInterfaceController
    ) {
        guard #available(iOS 26.4, *) else { return }  // CarPlay has no such apps before
        let screen = CarScreenController(interface: interface, app: AppModel.shared)
        self.screen?.stop()
        self.screen = screen
        CarSeat.shared.take(screen.talk)
        screen.start()
        if scene.activationState == .foregroundActive { screen.talk.appear() }
    }

    func templateApplicationScene(
        _ scene: CPTemplateApplicationScene, didDisconnectInterfaceController interface: CPInterfaceController
    ) {
        guard let old = screen else { return }
        old.stop()
        CarSeat.shared.leave(old.talk)
        screen = nil
    }

    func sceneDidBecomeActive(_ scene: UIScene) { screen?.talk.appear() }

    func sceneDidEnterBackground(_ scene: UIScene) { screen?.talk.disappear() }
}

/// A voice control template with a state for each `CarScreen`: its name, its picture and its
/// buttons. Nothing of the conversation is shown. A template holds five states, so there are two:
/// the conversation's, and that of a pause and what stopped it.
@MainActor
final class CarScreenController {
    let talk: CarTalk
    private let interface: CPInterfaceController
    /// The template on the car's screen, and the states it holds.
    private var root: CPVoiceControlTemplate?
    private var holds: [CarScreen] = []
    private var pictures: [CarScreen: UIImage] = [:]
    /// Gary's ground behind the template; nil where CarPlay takes none.
    private let backdrop: UIImage? = {
        #if compiler(>=6.4)  // the iOS 27 SDK
        if #available(iOS 27, *) { return CarPictures.backdrop() }
        #endif
        return nil
    }()
    /// A template is on its way to the screen.
    private var changing = false
    private var watching: Task<Void, Never>?

    init(interface: CPInterfaceController, app: AppModel) {
        self.interface = interface
        talk = CarTalk(app: app)
    }

    func start() {
        guard #available(iOS 26.4, *) else { return }
        let pictures = CarPictures(moving: talk.moves, tile: backdrop == nil)
        for screen in CarScreen.allCases { self.pictures[screen] = pictures.image(for: screen) }
        follow()
        // CarPlay ignores a change that comes too soon after another, so the state is held to what
        // it should be, not only told once
        watching = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .milliseconds(200))
                self?.follow()
            }
        }
    }

    func stop() {
        watching?.cancel()
        watching = nil
    }

    @available(iOS 26.4, *)
    private func template(_ screens: [CarScreen]) -> CPVoiceControlTemplate {
        CPVoiceControlTemplate(
            voiceControlStates: screens.map { screen in
                let state = state(screen)
                state.actionButtons = screen.buttons.prefix(CPVoiceControlState.maximumActionButtonCount)
                    .map(button)
                return state
            })
    }

    @available(iOS 26.4, *)
    private func state(_ screen: CarScreen) -> CPVoiceControlState {
        #if compiler(>=6.4)
        if #available(iOS 27, *), let backdrop {
            return CPVoiceControlState(
                identifier: screen.rawValue, titleVariants: [screen.title], image: pictures[screen],
                backgroundImage: backdrop, repeats: true)
        }
        #endif
        return CPVoiceControlState(
            identifier: screen.rawValue, titleVariants: [screen.title], image: pictures[screen], repeats: true)
    }

    private func follow() {
        // behind Maps or a call nothing is put up: he comes back to what it is then
        guard #available(iOS 26.4, *), !changing, talk.front || root == nil else { return }
        guard let root, holds.contains(talk.screen) else {
            // a new one each time: CarPlay shows a template's first state when it is put up, while one
            // that was up before still says that it is in the state it had then
            let screens = CarScreen.talking.contains(talk.screen) ? CarScreen.talking : CarScreen.stopped
            let wanted = template(screens)
            // CarPlay says when it shows; another before that leaves the car's screen empty, and a
            // state is taken only by a template that shows. It answers on a queue of its own.
            changing = true
            interface.setRootTemplate(wanted, animated: false) { @Sendable [weak self] shows, _ in
                Task { @MainActor in self?.changed(shows ? wanted : nil, holds: screens) }
            }
            return
        }
        if root.activeStateIdentifier != talk.screen.rawValue {
            root.activateVoiceControlState(withIdentifier: talk.screen.rawValue)
        }
    }

    /// The template shows; nil: CarPlay did not take it, and `follow` asks again.
    private func changed(_ template: CPVoiceControlTemplate?, holds screens: [CarScreen]) {
        changing = false
        root = template
        holds = screens
        guard template != nil else { return }
        talk.drew()
        follow()
    }

    private func button(_ kind: CarButton) -> CPButton {
        // the template shows a button's picture and not its title, so the word is the picture
        let image = CarPictures.word(kind.title)
        // CarPlay calls this on a queue of its own, not on the main one: a closure that is the main
        // actor's stops the app there (seen in the simulator)
        let button = CPButton(image: image) { @Sendable [weak self] _ in
            Task { @MainActor in self?.talk.press(kind) }
        }
        button.title = kind.title
        return button
    }
}
#endif
