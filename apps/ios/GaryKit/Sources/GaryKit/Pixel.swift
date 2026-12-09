import Foundation

// The pixel layer's maths (docs/design/STYLE.md, "The pixel layer"; the same as the website's
// static/dither.js in the gary-site repo): ordered dither, the glow field behind cards, the
// rolling edge, the sweep across a button and the hold that approves. Nothing here draws; the
// views in the app do.

/// Ordered dither on the 4 x 4 Bayer matrix.
public enum Dither {
    /// The matrix as thresholds between 0 and 1: (value + 0.5) / 16.
    public static let bayer: [Double] = [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5]
        .map { (Double($0) + 0.5) / 16 }

    /// The threshold of the cell at (x, y); the matrix repeats every 4 cells.
    public static func threshold(_ x: Int, _ y: Int) -> Double {
        bayer[(y & 3) * 4 + (x & 3)]
    }

    /// A number between 0 and 1 for a cell and a seed, the same every time: the flicker.
    public static func hash(_ x: Int, _ y: Int, _ seed: Int) -> Double {
        var h =
            UInt32(truncatingIfNeeded: x) &* 374_761_393
            &+ UInt32(truncatingIfNeeded: y) &* 668_265_263
            &+ UInt32(truncatingIfNeeded: seed) &* 982_451_653
        h = (h ^ (h >> 13)) &* 1_274_126_177
        h ^= h >> 16
        return Double(h) / 4_294_967_295
    }
}

/// One soft light of a glow: its centre and radii in units of the field (0 to 1 each way).
public struct GlowBlob: Sendable, Equatable {
    public var x: Double
    public var y: Double
    public var radiusX: Double
    public var radiusY: Double
    public var strength: Double

    public init(x: Double, y: Double, radiusX: Double, radiusY: Double, strength: Double) {
        self.x = x
        self.y = y
        self.radiusX = radiusX
        self.radiusY = radiusY
        self.strength = strength
    }
}

/// The warm glow behind cards as a field of brightness: a few soft lights with a slow wave
/// travelling through them. A view turns it into pixels with `level`.
public struct GlowField: Sendable, Equatable {
    public var blobs: [GlowBlob]
    /// How bright the whole field is. Low behind text.
    public var gain: Double
    /// Shifts the wave, so two fields do not breathe together.
    public var seed: Double

    public init(blobs: [GlowBlob], gain: Double = 1, seed: Double = 0) {
        self.blobs = blobs
        self.gain = gain
        self.seed = seed
    }

    /// A phone screen: light from the top left, a little from the right, and the floor.
    public static let screen = GlowField(
        blobs: [
            GlowBlob(x: 0.1, y: 0.02, radiusX: 0.85, radiusY: 0.3, strength: 0.9),
            GlowBlob(x: 0.95, y: 0.2, radiusX: 0.5, radiusY: 0.2, strength: 0.35),
            GlowBlob(x: 0.7, y: 1.02, radiusX: 0.95, radiusY: 0.3, strength: 0.7),
        ], gain: 0.5)

    /// The side bar: one light at its top.
    public static let sidebar = GlowField(
        blobs: [GlowBlob(x: 0.1, y: 0.0, radiusX: 0.9, radiusY: 0.3, strength: 0.9)], gain: 0.42, seed: 1.7)

    /// The brightness at (u, v), both 0 to 1, before the wave: the lights' sum times the gain.
    public func strength(u: Double, v: Double) -> Double {
        var sum = 0.0
        for blob in blobs {
            let dx = (u - blob.x) / blob.radiusX
            let dy = (v - blob.y) / blob.radiusY
            let q = dx * dx + dy * dy
            if q < 1 { sum += blob.strength * (1 - q) * (1 - q) }
        }
        return gain * sum
    }

    /// Where the wave is at (u, v) when time is 0.
    public func phase(u: Double, v: Double) -> Double {
        seed + u * 9 - v * 5
    }

    /// The brightness at (u, v), both 0 to 1, at `time` seconds.
    public func value(u: Double, v: Double, time: Double) -> Double {
        strength(u: u, v: v) * (0.7 + 0.3 * sin(time * 0.9 + phase(u: u, v: v)))
    }

