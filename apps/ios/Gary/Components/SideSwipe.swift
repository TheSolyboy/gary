import SwiftUI
import UIKit

/// The swipe to the right that pulls the side bar out, anywhere on the chat where a finger that
/// goes sideways can mean nothing else. It gives way to what is under the finger: code and tables
/// that scroll sideways (also at their start, where one more swipe back would open the bar), text
/// that is being selected or has its handles out, and text that is written. From the very edge of
/// the screen it always opens the bar, as everywhere on an iPhone.
struct SideSwipe: UIGestureRecognizerRepresentable {
    /// The chat shows, and the bar is closed.
    let enabled: Bool
    let onBegin: () -> Void
    let onMove: (CGFloat) -> Void
    /// How far it went, and how far it was going; nil: it was cancelled.
    let onEnd: ((moved: CGFloat, predicted: CGFloat)?) -> Void

    func makeCoordinator(converter: CoordinateSpaceConverter) -> Rule { Rule() }

    func makeUIGestureRecognizer(context: Context) -> HeldPan {
        let pan = HeldPan()
        pan.maximumNumberOfTouches = 1
        pan.delegate = context.coordinator
        pan.isEnabled = enabled
        return pan
    }

    func updateUIGestureRecognizer(_ pan: HeldPan, context: Context) {
        if pan.isEnabled != enabled { pan.isEnabled = enabled }
    }

    func handleUIGestureRecognizerAction(_ pan: HeldPan, context: Context) {
        let moved = pan.translation(in: pan.view).x
        switch pan.state {
        case .began:
            onBegin()
            onMove(max(0, moved))
        case .changed:
            onMove(max(0, moved))
        case .ended:
            onEnd((moved, moved + pan.velocity(in: pan.view).x * 0.25))
        case .cancelled, .failed:
            onEnd(nil)
        default:
            break
        }
    }

    /// A pan that knows when its finger came down.
    final class HeldPan: UIPanGestureRecognizer {
        private(set) var down: TimeInterval = 0
        /// And that it came down at the edge of the screen, where the system may hold it back a
        /// while before it tells.
        private(set) var atEdge = false

        override func touchesBegan(_ touches: Set<UITouch>, with event: UIEvent) {
            if numberOfTouches == 0, let first = touches.first {
                down = first.timestamp
                atEdge = first.location(in: nil).x <= Rule.edge
            }
            super.touchesBegan(touches, with: event)
        }
    }

    @MainActor
    final class Rule: NSObject, UIGestureRecognizerDelegate {
        /// From here to the left edge nothing else is meant.
        static let edge: CGFloat = 16
        /// A finger that has rested this long is selecting, not swiping.
        static let rest: TimeInterval = 0.3

        func gestureRecognizer(_ pan: UIGestureRecognizer, shouldReceive touch: UITouch) -> Bool {
            guard let window = touch.window else { return true }
            let point = touch.location(in: window)
            if Self.handle(near: point, in: window) { return false }
            return point.x <= Self.edge || !Self.takesSideways(touch.view)
        }

        func gestureRecognizerShouldBegin(_ recognizer: UIGestureRecognizer) -> Bool {
            guard let pan = recognizer as? HeldPan else { return true }
            let move = pan.translation(in: pan.view)
            let speed = pan.velocity(in: pan.view)
            let way = move == .zero ? speed : move
            guard way.x > 0, way.x > abs(way.y) * 1.5 else { return false }
            return pan.atEdge || ProcessInfo.processInfo.systemUptime - pan.down < Self.rest || move.x > 60
        }

        /// The chat's own scrolling up and down goes on, and so does the way back from the edge,
        /// which leads nowhere here (on iOS 18 it took the finger all the same). Anything else has
        /// the finger alone.
        func gestureRecognizer(
            _ pan: UIGestureRecognizer, shouldRecognizeSimultaneouslyWith other: UIGestureRecognizer
        ) -> Bool {
            other is UIScreenEdgePanGestureRecognizer || (other.view as? UIScrollView)?.panGestureRecognizer === other
        }

        /// Something from `view` up takes a finger that goes sideways: a scroll view with more to
        /// its sides than it shows, a field that is written in, or words of which some are selected
        /// (on iOS 26 the words of an answer are a text input too, only not one to write in).
        static func takesSideways(_ view: UIView?) -> Bool {
            var here = view
            while let view = here {
                if view is UITextField || (view as? UITextView)?.isEditable == true { return true }
                if let words = view as? any UITextInput, let range = words.selectedTextRange, !range.isEmpty { return true }
                if let scroll = view as? UIScrollView, scroll.isScrollEnabled,
                    scroll.contentSize.width + scroll.adjustedContentInset.left + scroll.adjustedContentInset.right
                        > scroll.bounds.width + 1
                {
                    return true
                }
                here = view.superview
            }
            return false
        }

        /// A handle of selected text is under the finger. iOS has no public word for them: they
        /// are found by name, and without one the swipe only is as it was.
        static func handle(near point: CGPoint, in view: UIView) -> Bool {
            for child in view.subviews where !child.isHidden && child.alpha > 0.01 {
                let name = String(describing: type(of: child))
                if name.contains("SelectionHandle") || name.contains("Lollipop") || name.contains("SelectionGrabber") {
                    let place = child.convert(child.bounds, to: nil).insetBy(dx: -22, dy: -22)
                    if place.contains(point) { return true }
                }
                if handle(near: point, in: child) { return true }
            }
            return false
        }
    }
}
