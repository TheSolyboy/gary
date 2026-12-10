import GaryKit
import SwiftUI

// The pixel layer (docs/design/STYLE.md, "The pixel layer"): clean app UI with pixel art as the
// accent. Glows are ordered-dither pixels that drift, counts and stats are dot-matrix, the
// approval is a hold with a pixel bar, and a band of pixels sweeps a button on success. Buttons,
// inputs and every outline keep their ordinary round corners. The maths is GaryKit's
// Pixel.swift, the same as the website's static/dither.js (the gary-site repo).

extension Typeface {
    /// Doto, the dot-matrix face: counts and stats only, never body text. A theme may pick its
    /// mono or its sans for them instead.
    static func dot(_ size: CGFloat, relativeTo style: Font.TextStyle = .body) -> Font {
        switch Look.shared.paint.theme.display {
        case "mono": mono(size, .medium, relativeTo: style)
        case "sans": sans(size, .bold, relativeTo: style)
        default: .custom("Doto-Black", size: size, relativeTo: style)
        }
    }
}

/// How many steps the glow's ramp has (GaryKit glowRamp: the theme's ramp, dark to light).
private let glowLevels = 4

/// A divider as a row of pixels: 3 on, 3 off.
struct PixelRule: View {
    var color: Color = Palette.line2

    var body: some View {
        let tint = color
        Canvas { context, size in
            var path = Path()
            var x: CGFloat = 0
            while x < size.width {
                path.addRect(CGRect(x: x, y: 0, width: 3, height: 1))
                x += 6
            }
            context.fill(path, with: .color(tint))
        }
        .frame(height: 1)
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }
}

/// The warm glow behind cards, drawn as ordered-dither pixels that slowly drift. Which cells a
/// light reaches is worked out once per size (GlowGrid). A frame, thirty a second (ten in Low
/// Power Mode), is one small picture with a pixel per cell, scaled up without smoothing; the
/// cells fade in and out instead of popping, so the drift reads as smooth. Still under Reduce
/// Motion, and it stops while it is off screen, `covered` by a sheet, or the app is not in front.
///
/// The glow keeps out of `calm` (the chat's transcript): around it the pixels thin out, so text
/// is never read on top of them. The same as the desktop's `data-calm`.
struct DitherGlow: View {
    var field: GlowField = .screen
    var cell: CGFloat = 4
    /// Something (a sheet) is over this glow: hold the frame.
    var covered = false
    /// What the glow keeps out of, in the screen's (global) coordinates.
    var calm: [CGRect] = []
    /// How far from a calm area the glow is back to full, in points. The desktop has 110 px
    /// around a transcript in a wide window; a phone has about that much above and under it.
    var feather: CGFloat = 72

    @Environment(\.garyMotion) private var motion
    @Environment(\.scenePhase) private var scenePhase
    @State private var onScreen = false
    @State private var grid: GlowGrid?
    @State private var pitch: CGFloat = 4
    @State private var frame: CGRect = .zero
    /// The calm areas the grid was made with, in the glow's own whole points.
    @State private var kept: [CalmArea] = []

    var body: some View {
        let lit = grid
        let step = pitch
        let moving = motion
        // the theme's ramp, read here so a new theme draws the next frame in its colours
        let ramp = Look.shared.paint.ramp
        let rate: Double = ProcessInfo.processInfo.isLowPowerModeEnabled ? 10 : 30
        Color.clear
            .overlay(alignment: .topLeading) {
                TimelineView(
                    .animation(
                        minimumInterval: 1.0 / rate, paused: !(motion && onScreen && !covered && scenePhase == .active))
                ) { timeline in
                    // an hour of drift, then the same hour again: the wave never needs a large number
                    let time =
                        moving ? timeline.date.timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy: 3600) : 0
                    if let lit, let picture = glowPicture(lit, time: time, ramp: ramp) {
                        Image(decorative: picture, scale: 1)
                            .interpolation(.none)
                            .resizable()
                            .frame(width: CGFloat(lit.columns) * step, height: CGFloat(lit.rows) * step)
                    }
                }
            }
            .clipped()
            // the gap between two dots, cut once (not per frame)
            .mask { DotMask(step: step) }
            .onGeometryChange(for: CGRect.self) { proxy in
                proxy.frame(in: .global)
            } action: { now in
                frame = now
                layOut(now, calm)
            }
            // a calm area came, went or moved (the keyboard): the grid is worked out again, also
            // under Reduce Motion, where the still picture is then drawn once more
            .onChange(of: calm) { _, now in
                layOut(frame, now)
            }
            .onAppear { onScreen = true }
            .onDisappear { onScreen = false }
            .allowsHitTesting(false)
            .accessibilityHidden(true)
    }

    /// The grid for this size and these calm areas. A large screen (an iPad) gets larger pixels,
    /// so it stays cheap.
    private func layOut(_ frame: CGRect, _ calm: [CGRect]) {
        let size = frame.size
        let next = size.width * size.height > 600_000 ? cell * 1.5 : cell
        let columns = Int((size.width / next).rounded(.up))
        let rows = Int((size.height / next).rounded(.up))
        guard columns > 0, rows > 0 else {
            grid = nil
            return
        }
        // in the glow's own points, whole ones: a screen sliding in moves both by the same
        let areas = calm.map { rect in
            CalmArea(
                left: Double((rect.minX - frame.minX).rounded()), top: Double((rect.minY - frame.minY).rounded()),
                right: Double((rect.maxX - frame.minX).rounded()), bottom: Double((rect.maxY - frame.minY).rounded()))
        }
        if let grid, grid.columns == columns, grid.rows == rows, pitch == next, areas == kept { return }
        pitch = next
        kept = areas
        let step = Double(next)
        let reach = Double(feather)
        var keep: ((Int, Int) -> Double)?
        if !areas.isEmpty {
            keep = { x, y in
                calmFactor(x: (Double(x) + 0.5) * step, y: (Double(y) + 0.5) * step, calm: areas, feather: reach)
            }
        }
        grid = GlowGrid(field: field, columns: columns, rows: rows, levels: glowLevels, keep: keep)
    }
}