    /// The colour of the cell (x, y) in a grid of `columns` by `rows`, as an index into a ramp of
    /// `levels` colours from dark to light, or nil where the cell stays dark.
    public func level(
        x: Int, y: Int, columns: Int, rows: Int, time: Double, levels: Int = 4, flicker: Double = 0.16
    ) -> Int? {
        guard columns > 0, rows > 0, levels > 0 else { return nil }
        var light = self.value(u: Double(x) / Double(columns), v: Double(y) / Double(rows), time: time)
        if light <= 0.01 { return nil }
        light += (Dither.hash(x, y, Int(time * 7)) - 0.5) * flicker
        if light <= Dither.threshold(x, y) { return nil }
        return min(levels - 1, max(0, Int(light * Double(levels) * 0.9)))
    }
}

/// A rectangle the glow keeps out of (the chat's transcript), in the same units as the point.
public struct CalmArea: Sendable, Equatable {
    public var left: Double
    public var top: Double
    public var right: Double
    public var bottom: Double

    public init(left: Double, top: Double, right: Double, bottom: Double) {
        self.left = left
        self.top = top
        self.right = right
        self.bottom = bottom
    }

    /// The area down to `floor` only (the top of what stands under it, the composer), or nil
    /// when nothing of it is left.
    public func cut(at floor: Double?) -> CalmArea? {
        var area = self
        if let floor { area.bottom = min(area.bottom, floor) }
        return area.right > area.left && area.bottom > area.top ? area : nil
    }
}

/// How much of the glow is left at (x, y): nothing inside a calm area, all of it `feather` away,
/// a smooth step in between. The dither turns that step into pixels thinning out. The same as
/// the desktop's `calmFactor` (apps/desktop/src/lib/pixel.ts).
public func calmFactor(x: Double, y: Double, calm: [CalmArea], feather: Double) -> Double {
    var factor = 1.0
    for area in calm {
        let dx = max(area.left - x, 0, x - area.right)
        let dy = max(area.top - y, 0, y - area.bottom)
        let far = (dx * dx + dy * dy).squareRoot()
        let d = feather > 0 ? min(1, far / feather) : (far > 0 ? 1 : 0)
        factor *= d * d * (3 - 2 * d)
    }
    return factor
}

/// A glow on a grid of a fixed size, worked out once: only the cells a light reaches, each with
/// its strength (the calm areas already taken out), its dither threshold and the sine and cosine
/// of its wave phase. A frame then
/// touches the lit cells only, with two multiplies each instead of a sine
/// (sin(a + p) = sin a cos p + cos a sin p), and gives the same pixels as `GlowField.level`.
public struct GlowGrid: Sendable, Equatable {
    public struct Cell: Sendable, Equatable {
        public let x: Int
        public let y: Int
        public let strength: Double
        public let sinPhase: Double
        public let cosPhase: Double
        public let threshold: Double
        /// The cell's own slow shimmer: the sine and cosine of where it starts.
        public let shimmerSin: Double
        public let shimmerCos: Double
    }

    /// How far a cell's own shimmer moves its light, each way.
    public static let shimmer = 0.07

    public let columns: Int
    public let rows: Int
    public let levels: Int
    public let flicker: Double
    public let cells: [Cell]

    /// `keep` is how much of the glow is left in cell (x, y), 0 to 1 (see `calmFactor`).
    public init(
        field: GlowField, columns: Int, rows: Int, levels: Int = 4, flicker: Double = 0.16,
        keep: ((Int, Int) -> Double)? = nil
    ) {
        self.columns = max(0, columns)
        self.rows = max(0, rows)
        self.levels = levels
        self.flicker = flicker
        var cells: [Cell] = []
        if columns > 0, rows > 0, levels > 0 {
            for y in 0..<rows {
                for x in 0..<columns {
                    let u = Double(x) / Double(columns)
                    let v = Double(y) / Double(rows)
                    var strength = field.strength(u: u, v: v)
                    if strength > 0.01, let keep { strength *= keep(x, y) }
                    let threshold = Dither.threshold(x, y)
                    // never lit: too dark even with the wave at its top and the flicker at its most
                    guard strength > 0.01, strength + abs(flicker) / 2 > threshold else { continue }
                    let phase = field.phase(u: u, v: v)
                    let own = Dither.hash(x, y, 0) * 2 * Double.pi
                    cells.append(
                        Cell(
                            x: x, y: y, strength: strength, sinPhase: sin(phase), cosPhase: cos(phase),
                            threshold: threshold, shimmerSin: sin(own), shimmerCos: cos(own)))
                }
            }
        }
        self.cells = cells
    }

