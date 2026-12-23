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
        self.screen = screen
        screen.start()
        if scene.activationState == .foregroundActive { screen.talk.appear() }
    }

    func templateApplicationScene(
        _ scene: CPTemplateApplicationScene, didDisconnectInterfaceController interface: CPInterfaceController
    ) {
        screen?.stop()
        screen = nil
    }

    func sceneDidBecomeActive(_ scene: UIScene) { screen?.talk.appear() }

    func sceneDidEnterBackground(_ scene: UIScene) { screen?.talk.disappear() }
}

/// One voice control template with a state for each `CarScreen`: its name, its picture and its
/// buttons. Nothing of the conversation is shown.
@MainActor
final class CarScreenController {
    let talk: CarTalk
    private let interface: CPInterfaceController
    private var template: CPVoiceControlTemplate?
    private var watching: Task<Void, Never>?

    init(interface: CPInterfaceController, app: AppModel) {
        self.interface = interface
        talk = CarTalk(app: app)
    }

    func start() {
        guard #available(iOS 26.4, *) else { return }
        let scale = max(2, interface.carTraitCollection.displayScale)
        let pictures = CarPictures(scale: scale, moving: talk.moves)
        let states = CarScreen.allCases.map { screen in
            let state = CPVoiceControlState(
                identifier: screen.rawValue, titleVariants: [screen.title],
                image: pictures.image(for: screen), repeats: true)
            state.actionButtons = screen.buttons.prefix(CPVoiceControlState.maximumActionButtonCount).map(button)
            return state
        }
        let made = CPVoiceControlTemplate(voiceControlStates: states)
        template = made
        interface.setRootTemplate(made, animated: false, completion: nil)
        // CarPlay ignores a change that comes too soon after another, so the state is held to what
        // it should be, not only told once
        watching = Task { [weak self] in
            while !Task.isCancelled {
                self?.follow()
                try? await Task.sleep(for: .milliseconds(200))
            }
        }
    }

    func stop() {
        watching?.cancel()
        watching = nil
        talk.leave()
    }

    private func follow() {
        guard let template, template.activeStateIdentifier != talk.screen.rawValue else { return }
        template.activateVoiceControlState(withIdentifier: talk.screen.rawValue)
    }

    private func button(_ kind: CarButton) -> CPButton {
        let image = UIImage(systemName: kind.symbol) ?? UIImage()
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
