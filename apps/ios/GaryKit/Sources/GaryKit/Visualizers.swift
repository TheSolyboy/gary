import Foundation

// Voice mode's visualizers: three ways to draw the sound in Gary's pixel layer
// (docs/design/STYLE.md, "The voice visualizer"). A port of the desktop's
// apps/desktop/src/lib/visualizers.ts and the frame logic of its components/VoiceVisualizer.tsx,
// so the phone draws the same pictures. Each visualizer is a small function from time, the sound
// and the loop's state to a grid of cells; the app's VoiceVisualizerView draws the grid with the
// ordered dither in the theme's colours, so all three share one canvas.
//
// A cell has a `value` (0..1, how lit it is; the dither decides which cells of a soft edge show)
// and a `tone` that picks its colours: 0 is his voice (the text colour), 1 is Gary's (the accent),
// 2 is thinking (the deep glow). So who is talking reads at a glance, and each visualizer also
// gives the three states their own shape.
//
// Nothing pulses on a timer: what moves is the sound, or a slow drift. With motion reduced the
// time stands still, and the level still shows.

/// The visualizer's view of a sound: its level (eased, and as it is this instant) and its
/// spectrum, each 0..1.
public struct VoiceSound: Sendable, Equatable {
    public var level: Double
    public var instant: Double
    public var bands: [Double]

    public init(level: Double = 0, instant: Double = 0, bands: [Double] = [Double](repeating: 0, count: voiceBands)) {
        self.level = level
        self.instant = instant
        self.bands = bands
    }

    public static var silence: VoiceSound { VoiceSound() }

    /// The sound dying away (nothing new is heard): what voice mode draws between the two voices.
    public mutating func fade() {
        level *= 0.85
        instant = 0
        for index in bands.indices { bands[index] *= 0.85 }
    }
}

/// How many bands the spectrum has (log spaced over the voice's range).
public let voiceBands = 40

/// The three tones of a cell.
public enum VoiceTone {
    public static let ink = 0.0
    public static let accent = 1.0
    public static let ember = 2.0
}

/// A grid of cells, row by row.
public struct VoiceField: Sendable, Equatable {
    public let w: Int
    public let h: Int
    public var value: [Double]
    public var tone: [Double]

    public init(w: Int, h: Int) {
        self.w = w
        self.h = h
        value = [Double](repeating: 0, count: w * h)
        tone = [Double](repeating: 0, count: w * h)
    }
}

public struct VoiceMoment: Sendable {
    /// Seconds; stands still with motion reduced.
    public var t: Double
    /// Seconds since the last frame (0 when still).
    public var dt: Double
    public var sound: VoiceSound
    public var phase: VoicePhase
    public var still: Bool

    public init(t: Double, dt: Double, sound: VoiceSound, phase: VoicePhase, still: Bool) {
        self.t = t
        self.dt = dt
        self.sound = sound
        self.phase = phase
        self.still = still
    }
}

/// What a visualizer keeps between frames (the desktop's `memory` object, typed).
public struct VisualizerMemory: Sendable, Equatable {
    /// Ember: the eased radius.
    var radius: Double?
    /// Columns: each column's height.
    var heights: [Double] = []
    /// Trace: the strip, its tones, and the part of a cell it has moved.
    var strip: [Double] = []
    var tones: [Double] = []
    var carry: Double = 0

    public init() {}
}

/// Which picture a phase gets: his (listening), Gary's (speaking), or thinking.
public enum VoiceSide: Sendable, Equatable {
    case his, gary, thinking
}

public func voiceSide(_ phase: VoicePhase) -> VoiceSide {
    switch phase {
    case .listening, .hearing, .opening: .his
    case .speaking: .gary
    default: .thinking
    }
}

/// A band of the spectrum at a place 0..1, read between bands.
func bandAt(_ bands: [Double], _ at: Double) -> Double {
    guard !bands.isEmpty else { return 0 }
    let x = max(0, min(1, at)) * Double(bands.count - 1)
    let i = Int(x.rounded(.down))
    let f = x - Double(i)
    let next = bands[min(bands.count - 1, i + 1)]
    return bands[i] * (1 - f) + next * f
}

