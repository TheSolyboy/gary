import GaryKit
import Observation
import SwiftUI
import UIKit
import UserNotifications

/// Notification categories and actions. gary serve sets `category` in the push it sends.
enum PushIDs {
    static let approvalCategory = "GARY_APPROVAL"
    static let approve = "GARY_APPROVE"
    static let deny = "GARY_DENY"
}

/// Where a tapped notification goes, also before the app's model exists (a cold start from a
/// notification calls the delegate before the first screen is up).
@MainActor
enum Router {
    static weak var model: AppModel?
    static var pendingSession: String?

    static func open(session: String) {
        if let model, model.phase == .ready {
            model.open(session: session)
        } else {
            pendingSession = session
        }
    }

    /// The session a notification asked for while the app was starting, once.
    static func takePending() -> String? {
        defer { pendingSession = nil }
        return pendingSession
    }
}

final class AppDelegate: NSObject, UIApplicationDelegate {
    let notifications = NotificationHandler()
    let push = PushCenter()

    func application(
        _ application: UIApplication,
        didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil
    ) -> Bool {
        let center = UNUserNotificationCenter.current()
        center.delegate = notifications
        let approve = UNNotificationAction(
            identifier: PushIDs.approve, title: "Approve", options: [.authenticationRequired])
        let deny = UNNotificationAction(
            identifier: PushIDs.deny, title: "Deny", options: [.destructive, .authenticationRequired])
        center.setNotificationCategories([
            UNNotificationCategory(
                identifier: PushIDs.approvalCategory, actions: [approve, deny], intentIdentifiers: [],
                options: [])
        ])
        return true
    }

    func attach(_ model: AppModel) {
        Router.model = model
        push.model = model
        model.push = push
        Task { await push.refreshPermission() }
    }

    func application(_ application: UIApplication, didRegisterForRemoteNotificationsWithDeviceToken deviceToken: Data) {
        push.registered(token: hexToken(deviceToken))
    }

    func application(_ application: UIApplication, didFailToRegisterForRemoteNotificationsWithError error: any Error) {
        push.problem = error.localizedDescription
    }
}

/// Push for this phone: permission, the device token, and telling Gary about both.
@MainActor
@Observable
final class PushCenter {
    @ObservationIgnored weak var model: AppModel? = nil
    /// The APNs device token, as hex.
    var token: String? = UserDefaults.standard.string(forKey: "gary.pushToken")
    /// nil until asked, then whether iOS lets Gary show notifications.
    var allowed: Bool? = nil
    var problem: String? = nil
    /// The session whose turn should notify when it ends while the app is in the background.
    var watch: String? = nil

    var environment: String {
        #if DEBUG
            return "sandbox"
        #else
            return "production"
        #endif
    }

    func refreshPermission() async {
        let settings = await UNUserNotificationCenter.current().notificationSettings()
        switch settings.authorizationStatus {
        case .authorized, .provisional, .ephemeral:
            allowed = true
            UIApplication.shared.registerForRemoteNotifications()
        case .denied:
            allowed = false
        default:
            allowed = nil
        }
    }

    /// Ask once, at a moment it makes sense: the first time a turn runs from the phone.
    func askIfNeeded() async {
        guard allowed == nil, model?.launch.connection == nil else { return }
        do {
            let granted = try await UNUserNotificationCenter.current().requestAuthorization(options: [
                .alert, .sound, .badge,
            ])
            allowed = granted
            if granted { UIApplication.shared.registerForRemoteNotifications() }
        } catch {
            problem = error.localizedDescription
        }
    }

    func registered(token: String) {
        self.token = token
        UserDefaults.standard.set(token, forKey: "gary.pushToken")
        Task { await sync() }
    }

    /// Tell Gary where to send notifications, and which session to watch. A Gary without
    /// /v1/devices (older than API 10) answers 404, which is fine: it sends none.
    func sync() async {
        guard let token, let client = model?.client else { return }
        let device = DeviceRegistration(
            token: token, name: UIDevice.current.name, environment: environment, watch: watch)
        do {
            let sends = try await client.registerDevice(device)
            problem = sends ? nil : "This Gary is not set up to send notifications yet ([push] in its config.toml)."
        } catch let error as ApiError where error.status == 404 {
            problem = "This Gary does not send notifications yet. Update Gary to API level 7."
        } catch {
            problem = (error as? ApiError)?.message ?? error.localizedDescription
        }
    }

    /// The app went to the background (with a turn running in `session`) or came back (nil).
    func setWatch(_ session: String?) {
        guard watch != session else { return }
        watch = session
        Task { await sync() }
    }
}

/// Answers notifications. Not tied to the main actor: iOS calls it on its own queue, also while
/// the app runs in the background for a notification action.
final class NotificationHandler: NSObject, UNUserNotificationCenterDelegate, Sendable {
    func userNotificationCenter(
        _ center: UNUserNotificationCenter, willPresent notification: UNNotification
    ) async -> UNNotificationPresentationOptions {
        // While the app is open, the chat shows it already: only a job or another session's
        // approval comes in as a banner.
        let info = notification.request.content.userInfo
        let kind = info["kind"] as? String ?? ""
        return kind == "turn" ? [] : [.banner, .sound, .list]
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse)
        async
    {
        let info = response.notification.request.content.userInfo
        let session = info["session"] as? String
        let approval = info["approval"] as? String
        let action = response.actionIdentifier
        if action == PushIDs.approve || action == PushIDs.deny {
            guard let session, let approval else { return }
            await answer(session: session, approval: approval, approved: action == PushIDs.approve)
            return
        }
        if let session {
            await MainActor.run { Router.open(session: session) }
        }
    }

    private func answer(session: String, approval: String, approved: Bool) async {
        let group = Bundle.main.object(forInfoDictionaryKey: "GaryKeychainGroup") as? String
        guard let connection = ConnectionStore(accessGroup: group).load(),
            let client = try? GaryClient(connection: connection)
        else { return }
        do {
            try await client.answer(session: session, approval: approval, approved: approved)
        } catch {
            // The approval may be gone (answered on the PC, or the turn ended). Say so.
            let content = UNMutableNotificationContent()
            content.title = "Gary"
            content.body =
                (error as? ApiError)?.status == 404
                ? "That approval is no longer waiting."
                : "The answer did not reach Gary. Open the chat to answer there."
            content.userInfo = ["session": session]
            let request = UNNotificationRequest(identifier: "answer-\(approval)", content: content, trigger: nil)
            try? await UNUserNotificationCenter.current().add(request)
        }
    }
}