/// The glow at `time` as an image with one pixel per cell.
private func glowPicture(_ grid: GlowGrid, time: Double, ramp: [GlowColour]) -> CGImage? {
    guard grid.columns > 0, grid.rows > 0 else { return nil }
    let pixels = grid.pixels(time: time, ramp: ramp)
    guard let provider = CGDataProvider(data: Data(pixels) as CFData) else { return nil }
    return CGImage(
        width: grid.columns, height: grid.rows, bitsPerComponent: 8, bitsPerPixel: 32,
        bytesPerRow: grid.columns * 4, space: CGColorSpace(name: CGColorSpace.sRGB) ?? CGColorSpaceCreateDeviceRGB(),
        bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.premultipliedLast.rawValue), provider: provider,
        decode: nil, shouldInterpolate: false, intent: .defaultIntent)
}

/// Everything but the gaps between cells `step` apart: what turns scaled-up pixels into dots.
private struct DotMask: View {
    let step: CGFloat

    var body: some View {
        let pitch = step
        Canvas { context, size in
            let gap = pitch * 0.2
            context.fill(Path(CGRect(origin: .zero, size: size)), with: .color(.black))
            var gaps = Path()
            var x = pitch - gap
            while x < size.width {
                gaps.addRect(CGRect(x: x, y: 0, width: gap, height: size.height))
                x += pitch
            }
            var y = pitch - gap
            while y < size.height {
                gaps.addRect(CGRect(x: 0, y: y, width: size.width, height: gap))
                y += pitch
            }
            context.blendMode = .destinationOut
            context.fill(gaps, with: .color(.black))
        }
    }
}

/// A surface's edge dissolving into what is beside it, in a rolling wave of pixels. Used
/// sparingly: the side bar's edge. `leading` is the surface's own side. Not `live`: it holds
/// its frame (the bar is closing and the edge has faded out).
struct DitherEdge: View {
    var color: Color = Palette.ground
    var cell: CGFloat = 4
    var live = true

    @Environment(\.garyMotion) private var motion
    @Environment(\.scenePhase) private var scenePhase
    @State private var onScreen = false

    var body: some View {
        let tint = color
        let pitch = cell
        let moving = motion
        TimelineView(
            .animation(minimumInterval: 1.0 / 5, paused: !(motion && live && onScreen && scenePhase == .active))
        ) { timeline in
            let time = moving ? timeline.date.timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy: 3600) : 0
            Canvas { context, size in
                let columns = Int((size.width / pitch).rounded(.up))
                let rows = Int((size.height / pitch).rounded(.up))
                guard columns > 0, rows > 0 else { return }
                var path = Path()
                for y in 0..<rows {
                    for x in 0..<columns {
                        let value = edgeValue(
                            along: Double(y) / Double(rows) * 3, across: Double(x) / Double(columns), time: time)
                        if value > Dither.threshold(x, y) {
                            path.addRect(CGRect(x: CGFloat(x) * pitch, y: CGFloat(y) * pitch, width: pitch, height: pitch))
                        }
                    }
                }
                context.fill(path, with: .color(tint))
            }
        }
        .onAppear { onScreen = true }
        .onDisappear { onScreen = false }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }
}

