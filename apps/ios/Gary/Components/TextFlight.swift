import GaryKit
import SwiftUI
import UIKit

/// What was typed, in flight: an overlay over the whole chat that draws the composer's text as
/// pixels where it stood, then flies them up to the new message, where they settle as its words
/// (the message's own text is held back until then; see UserBubble). The landing place is read
/// again every frame: the transcript moves under it while the chat scrolls to the new message.
/// The maths is GaryKit's TextFlight (the desktop's lib/textFlight.ts). Never with Motion
/// reduced: the chat does not start a flight then.
struct TextFlightOverlay: View {
    let chat: ChatModel
    let flight: SentFlight
    @State private var plan = FlightPlan()

    var body: some View {
        GeometryReader { proxy in
            let bounds = proxy.frame(in: .global)
            TimelineView(.animation) { timeline in
                let layers = frame(now: timeline.date, bounds: bounds)
                Canvas { context, _ in
                    for layer in layers {
                        context.fill(layer.path, with: .color(layer.colour))
                    }
                }
            }
        }
        .ignoresSafeArea()
        .allowsHitTesting(false)
        .accessibilityHidden(true)
        .task(id: flight.id) {
            // the message has a moment to show up; with nowhere to land, the pixels just go
            let patience = Date().addingTimeInterval(0.7)
            while plan.took == nil, Date() < patience, !Task.isCancelled {
                try? await Task.sleep(for: .milliseconds(16))
            }
            if let took = plan.took {
                let leaves = max(took, flight.started.addingTimeInterval(TextFlight.stand))
                let left = leaves.addingTimeInterval(TextFlight.duration).timeIntervalSinceNow
                if left > 0 { try? await Task.sleep(for: .milliseconds(Int((left * 1000).rounded(.up)))) }
            }
            chat.endSentFlight(flight.id)
        }
    }

    /// One colour's pixels of a frame.
    private struct Layer {
        var path: Path
        var colour: Color
    }

    /// Where every pixel is at `now`, sorted by colour (the text's own, to warm, and back).
    private func frame(now: Date, bounds: CGRect) -> [Layer] {
        if !plan.read {
            plan.read = true
            // larger pixels for a long message, so there are never too many in the air
            var size = 2
            var cells = textCells(flight.text, width: flight.from.width, cell: size)
            if cells.count > TextFlight.most {
                size = 3
                cells = textCells(flight.text, width: flight.from.width, cell: size)
            }
            // only what stood in the box: a text taller than the composer scrolls inside it
            let visible = cells.filter { $0.y + Double(size) <= Double(flight.from.height) + 2 }
            plan.cell = size
            plan.from = TextFlight.thin(visible).map {
                FlightCell(x: $0.x + Double(flight.from.minX), y: $0.y + Double(flight.from.minY))
            }
        }
        // the new message has been laid out: read its words the same way
        if plan.to.isEmpty, let landing = chat.sentRect, landing.width > 1 {
            plan.to = textCells(flight.text, width: landing.width, cell: plan.cell)
            if !plan.to.isEmpty { plan.took = now }
        }
        let count = plan.from.count
        guard count > 0 else { return [] }
        let leaves = max(plan.took ?? .distantFuture, flight.started.addingTimeInterval(TextFlight.stand))
        let progress = plan.to.isEmpty ? 0 : min(1, max(0, now.timeIntervalSince(leaves) / TextFlight.duration))
        let landing = chat.sentRect?.origin ?? .zero
        var paths = Array(repeating: Path(), count: flightColours.count)
        let side = CGFloat(plan.cell)
        for index in 0..<count {
            let from = plan.from[index]
            var at = from
            var warm = 0.0
            if let target = TextFlight.target(of: index, sources: count, targets: plan.to.count) {
                let travelled = TextFlight.travel(progress: progress, index: index, count: count)
                let to = plan.to[target]
                at = TextFlight.point(
                    from: from, to: FlightCell(x: to.x + Double(landing.x), y: to.y + Double(landing.y)),
                    travel: travelled, index: index)
                warm = TextFlight.warmth(travel: travelled)
            }
            let colour = min(flightColours.count - 1, Int(warm * Double(flightColours.count - 1) + 0.5))
            paths[colour].addRect(
                CGRect(
                    x: (CGFloat(at.x) - bounds.minX).rounded(), y: (CGFloat(at.y) - bounds.minY).rounded(),
                    width: side, height: side))
        }
        var layers: [Layer] = []
        for (index, path) in paths.enumerated() where !path.isEmpty {
            layers.append(Layer(path: path, colour: flightColours[index]))
        }
        return layers
    }
}

/// What a flight has worked out so far. Not observed: the overlay reads it once a frame.
@MainActor
private final class FlightPlan {
    /// The typed text has been read into pixels.
    var read = false
    /// A pixel's side, in points.
    var cell = 2
    /// Where each pixel starts (global).
    var from: [FlightCell] = []
    /// Where the pixels land, from the top left of the message's text.
    var to: [FlightCell] = []
    /// When the landing place was first known.
    var took: Date?
}

/// A pixel's colours on its way: the text's own, warmer, orange in the middle of the flight.
private let flightColours: [Color] = [
    Palette.text, Color(hex: 0xf0d3b5), Color(hex: 0xf1bd87), Color(hex: 0xf2a659), Palette.orange,
]

/// `text` as it is set in a chat (the body face) in a column `width` points wide, as lit cells
/// `cell` points square, in reading order, from the text's top left.
@MainActor
func textCells(_ text: String, width: CGFloat, cell: Int) -> [FlightCell] {
    let font = Typeface.bodyUI
    let string = NSAttributedString(string: text, attributes: [.font: font, .foregroundColor: UIColor.white])
    let options: NSStringDrawingOptions = [.usesLineFragmentOrigin, .usesFontLeading]
    let box = string.boundingRect(with: CGSize(width: width, height: 4000), options: options, context: nil)
    let columns = Int(width.rounded(.up))
    let rows = Int(box.height.rounded(.up))
    guard columns > 0, rows > 0, columns * rows < 4_000_000 else { return [] }
    // white on black in one grey byte a point: the byte is how much of the point is ink
    var coverage = [UInt8](repeating: 0, count: columns * rows)
    let drawn = coverage.withUnsafeMutableBytes { bytes -> Bool in
        guard
            let context = CGContext(
                data: bytes.baseAddress, width: columns, height: rows, bitsPerComponent: 8, bytesPerRow: columns,
                space: CGColorSpaceCreateDeviceGray(), bitmapInfo: CGImageAlphaInfo.none.rawValue)
        else { return false }
        // UIKit draws from the top left; the bitmap's first row is its top one
        context.translateBy(x: 0, y: CGFloat(rows))
        context.scaleBy(x: 1, y: -1)
        UIGraphicsPushContext(context)
        string.draw(with: CGRect(x: 0, y: 0, width: width, height: CGFloat(rows)), options: options, context: nil)
        UIGraphicsPopContext()
        return true
    }
    guard drawn else { return [] }
    return TextFlight.cells(
        coverage: coverage, width: columns, height: rows, cell: cell, lineHeight: Double(font.lineHeight))
}