/// Smooth noise in 0..1 (value noise), for the slow drift. The same numbers as the desktop's.
public func voiceNoise(_ x: Double, _ y: Double) -> Double {
    let xi = Int(x.rounded(.down))
    let yi = Int(y.rounded(.down))
    let xf = x - Double(xi)
    let yf = y - Double(yi)
    let u = xf * xf * (3 - 2 * xf)
    let v = yf * yf * (3 - 2 * yf)
    let a = noiseCell(xi, yi)
    let b = noiseCell(xi + 1, yi)
    let c = noiseCell(xi, yi + 1)
    let d = noiseCell(xi + 1, yi + 1)
    return a + (b - a) * u + (c - a) * v + (a - b - c + d) * u * v
}

/// The desktop's `rand`: Math.imul on 32-bit integers, here with wrapping Int32 arithmetic.
func noiseCell(_ x: Int, _ y: Int) -> Double {
    let xx = Int32(truncatingIfNeeded: x)
    let yy = Int32(truncatingIfNeeded: y)
    var h = xx &* 374_761_393 &+ yy &* 668_265_263
    h = (h ^ Int32(bitPattern: UInt32(bitPattern: h) >> 13)) &* 1_274_126_177
    let out = UInt32(bitPattern: h ^ Int32(bitPattern: UInt32(bitPattern: h) >> 16))
    return Double(out) / 4_294_967_295
}

private func clamp01(_ v: Double) -> Double { v < 0 ? 0 : v > 1 ? 1 : v }

// --- 1. Ember: one round light ------------------------------------------------------------------

/// A round light in the middle. Listening it is a ring in his colour that his voice pushes out and
/// thickens, its edge bent by the spectrum; quiet, a thin ring that drifts a little. Speaking it is
/// a solid orb in Gary's colour that swells with his voice. Thinking it falls apart into a few dim
/// embers circling slowly.
public func drawEmber(_ field: inout VoiceField, _ m: VoiceMoment, _ memory: inout VisualizerMemory) {
    let w = field.w
    let h = field.h
    let side = voiceSide(m.phase)
    let level = m.sound.level
    // the radius follows the level, eased so it swells and settles with the voice
    let target: Double
    switch side {
    case .thinking: target = 0.5
    case .his: target = 0.42 + level * 0.42
    case .gary: target = 0.34 + level * 0.46
    }
    let r0 = memory.radius ?? target
    let r = m.dt != 0 ? r0 + (target - r0) * min(1, m.dt * 10) : target
    memory.radius = r
    let cx = Double(w - 1) / 2
    let cy = Double(h - 1) / 2
    // round on screen: cells are square, the field is wide; 1 is half the field's height
    let scale = Double(h) / 2
    // thinking: where the embers are this frame
    let spin = m.t * 0.3
    var embers: [(Double, Double)] = []
    if side == .thinking {
        for k in 0..<6 {
            let kd = Double(k)
            let a = spin + (kd * Double.pi * 2) / 6 + 0.35 * sin(m.t * 0.17 + kd * 1.7)
            let orbit = r * (0.9 + 0.12 * sin(m.t * 0.13 + kd))
            embers.append((cos(a) * orbit, sin(a) * orbit))
        }
    }
    for y in 0..<h {
        for x in 0..<w {
            let dx = (Double(x) - cx) / scale
            let dy = (Double(y) - cy) / scale
            let d = (dx * dx + dy * dy).squareRoot()
            var v = 0.0
            var t = VoiceTone.ink
            if d < 1.25 {
                // mirrored both ways: the low notes push the sides out, the high ones the top and bottom
                let along = abs(atan2(dy, abs(dx))) / (Double.pi / 2)
                let drift = m.still ? 0.5 : voiceNoise(along * 4 + m.t * 0.12, m.t * 0.08 + (dx < 0 ? 5 : 0))
                switch side {
                case .his:
                    // a ring his voice pushes out and thickens, its edge bent by his spectrum
                    let edge = r * 0.82 + bandAt(m.sound.bands, along) * 0.2 + (drift - 0.5) * 0.06
                    let width = 0.06 + level * 0.11
                    let q = (d - edge) / width
                    v = exp(-(q * q)) * (0.62 + level * 0.5)
                    if d < edge {
                        let inside = d / edge
                        v = max(v, 0.5 * level * inside * inside * inside)
                    }
                case .gary:
                    // a full orb, bright in the middle, its edge bent by Gary's spectrum, a halo around
                    let edge = r * 0.8 + bandAt(m.sound.bands, along) * 0.26 + (drift - 0.5) * 0.05
                    let core = clamp01((edge - d) / (edge * 0.75)).squareRoot()
                    let q = (d - edge) / (0.07 + level * 0.1)
                    let halo = exp(-(q * q)) * 0.42
                    v = max(core * (0.78 + level * 0.3), halo)
                    t = VoiceTone.accent
                case .thinking:
                    // thinking: the light gone out of the middle, a few embers drifting round it
                    t = VoiceTone.ember
                    for (ex, ey) in embers {
                        let q2 = (dx - ex) * (dx - ex) + (dy - ey) * (dy - ey)
                        if q2 < 0.09 { v = max(v, exp(-q2 / 0.0121) * 0.62) }
                    }
                }
            }
            let i = y * w + x
            field.value[i] = clamp01(v)
            field.tone[i] = t
        }
    }
}

