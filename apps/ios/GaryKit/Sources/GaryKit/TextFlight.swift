import Foundation

// The text flight (docs/design/STYLE.md, "The pixel layer"): Send in a chat turns what was typed
// into pixels where it stands, and the pixels fly up and settle as the words of the new message.
// This is the maths, the same as the desktop's lib/textFlight.ts; the view that draws it is the
// app's TextFlightOverlay.

/// A lit cell of a picture of text: its top left corner, in points.
public struct FlightCell: Sendable, Equatable {
    public var x: Double
    public var y: Double

    public init(x: Double, y: Double) {
        self.x = x
        self.y = y
    }
}

public enum TextFlight {
    /// How long the pixels are in the air, first to leave until last to land, in seconds.
    public static let duration = 0.68
    /// The text stands as pixels this long before the first one leaves.
    public static let stand = 0.11
    /// How much of the flight goes to letting the pixels go one after another, in reading order.
    public static let spread = 0.34
    /// On top of that, each pixel waits a little of its own, so a word is not a rigid block.
    public static let jitter = 0.08
    /// How far a pixel strays sideways in the middle of its way, in points.
    public static let scatter = 14.0
    /// No more pixels than this in the air.
    public static let most = 2600

    /// The lit cells of a picture of text: `coverage` is one byte a pixel (0 nothing, 255 ink),
    /// `width` by `height`, row by row from the top. A cell is `cell` pixels square and lit when
    /// a third of it is covered. They come in reading order: line by line (`lineHeight` pixels
    /// each), left to right.
    public static func cells(coverage: [UInt8], width: Int, height: Int, cell: Int, lineHeight: Double) -> [FlightCell] {
        guard width > 0, height > 0, cell > 0, coverage.count >= width * height else { return [] }
        let line = max(1, lineHeight)
        var found: [(line: Int, x: Int, y: Int)] = []
        var y = 0
        while y + cell <= height {
            var x = 0
            while x + cell <= width {
                var sum = 0
                for dy in 0..<cell {
                    let row = (y + dy) * width + x
                    for dx in 0..<cell { sum += Int(coverage[row + dx]) }
                }
                if sum > 85 * cell * cell {
                    found.append((Int((Double(y) + Double(cell) / 2) / line), x, y))
                }
                x += cell
            }
            y += cell
        }
        found.sort { a, b in
            if a.line != b.line { return a.line < b.line }
            if a.x != b.x { return a.x < b.x }
            return a.y < b.y
        }
        return found.map { FlightCell(x: Double($0.x), y: Double($0.y)) }
    }

    /// Which of `targets` cells the pixel `index` of `sources` flies to: the same place in the
    /// text. Nil when there is nothing to fly from or to.
    public static func target(of index: Int, sources: Int, targets: Int) -> Int? {
        guard sources > 0, targets > 0 else { return nil }
        return min(targets - 1, Int((Double(index) + 0.5) * Double(targets) / Double(sources)))
    }

    /// How far pixel `index` of `count` has come (0 at the typed text, 1 landed) when the whole
    /// flight is `progress` (0 to 1) through: they leave in reading order, each eased in and out.
    public static func travel(progress: Double, index: Int, count: Int) -> Double {
        let place = count > 1 ? Double(index) / Double(count - 1) : 0
        let wait = place * spread + Dither.hash(index, 7, 3) * jitter
        let k = (progress - wait) / (1 - spread - jitter)
        if k <= 0 { return 0 }
        if k >= 1 { return 1 }
        return k < 0.5 ? 4 * k * k * k : 1 - pow(-2 * k + 2, 3) / 2
    }

    /// Where a pixel is when it has come `travel` of its way: straight, but straying a little.
    public static func point(from: FlightCell, to: FlightCell, travel t: Double, index: Int) -> FlightCell {
        let bend = sin(Double.pi * t)
        let stray = bend * (Dither.hash(index, 11, 5) - 0.5) * 2 * scatter
        let lift = bend * (Dither.hash(index, 3, 9) - 0.5) * scatter * 0.5
        return FlightCell(x: from.x + (to.x - from.x) * t + stray, y: from.y + (to.y - from.y) * t + lift)
    }

    /// How orange a pixel is on its way: the text's own colour at both ends, warm in between.
    public static func warmth(travel t: Double) -> Double {
        sin(Double.pi * min(1, max(0, t)))
    }

    /// At most `most` of `cells`, evenly picked, still in order.
    public static func thin(_ cells: [FlightCell], most: Int = TextFlight.most) -> [FlightCell] {
        guard most > 0, cells.count > most else { return cells }
        return (0..<most).map { cells[$0 * cells.count / most] }
    }
}