    /// Calls `lit` with (x, y, level) for every cell that is lit at `time`; `still` leaves the
    /// flicker out (Reduce Motion).
    public func forEachLit(time: Double, still: Bool = false, _ lit: (Int, Int, Int) -> Void) {
        let angle = time * 0.9
        let sinTime = sin(angle)
        let cosTime = cos(angle)
        let frame = Int(time * 7)
        let jitter = still ? 0 : flicker
        for cell in cells {
            var light = cell.strength * (0.7 + 0.3 * (sinTime * cell.cosPhase + cosTime * cell.sinPhase))
            if light <= 0.01 { continue }
            if jitter != 0 { light += (Dither.hash(cell.x, cell.y, frame) - 0.5) * jitter }
            if light <= cell.threshold { continue }
            lit(cell.x, cell.y, min(levels - 1, max(0, Int(light * Double(levels) * 0.9))))
        }
    }

    /// The light of `cell` at `time`: the wave through its strength, plus its own shimmer.
    public func light(_ cell: Cell, time: Double) -> Double {
        let wave = time * 0.9
        let own = time * 1.3
        return cell.strength * (0.7 + 0.3 * (sin(wave) * cell.cosPhase + cos(wave) * cell.sinPhase))
            + GlowGrid.shimmer * (sin(own) * cell.shimmerCos + cos(own) * cell.shimmerSin)
    }

    /// The glow at `time` as a picture, one pixel per cell: `columns` x `rows` pixels of red,
    /// green, blue and alpha (premultiplied), row by row. This is the smooth glow: a cell fades
    /// in over its dither threshold instead of popping (`ditherFade`), shimmers slowly on its
    /// own, and takes its colour from anywhere along `ramp` (dark to light). The same maths as
    /// the desktop's `paintGlow` (apps/desktop/src/lib/pixel.ts).
    public func pixels(time: Double, ramp: [GlowColour]) -> [UInt8] {
        var out = [UInt8](repeating: 0, count: columns * rows * 4)
        guard !ramp.isEmpty else { return out }
        let wave = time * 0.9
        let own = time * 1.3
        let sinWave = sin(wave)
        let cosWave = cos(wave)
        let sinOwn = sin(own)
        let cosOwn = cos(own)
        let last = ramp.count - 1
        let width = columns
        out.withUnsafeMutableBufferPointer { buffer in
            for cell in cells {
                let value =
                    cell.strength * (0.7 + 0.3 * (sinWave * cell.cosPhase + cosWave * cell.sinPhase))
                    + GlowGrid.shimmer * (sinOwn * cell.shimmerCos + cosOwn * cell.shimmerSin)
                let fade = ditherFade(value, cell.threshold)
                if fade <= 0 { continue }
                let at = min(Double(last), max(0, value * Double(ramp.count) * 0.9))
                let low = Int(at)
                let high = min(last, low + 1)
                let mix = at - Double(low)
                let from = ramp[low]
                let to = ramp[high]
                let alpha = (from.alpha + (to.alpha - from.alpha) * mix) * fade
                let offset = (cell.y * width + cell.x) * 4
                buffer[offset] = colourByte((from.red + (to.red - from.red) * mix) * alpha)
                buffer[offset + 1] = colourByte((from.green + (to.green - from.green) * mix) * alpha)
                buffer[offset + 2] = colourByte((from.blue + (to.blue - from.blue) * mix) * alpha)
                buffer[offset + 3] = colourByte(alpha)
            }
        }
        return out
    }
}

/// One colour of a ramp: red, green, blue and alpha, each 0 to 1 (not premultiplied).
public struct GlowColour: Sendable, Equatable {
    public var red: Double
    public var green: Double
    public var blue: Double
    public var alpha: Double

