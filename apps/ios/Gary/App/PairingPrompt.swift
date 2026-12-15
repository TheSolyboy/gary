import GaryKit
import SwiftUI
import UIKit

/// The question a connection from outside (a link, a scanned code, pasted text) must be answered
/// before anything is stored or sent to its server. A system alert put on top of whatever is
/// showing, a chat in the middle of a turn, a sheet, the Connect screen, so it is asked in every
/// state of the app, and nothing behind it moves. It names the server's address and says what
/// agreeing does (PairingOffer.message).
@MainActor
enum PairingPrompt {
    /// The alert on screen now, if any.
    private static weak var shown: UIAlertController?

    /// Ask about `offer`; answers go to `model`. Waits for a window, and for another alert to go
    /// (a cold start from a link can come before the first screen is up). Stops when the offer
    /// is not the one waiting any more, or the task is cancelled (a newer offer replaced it).
    static func ask(_ offer: PairingOffer, model: AppModel) async {
        for _ in 0..<200 {
            guard !Task.isCancelled, model.gate.offer?.id == offer.id else { return }
            if let old = shown, old.presentingViewController != nil {
                // an older offer still up: it goes, this one takes its place
                await dismiss(old)
                continue
            }
            if let top = topController(), !(top is UIAlertController), !top.isBeingPresented, !top.isBeingDismissed {
                let alert = UIAlertController(title: PairingOffer.title, message: offer.message, preferredStyle: .alert)
                let id = offer.id
                alert.addAction(
                    UIAlertAction(title: PairingOffer.declineLabel, style: .cancel) { _ in
                        Task { @MainActor in model.declinePairing(id) }
                    })
                alert.addAction(
                    UIAlertAction(title: PairingOffer.agreeLabel, style: .default) { _ in
                        Task { @MainActor in await model.agreePairing(id) }
                    })
                alert.view.accessibilityIdentifier = "pairing-offer"
                top.present(alert, animated: true)
                shown = alert
                return
            }
            try? await Task.sleep(for: .milliseconds(150))
        }
    }

    /// Say why an agreed connection could not be made (when no Connect screen shows it).
    static func tell(_ text: String, model: AppModel) async {
        for _ in 0..<200 {
            guard !Task.isCancelled, model.pairingFailure == text else { return }
            if let top = topController(), !(top is UIAlertController), !top.isBeingPresented, !top.isBeingDismissed {
                let alert = UIAlertController(title: "Could not connect", message: text, preferredStyle: .alert)
                alert.addAction(UIAlertAction(title: "OK", style: .default) { _ in Task { @MainActor in model.pairingFailure = nil } })
                alert.view.accessibilityIdentifier = "pairing-failed"
                top.present(alert, animated: true)
                return
            }
            try? await Task.sleep(for: .milliseconds(150))
        }
    }

    private static func dismiss(_ alert: UIAlertController) async {
        await withCheckedContinuation { done in
            alert.dismiss(animated: false) { done.resume() }
        }
    }

    /// The controller on top of everything the app has put on screen.
    private static func topController() -> UIViewController? {
        let scenes = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
        let window = scenes.flatMap(\.windows).first { $0.isKeyWindow } ?? scenes.first?.windows.first
        var top = window?.rootViewController
        while let next = top?.presentedViewController, !next.isBeingDismissed { top = next }
        return top
    }
}