// --- 2. Columns: the spectrum as a row of bars --------------------------------------------------

/// A row of pixel columns, mirrored up and down from the middle line, one per part of the spectrum
/// (low notes in the middle, high ones at the edges). Listening they are his colour; speaking
/// Gary's, and taller. Quiet, a dotted line that wanders slightly. Thinking, the line alone in the
/// deep glow, with a slow ripple running along it.
public func drawColumns(_ field: inout VoiceField, _ m: VoiceMoment, _ memory: inout VisualizerMemory) {
    let w = field.w
    let h = field.h
    let side = voiceSide(m.phase)
    let mid = Double(h - 1) / 2
    let span = 4  // cells per column: three lit, one gap
    let count = (w + 1) / span
    let left = (w + 1 - count * span) / 2
    if memory.heights.count != count { memory.heights = [Double](repeating: 0, count: count) }
    for i in field.value.indices { field.value[i] = 0 }
    let t = side == .his ? VoiceTone.ink : side == .gary ? VoiceTone.accent : VoiceTone.ember
    for c in 0..<count {
        // the low notes in the middle, the high ones out at both edges
        let half = Double(count - 1) / 2
        let from = half > 0 ? abs(Double(c) - half) / half : 0
        let band = bandAt(m.sound.bands, from * 0.85)
        let quiet = m.still ? 0.5 : voiceNoise(Double(c) * 0.3 + m.t * 0.25, 7)
        var target: Double
        if side == .thinking {
            // a low line with a slow swell drifting along it
            let swell = m.still ? 0.5 : voiceNoise(Double(c) * 0.08 - m.t * 0.35, 3)
            target = 0.05 + 0.07 * swell * swell
        } else {
            let shape = 1 - from * 0.35  // taller towards the middle
            target = 0.05 + quiet * 0.035 + min(0.92, band * shape * (0.45 + m.sound.level * 0.8))
        }
        // up at once, down smoothly
        let before = memory.heights[c]
        if m.dt != 0 {
            memory.heights[c] = target > before ? target : before + (target - before) * min(1, m.dt * 8)
        } else {
            memory.heights[c] = target
        }
        let reach = memory.heights[c] * (mid + 1)
        for y in 0..<h {
            let off = abs(Double(y) - mid)
            let tip = reach - off
            if tip <= 0 { continue }
            // solid inside, the last cell dithers away; brighter towards the middle line
            let v = min(1, tip) * (0.55 + 0.45 * (1 - off / (mid + 1)))
            for k in 0..<(span - 1) {
                let x = left + c * span + k
                if x >= w { continue }
                field.value[y * w + x] = v
                field.tone[y * w + x] = t
            }
        }
    }
}

// --- 3. Trace: the conversation as a strip ------------------------------------------------------

