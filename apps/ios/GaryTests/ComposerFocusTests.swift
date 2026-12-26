import SwiftUI
import Testing
import UIKit

@testable import Gary

/// The composer's text view and the keyboard, in a window of its own.
@MainActor
@Suite("The composer's focus", .serialized)
struct ComposerFocusTests {
    @MainActor
    private final class Field {
        var focused = false
        /// What SwiftUI hands the field may be older than what it was told.
        var stale: Bool?
        let window: UIWindow
        let host: UIHostingController<AnyView>
        private let before: UIWindow?

        init() throws {
            let scene = try #require(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
            before = scene.keyWindow
            window = UIWindow(windowScene: scene)
            host = UIHostingController(rootView: AnyView(EmptyView()))
            window.rootViewController = host
            window.makeKeyAndVisible()
        }

        func update(_ text: String) async throws -> PasteTextView {
            host.rootView = AnyView(
                ComposerField(
                    placeholder: "Message", text: .constant(text),
                    focused: Binding(get: { self.stale ?? self.focused }, set: { self.focused = $0 }), identifier: "field"
                ) { _ in })
            host.view.layoutIfNeeded()
            try await Task.sleep(for: .milliseconds(100))
            let view = try #require(find(host.view))
            #expect(view.text == text && view.window != nil)
            return view
        }

        private func find(_ view: UIView) -> PasteTextView? {
            (view as? PasteTextView) ?? view.subviews.lazy.compactMap { self.find($0) }.first
        }

        func close() {
            window.isHidden = true
            before?.makeKey()
        }
    }

    @Test func aFocusLeftFromBeforeDoesNotBringTheKeyboardBack() async throws {
        let field = try Field()
        defer { field.close() }
        let view = try await field.update("a")
        #expect(view.becomeFirstResponder() && field.focused)
        view.resignFirstResponder()
        #expect(!field.focused)
        field.stale = true
        _ = try await field.update("b")
        #expect(!view.isFirstResponder, "the keyboard came back by itself")
    }

    @Test func itKeepsTheKeyboardWhileHeWritesAndLetsItGoWhenAsked() async throws {
        let field = try Field()
        defer { field.close() }
        let view = try await field.update("a")
        #expect(view.becomeFirstResponder())
        _ = try await field.update("ab")
        #expect(view.isFirstResponder && field.focused)
        field.focused = false
        _ = try await field.update("abc")
        #expect(!view.isFirstResponder)
    }
}
