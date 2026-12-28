import SwiftUI
import UIKit

/// The swipe to the right that pulls the side bar out, anywhere on the chat where a finger that
/// goes sideways can mean nothing else. It gives way to what is under the finger: code and tables
/// that scroll sideways (also at their start, where one more swipe back would open the bar), text
/// that is being selected or has its handles out, and text that is written. From the very edge of
/// the screen a swipe always opens the bar, as everywhere on an iPhone (`SideEdge`).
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
        Self.tell(pan, onBegin, onMove, onEnd)
    }

    static func tell(
        _ pan: UIPanGestureRecognizer, _ onBegin: () -> Void, _ onMove: (CGFloat) -> Void,
        _ onEnd: ((moved: CGFloat, predicted: CGFloat)?) -> Void
    ) {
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

        override func touchesBegan(_ touches: Set<UITouch>, with event: UIEvent) {
            if numberOfTouches == 0, let first = touches.first { down = first.timestamp }
            super.touchesBegan(touches, with: event)
        }
    }

    @MainActor
    final class Rule: NSObject, UIGestureRecognizerDelegate {
        /// A finger that has rested this long is selecting, not swiping.
        static let rest: TimeInterval = 0.3

        func gestureRecognizer(_ pan: UIGestureRecognizer, shouldReceive touch: UITouch) -> Bool {
            guard let window = touch.window else { return true }
            let point = touch.location(in: window)
            if Self.handle(near: point, in: window) { return false }
            return !(touch.view is SideEdge.Strip) && !Self.takesSideways(touch.view)
        }

        func gestureRecognizerShouldBegin(_ recognizer: UIGestureRecognizer) -> Bool {
            guard let pan = recognizer as? HeldPan else { return true }
            let move = pan.translation(in: pan.view)
            let speed = pan.velocity(in: pan.view)
            let way = move == .zero ? speed : move
            guard way.x > 0, way.x > abs(way.y) * 1.5 else { return false }
            return ProcessInfo.processInfo.systemUptime - pan.down < Self.rest || move.x > 60
        }

        /// The chat's own scrolling up and down goes on; anything else has the finger alone.
        func gestureRecognizer(
            _ pan: UIGestureRecognizer, shouldRecognizeSimultaneouslyWith other: UIGestureRecognizer
        ) -> Bool {
            (other.view as? UIScrollView)?.panGestureRecognizer === other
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

/// The left edge of the chat, 16 points of nothing to see over it: a drag from there is the side
/// bar's, whatever is under it. A view of its own, since the navigation's way back takes a finger at
/// the edge of what is in it (on iOS 18 also when there is no way back). Only a handle of selected
/// text that has come out so far is let through.
struct SideEdge: UIViewRepresentable {
    static let width: CGFloat = 16
    let onBegin: () -> Void
    let onMove: (CGFloat) -> Void
    let onEnd: ((moved: CGFloat, predicted: CGFloat)?) -> Void

    final class Strip: UIView {
        override func hitTest(_ point: CGPoint, with event: UIEvent?) -> UIView? {
            guard bounds.contains(point), let window else { return nil }
            return SideSwipe.Rule.handle(near: convert(point, to: window), in: window) ? nil : self
        }
    }

    @MainActor
    final class Finger: NSObject {
        var edge: SideEdge
        init(_ edge: SideEdge) { self.edge = edge }
        @objc func moved(_ pan: UIPanGestureRecognizer) {
            SideSwipe.tell(pan, edge.onBegin, edge.onMove, edge.onEnd)
        }
    }

    func makeCoordinator() -> Finger { Finger(self) }

    func makeUIView(context: Context) -> Strip {
        let strip = Strip()
        strip.backgroundColor = .clear
        strip.isAccessibilityElement = false
        strip.addGestureRecognizer(UIPanGestureRecognizer(target: context.coordinator, action: #selector(Finger.moved)))
        return strip
    }

    func updateUIView(_ strip: Strip, context: Context) { context.coordinator.edge = self }
}