/// A short band of dithered pixels across a button when `trigger` changes: something worked.
/// Nothing under Reduce Motion.
struct PixelSweep: ViewModifier {
    let trigger: Int
    var color: Color
    var duration: Double = 0.52

    @Environment(\.garyMotion) private var motion
    @State private var started: Date?

    func body(content: Content) -> some View {
        content
            .overlay {
                if let started {
                    let tint = color
                    let length = duration
                    TimelineView(.animation) { timeline in
                        let progress = min(1, max(0, timeline.date.timeIntervalSince(started) / length))
                        Canvas { context, size in
                            let cell: CGFloat = 3
                            let columns = Int((size.width / cell).rounded(.up))
                            let rows = Int((size.height / cell).rounded(.up))
                            guard columns > 0, rows > 0 else { return }
                            var path = Path()
                            for y in 0..<rows {
                                for x in 0..<columns {
                                    if sweepLit(x: x, y: y, columns: columns, progress: progress) {
                                        path.addRect(
                                            CGRect(x: CGFloat(x) * cell, y: CGFloat(y) * cell, width: cell - 1, height: cell - 1))
                                    }
                                }
                            }
                            context.fill(path, with: .color(tint))
                        }
                    }
                    .allowsHitTesting(false)
                    .accessibilityHidden(true)
                }
            }
            .onChange(of: trigger) { _, _ in
                guard motion else { return }
                let now = Date()
                started = now
                Task { @MainActor in
                    try? await Task.sleep(for: .seconds(duration + 0.06))
                    if started == now { started = nil }
                }
            }
    }
}

extension View {
    /// A pixel sweep across this view each time `trigger` changes.
    func pixelSweep(trigger: Int, color: Color = Palette.orangeLight.opacity(0.4), duration: Double = 0.52) -> some View {
        modifier(PixelSweep(trigger: trigger, color: color, duration: duration))
    }

}

/// The segmented bar of the hold: each segment goes from empty through a coarse checker and a
/// fine checker to solid orange as the hold reaches it.
private struct HoldBar: View {
    let progress: Double
    /// The paint of the card it is on (nil: the app's).
    var paint: Paint? = nil

    var body: some View {
        let filled = progress
        let p = paint ?? Look.shared.paint
        let empty = p.hi.opacity(0.045)
        let lit = p.orange
        Canvas { context, size in
            let inset: CGFloat = 5
            let gap: CGFloat = 3
            let width = size.width - inset * 2
            let height = size.height - inset * 2
            guard width > 0, height > 0 else { return }
            let count = max(6, Int(width / 11))
            let segment = (width - gap * CGFloat(count - 1)) / CGFloat(count)
            var none = Path()
            var solid = Path()
            var dither = Path()
            for index in 0..<count {
                let x0 = inset + CGFloat(index) * (segment + gap)
                let box = CGRect(x: x0, y: inset, width: segment, height: height)
                switch HoldProgress.level(progress: filled, segment: index, of: count) {
                case 3:
                    solid.addRect(box)
                case 2:
                    checker(&dither, in: box, cell: 2)
                case 1:
                    checker(&dither, in: box, cell: 4)
                default:
                    none.addRect(box)
                }
            }
            context.fill(none, with: .color(empty))
            context.fill(dither, with: .color(lit))
            context.fill(solid, with: .color(lit))
        }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }
}

/// Every other cell of `box`, clipped to it.
private func checker(_ path: inout Path, in box: CGRect, cell: CGFloat) {
    let columns = Int((box.width / cell).rounded(.up))
    let rows = Int((box.height / cell).rounded(.up))
    guard columns > 0, rows > 0 else { return }
    for y in 0..<rows {
        for x in 0..<columns where (x + y) % 2 == 0 {
            let rect = CGRect(x: box.minX + CGFloat(x) * cell, y: box.minY + CGFloat(y) * cell, width: cell, height: cell)
            path.addRect(rect.intersection(box))
        }
    }
}

/// Approve by holding: the bar fills while the finger is down, empties when it lifts early, and
/// when the hold completes there is a success tap and a short sweep, and then the action runs.
/// Light ticks under the finger while it fills. A completed hold always sends: if the button
/// leaves the screen before the sweep is over, the action runs at once. With VoiceOver, Switch
/// Control or a keyboard it is a plain button named Approve: a timed hold is not something those
/// can do.
struct HoldToApprove: View {
    var seconds: Double = 1.2
    /// A bar drawn this full while nothing is pressed (0 to 1): a state for a screenshot.
    var shown: Double? = nil
    /// True when the hold was kept to the end (the action follows after the sweep); false when
    /// the button is ready again because the answer did not go through.
    var onHeld: ((Bool) -> Void)? = nil
    /// The paint of Gary's card it is on (CardPaint; nil: the app's).
    var paint: Paint? = nil
    /// Why the answer may not be taken now (GaryKit cardRefusal), asked as the hold starts and
    /// again as it completes; nil when it may.
    var refuse: (() -> String?)? = nil
    /// The hold was refused, and why.
    var onRefused: ((String) -> Void)? = nil
    let action: @MainActor () -> Void