    public init(red: Double, green: Double, blue: Double, alpha: Double = 1) {
        self.red = red
        self.green = green
        self.blue = blue
        self.alpha = alpha
    }
}

/// How lit a dithered cell is, 0 to 1: nothing at or under its threshold, full from `soft` over
/// it, and a smooth step between. This is what makes pixels fade instead of pop.
public func ditherFade(_ value: Double, _ threshold: Double, soft: Double = 0.12) -> Double {
    guard soft > 0 else { return value > threshold ? 1 : 0 }
    let k = (value - threshold) / soft
    if k <= 0 { return 0 }
    if k >= 1 { return 1 }
    return k * k * (3 - 2 * k)
}

/// 0 to 1 as a byte.
func colourByte(_ value: Double) -> UInt8 {
    UInt8(max(0, min(255, (value * 255).rounded())))
}

/// Where one surface dissolves into the next: 1 on the surface's own side, falling to 0 across
/// the strip, the boundary rolling like a wave. `along` and `across` are 0 to 1.
public func edgeValue(along: Double, across: Double, time: Double) -> Double {
    let line = 0.5 + 0.2 * sin(along * 6.5 + time * 0.7) + 0.1 * sin(along * 15 - time * 1.1)
    return max(0, min(1.2, (line - across) * 2.6 + 0.5))
}

/// Whether the cell (x, y) of a button `columns` cells wide is lit while a sweep is `progress`
/// (0 to 1) of its way across: a band of dithered pixels, densest at its head.
public func sweepLit(x: Int, y: Int, columns: Int, progress: Double) -> Bool {
    let width = Double(columns)
    let band = max(12, width * 0.4)
    let head = -band + progress * (width + band * 2)
    let k = 1 - abs(Double(x) - head) / band
    return k > Dither.threshold(x, y) + 0.05
}

/// The hold that approves: how full the bar is at a moment, as a function of when the press began
/// or ended. Pressing fills it in `fill` seconds from where it stood; letting go drains it at the
/// `drain` rate (a full bar in `drain` seconds); full while pressed means approved.
public struct HoldProgress: Sendable, Equatable {
    public var fill: Double
    public var drain: Double
    public private(set) var pressing = false
    public private(set) var completed = false
    private var anchor = 0.0
    private var anchorTime = 0.0
    private var moving = false

    public init(fill: Double = 1.2, drain: Double = 0.38) {
        self.fill = fill
        self.drain = drain
    }

    /// 0 (empty) to 1 (full) at `time`, in seconds on any clock the presses use too.
    public func value(at time: Double) -> Double {
        if completed { return 1 }
        guard moving else { return anchor }
        let elapsed = max(0, time - anchorTime)
        if pressing {
            guard fill > 0 else { return 1 }
            return min(1, anchor + (1 - anchor) * elapsed / fill)
        }
        guard drain > 0 else { return 0 }
        return max(0, anchor - elapsed / drain)
    }

    public mutating func press(at time: Double) {
        guard !completed else { return }
        anchor = value(at: time)
        anchorTime = time
        pressing = true
        moving = true
    }

    public mutating func release(at time: Double) {
        guard !completed, pressing else { return }
        anchor = value(at: time)
        anchorTime = time
        pressing = false
        moving = true
    }

    /// The hold was kept to the end (or approved through VoiceOver): the bar stays full.
    public mutating func complete() {
        completed = true
        pressing = false
        moving = false
        anchor = 1
    }

    /// Back to empty and still.
    public mutating func reset() {
        completed = false
        pressing = false
        moving = false
        anchor = 0
        anchorTime = 0
    }

    /// How a segment of the bar is drawn at `progress`: 0 empty, 1 a coarse checker, 2 a fine
    /// checker, 3 solid. Each segment passes through all three as the bar reaches it.
    public static func level(progress: Double, segment: Int, of segments: Int) -> Int {
        guard segments > 0 else { return 0 }
        let filled = min(max(progress, 0), 1) * Double(segments)
        let start = Double(segment)
        if filled >= start + 1 { return 3 }
        if filled > start + 0.66 { return 2 }
        if filled > start + 0.33 { return 1 }
        return 0
    }
}
