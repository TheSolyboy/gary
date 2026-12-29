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

/// Apple's voice control template: the state's name, the wave and the buttons, and nothing of the
/// conversation. A template holds five states, so a voice that is followed has one of its own, and
/// another is put up when who talks changes (`CarScreen.faces`).
@MainActor
final class CarScreenController {
    let talk: CarTalk
    private let interface: CPInterfaceController
    /// The template on the car's screen, and the states it holds.
    private var root: CPVoiceControlTemplate?
    private var holds: [CarFace] = []
    private var pictures: [CarFace: UIImage] = [:]
    private var loudness = CarLoudness()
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
    private var drawing: Task<Void, Never>?

    init(interface: CPInterfaceController, app: AppModel) {
        self.interface = interface
        talk = CarTalk(app: app)
    }

    func start() {
        guard #available(iOS 26.4, *) else { return }
        let scale = min(3, max(2, interface.carTraitCollection.displayScale.rounded()))
        let pictures = CarPictures(scale: scale, moving: talk.moves, tile: backdrop == nil)
        // drawn away from the main actor, what shows first before the rest
        drawing = Task { [weak self] in
            for screen in [CarScreen.starting, .paused, .hearing, .speaking] {
                let faces = screen.faces
                let made = await Task.detached(priority: .userInitiated) {
                    faces.map { ($0, pictures.image(for: $0)) }
                }.value
                guard let self, !Task.isCancelled else { return }
                for (face, image) in made { self.pictures[face] = image }
                self.follow()
            }
        }
        // CarPlay ignores a change that comes too soon after another, so the state is held to what
        // it should be, not only told once
        watching = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .milliseconds(60))
                self?.follow()
            }
        }
    }

    func stop() {
        watching?.cancel()
        watching = nil
        drawing?.cancel()
        drawing = nil
    }

    @available(iOS 26.4, *)
    private func template(_ faces: [CarFace]) -> CPVoiceControlTemplate {
        // one button for all of its states: with one for each, a press was lost when the state
        // changed under the finger (6 of 40 in the simulator, and none of 200 with one)
        var made: [CarButton: CPButton] = [:]
        return CPVoiceControlTemplate(
            voiceControlStates: faces.map { face in
                let state = state(face)
                state.actionButtons = face.screen.buttons.prefix(CPVoiceControlState.maximumActionButtonCount)
                    .map { kind in
                        let one = made[kind] ?? button(kind)
                        made[kind] = one
                        return one
                    }
                return state
            })
    }

    @available(iOS 26.4, *)
    private func state(_ face: CarFace) -> CPVoiceControlState {
        #if compiler(>=6.4)
        if #available(iOS 27, *), let backdrop {
            return CPVoiceControlState(
                identifier: face.id, titleVariants: [face.screen.title], image: pictures[face],
                backgroundImage: backdrop, repeats: true)
        }
        #endif
        return CPVoiceControlState(
            identifier: face.id, titleVariants: [face.screen.title], image: pictures[face], repeats: true)
    }

    private func follow() {
        // behind Maps or a call nothing is put up: he comes back to what it is then
        guard #available(iOS 26.4, *), !changing, talk.front || root == nil else { return }
        loudness.hear(talk.level, at: ProcessInfo.processInfo.systemUptime)
        let face = CarFace(talk.screen, talk.moves ? loudness.step : CarFace.steps / 2)
        guard let root, holds.contains(face) else {
            let faces = talk.screen.faces
            guard faces.allSatisfy({ pictures[$0] != nil }) else { return }  // being drawn
            // a new one each time: CarPlay shows a template's first state when it is put up, while one
            // that was up before still says that it is in the state it had then
            let wanted = template(faces)
            // CarPlay says when it shows; another before that leaves the car's screen empty, and a
            // state is taken only by a template that shows. It answers on a queue of its own.
            changing = true
            interface.setRootTemplate(wanted, animated: false) { @Sendable [weak self] shows, _ in
                Task { @MainActor in self?.changed(shows ? wanted : nil, holds: faces) }
            }
            return
        }
        if root.activeStateIdentifier != face.id {
            root.activateVoiceControlState(withIdentifier: face.id)
        }
    }

    /// The template shows; nil: CarPlay did not take it, and `follow` asks again.
    private func changed(_ template: CPVoiceControlTemplate?, holds faces: [CarFace]) {
        changing = false
        root = template
        holds = faces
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