/// A strip of sound over time, like a voice print: each moment is a column of its spectrum (low
/// notes in the middle, mirrored). His voice comes in from the right edge and Gary's from the left,
/// the way their messages sit in the chat, and slides across as it is said, so a conversation
/// leaves its print. Each moment is as tall as it was loud. Thinking, the strip stops and dims.
/// With motion reduced it shows only the moment, still, in the middle.
public func drawTrace(_ field: inout VoiceField, _ m: VoiceMoment, _ memory: inout VisualizerMemory) {
    let w = field.w
    let h = field.h
    let side = voiceSide(m.phase)
    let mid = Double(h - 1) / 2
    if memory.strip.count != w * h {
        memory.strip = [Double](repeating: 0, count: w * h)
        memory.tones = [Double](repeating: 0, count: w * h)
        memory.carry = 0
    }
    // one moment: as tall as it is loud, its spectrum the texture inside (low notes in the middle)
    let reachOf = { (gain: Double) -> Double in min(1, m.sound.instant * 1.15) * gain }
    func column(_ into: inout [Double], _ intoTone: inout [Double], _ x: Int, _ t: Double, _ gain: Double) {
        let reach = reachOf(gain)
        for y in 0..<h {
            let off = abs(Double(y) - mid) / (mid + 0.5)
            let body = clamp01((reach - off) / 0.18)
            let b = bandAt(m.sound.bands, off * 0.8)
            into[y * w + x] = body * (0.45 + 0.6 * b)
            intoTone[y * w + x] = t
        }
    }
    if m.still {
        for i in field.value.indices { field.value[i] = 0 }
        let t = side == .his ? VoiceTone.ink : side == .gary ? VoiceTone.accent : VoiceTone.ember
        let cx = w / 2
        for x in (cx - 8)...(cx + 8) where x >= 0 && x < w {
            column(&field.value, &field.tone, x, t, 1 - Double(abs(x - cx)) / 10)
        }
        return
    }
    // slide: about 28 cells a second, in whole cells
    let speed = side == .thinking ? 0.0 : 28.0
    var carry = memory.carry + m.dt * speed
    let steps = min(w, Int(carry.rounded(.down)))
    carry -= Double(steps)
    memory.carry = carry
    let fromRight = side == .his
    if steps > 0 {
        for _ in 0..<steps {
            for y in 0..<h {
                let row = y * w
                if fromRight {
                    for x in 0..<(w - 1) {
                        memory.strip[row + x] = memory.strip[row + x + 1]
                        memory.tones[row + x] = memory.tones[row + x + 1]
                    }
                } else {
                    for x in stride(from: w - 1, to: 0, by: -1) {
                        memory.strip[row + x] = memory.strip[row + x - 1]
                        memory.tones[row + x] = memory.tones[row + x - 1]
                    }
                }
            }
            column(&memory.strip, &memory.tones, fromRight ? w - 1 : 0, side == .his ? VoiceTone.ink : VoiceTone.accent, 1)
        }
    }
    // it fades with age; thinking stops it, and it dims faster
    let fade = side == .thinking ? exp(-m.dt * 0.9) : exp(-m.dt * 0.12)
    for i in memory.strip.indices { memory.strip[i] *= fade }
    let quietTone = side == .thinking ? VoiceTone.ember : side == .gary ? VoiceTone.accent : VoiceTone.ink
    for y in 0..<h {
        let off = abs(Double(y) - mid) / (mid + 0.5)
        for x in 0..<w {
            let i = y * w + x
            // the middle line is always there, faintly: quiet is calm, not dead
            let line =
                off < 0.05
                ? (side == .thinking ? 0.3 : 0.22) * (0.75 + 0.25 * voiceNoise(Double(x) * 0.15 + m.t * 0.3, 3)) : 0
            let v = memory.strip[i]
            field.value[i] = max(v, line)
            field.tone[i] = v > line ? memory.tones[i] : quietTone
        }
    }
}

// --- the three, by name -------------------------------------------------------------------------

public enum VisualizerKind: String, Sendable, CaseIterable, Identifiable {
    case ember, columns, trace

    public var id: String { rawValue }

