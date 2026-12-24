import SwiftUI
import UIKit

/// The transcript's own UIScrollView, for the two things SwiftUI's scroll position does not do:
/// keep what is read where it is while older messages come in over it (an anchor holds the bottom
/// only while the chat is there), and an animated way down that arrives (on iOS 26 one asked for
/// with `ScrollPosition` did not move at all).
@MainActor
final class ScrollHold {
    private weak var view: UIScrollView?
    private var watching: NSKeyValueObservation?
    /// The height of the chat before older messages were asked for.
    private var held: CGFloat?

    fileprivate func found(_ view: UIScrollView) {
        guard view !== self.view else { return }
        self.view = view
        // told as the new height is set, before anything is drawn with it
        watching = view.observe(\.contentSize, options: [.new]) { [weak self] _, change in
            let height = change.newValue?.height
            MainActor.assumeIsolated { self?.grew(to: height) }
        }
    }

    /// What is laid out over what he reads changes its height with the next layout (older messages
    /// come in, a picture has loaded): what he reads moves by as much, and what is seen with it.
    func holdForAbove() {
        guard held == nil else { return }
        held = view?.contentSize.height
        // it did not change after all: a later change is somebody else's
        Task { [weak self] in
            try? await Task.sleep(for: .milliseconds(300))
            self?.held = nil
        }
    }

    private func grew(to height: CGFloat?) {
        guard let before = held, let height, abs(height - before) > 0.5, let view else { return }
        held = nil
        view.contentOffset.y += height - before
    }

    /// Whether something at `y` on the screen is over what can be read.
    func isAbove(_ y: CGFloat) -> Bool {
        guard let view else { return false }
        return y < view.convert(CGPoint(x: 0, y: view.bounds.minY + view.adjustedContentInset.top), to: nil).y
    }

    /// What can be read, in height: the scroll view runs under its bars and the composer.
    private func shown(_ view: UIScrollView) -> CGFloat {
        view.bounds.height - view.adjustedContentInset.top - view.adjustedContentInset.bottom
    }

    /// What is laid out is less than two screens of it, as it is now.
    var short: Bool {
        view.map { $0.contentSize.height < shown($0) * 2 } ?? false
    }

    /// He is within a screen and a half of its top, as it is now. SwiftUI tells a moment later, and
    /// a page that has just come in has moved him away from there.
    var nearTop: Bool {
        view.map { $0.contentOffset.y + $0.adjustedContentInset.top < shown($0) * 1.5 } ?? false
    }

    /// To the end of what is laid out. False when there is no scroll view yet.
    func toEnd(animated: Bool) -> Bool {
        guard let view else { return false }
        let end = view.contentSize.height + view.adjustedContentInset.bottom - view.bounds.height
        view.setContentOffset(CGPoint(x: view.contentOffset.x, y: max(-view.adjustedContentInset.top, end)), animated: animated)
        return true
    }
}

/// In the scroll view's content, nothing to see: it finds the scroll view it stands in.
struct ScrollFinder: UIViewRepresentable {
    let hold: ScrollHold

    func makeUIView(context: Context) -> Finder { Finder(hold: hold) }
    func updateUIView(_ view: Finder, context: Context) {}

    final class Finder: UIView {
        private let hold: ScrollHold

        init(hold: ScrollHold) {
            self.hold = hold
            super.init(frame: .zero)
            isUserInteractionEnabled = false
        }

        @available(*, unavailable)
        required init?(coder: NSCoder) { fatalError("not from a nib") }

        override func didMoveToWindow() {
            super.didMoveToWindow()
            var up = superview
            while let here = up {
                if let scroll = here as? UIScrollView { return hold.found(scroll) }
                up = here.superview
            }
        }
    }
}

extension EnvironmentValues {
    /// A picture whose top stands at this height on the screen is about to take its real size.
    @Entry var pictureGrows: @MainActor (CGFloat) -> Void = { _ in }
}
