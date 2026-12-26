import GaryKit
import SwiftUI

/// The live Quiff in flight: an overlay over the whole chat that plays the jump out of the
/// composer (or the hop down to a new message, or the fade under Reduced motion) from where Quiff
/// stood to where it goes, then hands over to the Quiff waiting there (LiveQuiffRow, hidden until
/// then). While it flies it is the only live Quiff on screen, and it carries `turn-quiff`.
///
/// The landing place is read again every frame: the transcript can move under it (the new
/// message lays out, the chat scrolls to the bottom). Either end off screen: no flight, Quiff is
/// simply there when it is over. Pixel art stays crisp: whole-number scale, no smoothing, whole
/// points. The maths is GaryKit's QuiffJump (the desktop's lib/quiffJump.ts).
struct QuiffFlightOverlay: View {
    let chat: ChatModel
    let flight: QuiffFlight
    @Environment(\.garyBigMotion) private var big

    private let scale = 2.0

    /// Motion off (the setting, or Reduce Motion when it is followed) or Big animations off:
    /// a fade, never a jump.
    private var kind: QuiffFlightKind { big ? flight.kind : .fade }

    var body: some View {
        GeometryReader { proxy in
            let bounds = proxy.frame(in: .global)
            TimelineView(.animation) { context in
                sprite(now: context.date, bounds: bounds)
            }
        }
        .ignoresSafeArea()
        .allowsHitTesting(false)
        .task(id: flight.id) {
            let left = QuiffJump.totalMs(kind) - Date().timeIntervalSince(flight.started) * 1000
            if left > 0 { try? await Task.sleep(for: .milliseconds(Int(left.rounded(.up)))) }
            chat.endFlight(flight.id)
        }
    }

    @ViewBuilder
    private func sprite(now: Date, bounds: CGRect) -> some View {
        if let sheet = QuiffAssets.shared.sheet {
            let from = sheet.feet(
                left: Double(flight.from.minX), top: Double(flight.from.minY), size: .full, scale: scale)
            // where it lands, once the transcript has laid the place out
            let target = chat.liveRect.map {
                sheet.feet(left: Double($0.minX), top: Double($0.minY), size: .full, scale: scale)
            }
            let elapsed = target == nil ? 0 : now.timeIntervalSince(flight.started) * 1000
            let frame = quiffFlightFrame(
                kind, t: elapsed, from: from, to: target ?? from, sheet: sheet, size: .full, rest: chat.quiffState)
            let onScreen = inside(from, bounds) && (target.map { inside($0, bounds) } ?? true)
            // once it is over, the last frame stays until the flight ends (the same update shows
            // the Quiff that waited), so there is never a moment with none
            if onScreen,
                let rect = sheet.poseRect(frame.pose, at: frame.at, size: .full, scale: scale),
                let image = QuiffAssets.shared.frame(.full, named: frame.pose, index: frame.index, colour: chat.agent.colour)
            {
                Image(decorative: image, scale: 1)
                    .interpolation(.none)
                    .resizable()
                    .frame(width: CGFloat(rect.width), height: CGFloat(rect.height))
                    .position(
                        x: CGFloat(rect.x) - bounds.minX + CGFloat(rect.width) / 2,
                        y: CGFloat(rect.y) - bounds.minY + CGFloat(rect.height) / 2)
                    .opacity(frame.opacity)
                    .accessibilityElement()
                    .accessibilityLabel("\(chat.agent.name), \(frame.pose)")
                    .accessibilityIdentifier("turn-quiff")
                    .accessibilityValue("flying")
            }
        }
    }

    /// A point on screen, with a margin so a Quiff at the very edge still counts.
    private func inside(_ point: QuiffPoint, _ bounds: CGRect) -> Bool {
        bounds.insetBy(dx: -40, dy: -40).contains(CGPoint(x: point.x, y: point.y))
    }
}