    public var label: String {
        switch self {
        case .ember: "Ember"
        case .columns: "Columns"
        case .trace: "Trace"
        }
    }

    public var about: String {
        switch self {
        case .ember: "One round light: a ring for your voice, a full orb for Gary's."
        case .columns: "The voice's spectrum as a row of pixel bars."
        case .trace: "A strip of the conversation: you from the right, Gary from the left."
        }
    }

    /// The stored choice, or Ember (the default) for anything else.
    public static func of(_ raw: String?) -> VisualizerKind {
        raw.flatMap(VisualizerKind.init(rawValue:)) ?? .ember
    }

    public func draw(_ field: inout VoiceField, _ moment: VoiceMoment, _ memory: inout VisualizerMemory) {
        switch self {
        case .ember: drawEmber(&field, moment, &memory)
        case .columns: drawColumns(&field, moment, &memory)
        case .trace: drawTrace(&field, moment, &memory)
        }
    }
}

// --- painting -----------------------------------------------------------------------------------

/// Three ramps, dim to bright, for the three tones: his (text), Gary's (accent), thinking.
public func voiceToneRamps(_ colours: [String: RGB]) -> [[RGB]] {
    func c(_ token: String) -> RGB { colours[token] ?? RGB(239, 233, 227) }
    return [
        [c("dim"), c("mut"), c("txt")],
        [c("glow"), c("o"), c("o2")],
        [c("ramp1"), c("ramp2"), c("glow")],
    ]
}

/// A colour with fractional parts, while mixing.
struct MixedColour: Equatable {
    var r: Double
    var g: Double
    var b: Double

    init(_ c: RGB) {
        r = Double(c.r)
        g = Double(c.g)
        b = Double(c.b)
    }

    init(r: Double, g: Double, b: Double) {
        self.r = r
        self.g = g
        self.b = b
    }

    func mix(_ other: MixedColour, _ f: Double) -> MixedColour {
        MixedColour(r: r + (other.r - r) * f, g: g + (other.g - g) * f, b: b + (other.b - b) * f)
    }
}

/// The colour of a cell: along its tone's ramp by how lit it is, between tones by its tone.
func voiceCellColour(_ ramps: [[MixedColour]], tone: Double, value: Double) -> MixedColour {
    func at(_ ramp: [MixedColour]) -> MixedColour {
        let x = min(1, value * 1.1) * Double(ramp.count - 1)
        let i = min(ramp.count - 2, Int(x.rounded(.down)))
        return ramp[i].mix(ramp[i + 1], x - Double(i))
    }
    let lo = max(0, min(ramps.count - 2, Int(tone.rounded(.down))))
    let f = min(1, tone - Double(lo))
    return f <= 0.001 ? at(ramps[lo]) : at(ramps[lo]).mix(at(ramps[lo + 1]), f)
}

/// The field as RGBA bytes, one pixel a cell, the colour premultiplied by its alpha (what a
/// CGImage with premultipliedLast wants): each cell lit through its Bayer threshold (a soft edge
/// dithers away), `before` crossfaded in while `blend` < 1. `strength` scales the alpha.
public func paintVoiceField(
    _ field: VoiceField, into data: inout [UInt8], ramps: [[RGB]], strength: Double = 1,
    before: VoiceField? = nil, blend: Double = 1
) {
    let w = field.w
    let h = field.h
    if data.count != w * h * 4 { data = [UInt8](repeating: 0, count: w * h * 4) }
    let mixed = ramps.map { $0.map(MixedColour.init) }
    let k = blend * blend * (3 - 2 * blend)
    for y in 0..<h {
        for x in 0..<w {
            let i = y * w + x
            var v = field.value[i]
            var tn = field.tone[i]
            if let before, blend < 1 {
                let a = before.value[i] * (1 - k)
                let b = v * k
                v = a + b
                tn = v > 1e-4 ? (before.tone[i] * a + tn * b) / v : tn
            }
            let o = i * 4
            // thresholds scaled so a cell at 1 is always fully lit
            let lit = v > 0.01 ? ditherFade(v, Dither.threshold(x, y) * 0.84, soft: 0.16) : 0
            if lit <= 0 {
                data[o] = 0
                data[o + 1] = 0
                data[o + 2] = 0
                data[o + 3] = 0
                continue
            }
            let c = voiceCellColour(mixed, tone: tn, value: v)
            let alpha = max(0, min(1, lit * strength))
            data[o] = UInt8(max(0, min(255, (c.r * alpha).rounded())))
            data[o + 1] = UInt8(max(0, min(255, (c.g * alpha).rounded())))
            data[o + 2] = UInt8(max(0, min(255, (c.b * alpha).rounded())))
            data[o + 3] = UInt8(max(0, min(255, (255 * alpha).rounded())))
        }
    }
}