    @Environment(\.garyMotion) private var motion
    /// As tall as a button, and taller with larger type; never under a 44 pt tap target.
    @ScaledMetric(relativeTo: .callout) private var height: CGFloat = 44
    @State private var hold = HoldProgress()
    @State private var animating = false
    /// Counts presses and releases, so an old timer never acts on a newer press.
    @State private var turn = 0
    @State private var ticks = 0
    @State private var done = 0
    /// This press was refused as it started: its end does not approve.
    @State private var blocked = false

    var body: some View {
        let p = paint ?? Look.shared.paint
        let shape = RoundedRectangle(cornerRadius: Corners.of(10))
        TimelineView(.animation(paused: !animating)) { timeline in
            ZStack {
                HoldBar(progress: max(shown ?? 0, hold.value(at: timeline.date.timeIntervalSinceReferenceDate)), paint: paint)
                Label(hold.completed ? "Approved" : "Hold to approve", systemImage: "checkmark")
                    .font(Typeface.sans(15, .semibold, relativeTo: .callout))
                    .lineLimit(1)
                    .minimumScaleFactor(0.7)
                    .foregroundStyle(hold.completed ? p.onButton : p.text)
                    .shadow(color: hold.completed ? .clear : p.shade.opacity(0.7), radius: 4, y: 1)
                    .padding(.horizontal, 12)
            }
        }
        .frame(maxWidth: .infinity)
        .frame(height: max(44, height))
        .background(shape.fill(p.hi.opacity(0.06)))
        .clipShape(shape)
        .overlay(shape.strokeBorder(hold.completed ? p.orange : p.tint.opacity(0.13), lineWidth: 1))
        .pixelSweep(trigger: done, color: p.done.opacity(0.6))
        .clipShape(shape)
        .contentShape(Rectangle())
        .onLongPressGesture(minimumDuration: seconds, maximumDistance: 44) {
            complete()
        } onPressingChanged: { pressing in
            if pressing { begin() } else { end() }
        }
        .sensoryFeedback(.impact(weight: .light, intensity: 0.6), trigger: ticks)
        .sensoryFeedback(.success, trigger: done)
        .task(id: done) {
            guard done > 0 else { return }
            // the sweep shows, then the answer goes. If the button leaves meanwhile this task is
            // cancelled, the sleep ends early and the answer goes at once: a completed hold
            // always sends, and never later than the button is there.
            try? await Task.sleep(for: .seconds(motion ? 0.45 : 0.15))
            action()
            // still here a moment later: the answer failed and the approval waits again
            try? await Task.sleep(for: .seconds(1.5))
            guard !Task.isCancelled else { return }
            hold.reset()
            onHeld?(false)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Approve")
        .accessibilityHint("Double tap to approve")
        .accessibilityAddTraits(.isButton)
        .accessibilityAction { complete() }
        .accessibilityIdentifier("approve")
    }

    private var now: Double { Date().timeIntervalSinceReferenceDate }

    private func begin() {
        guard !hold.completed else { return }
        blocked = false
        if let why = refuse?() {
            blocked = true
            onRefused?(why)
            return
        }
        hold.fill = seconds
        hold.press(at: now)
        animating = true
        turn += 1
        let mine = turn
        Task { @MainActor in
            // a light tick as the bar fills: five over the hold, not one per frame
            for _ in 0..<5 {
                try? await Task.sleep(for: .seconds(seconds / 6))
                guard turn == mine, hold.pressing, !hold.completed else { return }
                ticks += 1
            }
        }
    }

    private func end() {
        blocked = false
        guard !hold.completed, hold.pressing else { return }
        hold.release(at: now)
        turn += 1
        let mine = turn
        let drain = hold.drain
        Task { @MainActor in
            try? await Task.sleep(for: .seconds(drain + 0.05))
            guard turn == mine else { return }
            hold.reset()
            animating = false
        }
    }

    private func complete() {
        guard !hold.completed, !blocked else { return }
        // asked again as it completes: the card may have moved, or its ink changed, meanwhile
        if let why = refuse?() {
            hold.reset()
            turn += 1
            animating = false
            onRefused?(why)
            return
        }
        hold.complete()
        turn += 1
        animating = false
        done += 1
        onHeld?(true)
    }
}