/// A theme with pixels.glow 0 still shows the voice, a little less bright.
public func voiceStrength(glow: Double) -> Double {
    0.75 + 0.25 * min(1, max(0, glow))
}

// --- frames -------------------------------------------------------------------------------------

/// One visualizer, frame after frame (the desktop's VoiceVisualizer.tsx without the canvas): the
/// field sized to the view, a change of state crossfaded over a quarter of a second, and the time
/// standing still with motion reduced. The app hands it the size in cells, the sound and the phase
/// each frame and draws the bytes it gives back.
public struct VisualizerFrames: Sendable {
    public static let crossfade = 0.25

    public private(set) var kind: VisualizerKind
    public private(set) var field = VoiceField(w: 0, h: 0)
    private var before = VoiceField(w: 0, h: 0)
    private var memory = VisualizerMemory()
    private var memoryBefore = VisualizerMemory()
    private var shown: VoicePhase?
    private var from: VoicePhase = .off
    private var blend = 1.0
    /// Seconds of drift; starts at 2 like the desktop's.
    public private(set) var t = 2.0
    /// The picture, RGBA premultiplied, `field.w` x `field.h`.
    public private(set) var pixels: [UInt8] = []

    public init(kind: VisualizerKind) {
        self.kind = kind
    }

    /// Another visualizer chosen: it starts afresh.
    public mutating func choose(_ next: VisualizerKind) {
        guard next != kind else { return }
        kind = next
        memory = VisualizerMemory()
        memoryBefore = VisualizerMemory()
        blend = 1
    }

    /// Draw one frame of `w` x `h` cells. `dt`: seconds since the last frame (0 for a still one).
    /// `moving`: Motion is on (off, the time stands still and only the level moves it).
    public mutating func frame(
        w: Int, h: Int, dt: Double, sound: VoiceSound, phase: VoicePhase, moving: Bool, ramps: [[RGB]],
        strength: Double
    ) {
        let cw = max(8, w)
        let ch = max(8, h)
        if field.w != cw || field.h != ch {
            field = VoiceField(w: cw, h: ch)
            before = VoiceField(w: cw, h: ch)
        }
        let step = moving ? dt : 0
        if moving { t += step }
        if shown == nil { shown = phase }
        if phase != shown {
            from = shown ?? phase
            shown = phase
            blend = 0
            // the picture being left keeps its own copy of what it remembers
            memoryBefore = memory
        }
        let still = !moving
        kind.draw(&field, VoiceMoment(t: t, dt: step, sound: sound, phase: phase, still: still), &memory)
        if blend < 1 {
            blend = still ? 1 : min(1, blend + step / VisualizerFrames.crossfade)
            kind.draw(&before, VoiceMoment(t: t, dt: step, sound: sound, phase: from, still: still), &memoryBefore)
        }
        paintVoiceField(
            field, into: &pixels, ramps: ramps, strength: strength, before: blend < 1 ? before : nil, blend: blend)
    }
}

/// A voice that is not there, for a picture (the simulator has no microphone, and Settings shows
/// the chosen visualizer moving): phrases with breaths between them, the low notes louder.
public func voiceDemoSound(at time: Double) -> VoiceSound {
    let level = voiceDemoLevel(at: time)
    var sound = VoiceSound(level: level, instant: level)
    for band in 0..<voiceBands {
        let tilt = max(0, 1 - Double(band) / 28)
        sound.bands[band] = level * tilt * (0.6 + 0.4 * sin(time * 3 + Double(band)))
    }
    return sound
}
