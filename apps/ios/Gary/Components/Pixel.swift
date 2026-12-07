import GaryKit
import SwiftUI

// The pixel layer (docs/design/STYLE.md, "The pixel layer"): clean app UI with pixel art as the
// accent. Glows are ordered-dither pixels that drift, counts and stats are dot-matrix, controls
// have stepped corners, the approval is a hold, and a band of pixels sweeps a button on success.
// The maths is GaryKit's Pixel.swift, the same as the website's static/dither.js (the gary-site
// repo).

extension Typeface {
    /// Doto, the dot-matrix face: counts and stats only, never body text.
    static func dot(_ size: CGFloat, relativeTo style: Font.TextStyle = .body) -> Font {
        .custom("Doto-Black", size: size, relativeTo: style)
    }
}

/// The glow's colours from dark to light: the warm palette as pixels.
private let glowRamp: [Color] = [
    Color(.sRGB, red: 120 / 255, green: 52 / 255, blue: 14 / 255, opacity: 0.55),
    Color(.sRGB, red: 194 / 255, green: 98 / 255, blue: 28 / 255, opacity: 0.7),
    Color(hex: 0xe2801f),
    Color(hex: 0xffb35c),
]

/// A control's shape: stepped, pixel-grid corners instead of round ones. Cards and sheets keep
/// their round corners; buttons, inputs and code blocks get these.
struct PixelCorners: InsettableShape {
    var step: CGFloat = 3
    var steps: Int = 2
    var inset: CGFloat = 0

    func path(in rect: CGRect) -> Path {
        let box = rect.insetBy(dx: inset, dy: inset)
        var path = Path()
        let points = steppedCorners(width: box.width, height: box.height, step: step, steps: steps)
        guard let first = points.first else { return path }
        path.move(to: CGPoint(x: box.minX + first.x, y: box.minY + first.y))
        for point in points.dropFirst() {
            path.addLine(to: CGPoint(x: box.minX + point.x, y: box.minY + point.y))
        }
        path.closeSubpath()
        return path
    }

    func inset(by amount: CGFloat) -> PixelCorners {
        var shape = self
        shape.inset += amount
        return shape
    }
}

/// A checker of whole pixels: the dithered strip a primary button stands on.
struct PixelChecker: View {
    var color: Color
    var cell: CGFloat = 1.5

    var body: some View {
        let tint = color
        let pitch = cell
        Canvas { context, size in
            let columns = Int((size.width / pitch).rounded(.up))
            let rows = Int((size.height / pitch).rounded(.up))
            guard columns > 0, rows > 0 else { return }
            var path = Path()
            for y in 0..<rows {
                for x in 0..<columns {
                    if (x + y) % 2 == 0 {
                        path.addRect(CGRect(x: CGFloat(x) * pitch, y: CGFloat(y) * pitch, width: pitch, height: pitch))
                    }
                }
            }
            context.fill(path, with: .color(tint))
        }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }
}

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
/// light reaches is worked out once per size (GlowGrid); a frame, five a second, only touches
/// those. Still under Reduce Motion, and it stops while it is off screen, `covered` by a sheet,
/// or the app is not in front.
struct DitherGlow: View {
    var field: GlowField = .screen
    var cell: CGFloat = 4
    /// Something (a sheet) is over this glow: hold the frame.
    var covered = false

    @Environment(\.garyMotion) private var motion
    @Environment(\.scenePhase) private var scenePhase
    @State private var onScreen = false
    @State private var grid: GlowGrid?
    @State private var pitch: CGFloat = 4

    var body: some View {
        let lit = grid
        let step = pitch
        let moving = motion
        TimelineView(
            .animation(minimumInterval: 1.0 / 5, paused: !(motion && onScreen && !covered && scenePhase == .active))
        ) { timeline in
            // an hour of drift, then the same hour again: the wave never needs a large number
            let time = moving ? timeline.date.timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy: 3600) : 0
            Canvas { context, _ in
                guard let lit else { return }
                let dot = step * 0.8
                var paths = Array(repeating: Path(), count: glowRamp.count)
                lit.forEachLit(time: time, still: !moving) { x, y, level in
                    paths[level].addRect(CGRect(x: CGFloat(x) * step, y: CGFloat(y) * step, width: dot, height: dot))
                }
                for (index, path) in paths.enumerated() {
                    context.fill(path, with: .color(glowRamp[index]))
                }
            }
        }
        .onGeometryChange(for: CGSize.self) { proxy in
            proxy.size
        } action: { size in
            layOut(size)
        }
        .onAppear { onScreen = true }
        .onDisappear { onScreen = false }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }

    /// The grid for this size. A large screen (an iPad) gets larger pixels, so it stays cheap.
    private func layOut(_ size: CGSize) {
        let next = size.width * size.height > 600_000 ? cell * 1.5 : cell
        let columns = Int((size.width / next).rounded(.up))
        let rows = Int((size.height / next).rounded(.up))
        guard columns > 0, rows > 0 else {
            grid = nil
            return
        }
        if let grid, grid.columns == columns, grid.rows == rows, pitch == next { return }
        pitch = next
        grid = GlowGrid(field: field, columns: columns, rows: rows, levels: glowRamp.count)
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

    /// A filled ground with stepped corners. A primary button (`strip`) stands on a dithered
    /// pixel strip instead of a blurred shadow.
    func pixelFill<Fill: ShapeStyle>(_ fill: Fill, step: CGFloat = 3, steps: Int = 2, strip: Bool = false) -> some View {
        let shape = PixelCorners(step: step, steps: steps)
        return self
            .background(shape.fill(fill))
            .overlay(alignment: .bottom) {
                if strip {
                    PixelChecker(color: Color(hex: 0x1b1714, opacity: 0.22)).frame(height: 3)
                }
            }
            .clipShape(shape)
    }

    /// A quiet control's ground with stepped corners and a 1 px stepped edge.
    func pixelFrame(
        step: CGFloat = 3, steps: Int = 2, fill: Color = Color.white.opacity(0.06), edge: Color = Palette.line2
    ) -> some View {
        let shape = PixelCorners(step: step, steps: steps)
        return self
            .background(shape.fill(fill))
            .overlay(shape.strokeBorder(edge, lineWidth: 1))
    }
}

/// The segmented bar of the hold: each segment goes from empty through a coarse checker and a
/// fine checker to solid orange as the hold reaches it.
private struct HoldBar: View {
    let progress: Double

    var body: some View {
        let filled = progress
        Canvas { context, size in
            let inset: CGFloat = 5
            let gap: CGFloat = 3
            let width = size.width - inset * 2
            let height = size.height - inset * 2
            guard width > 0, height > 0 else { return }
            let count = max(6, Int(width / 11))
            let segment = (width - gap * CGFloat(count - 1)) / CGFloat(count)
            var empty = Path()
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
                    empty.addRect(box)
                }
            }
            context.fill(empty, with: .color(Color.white.opacity(0.045)))
            context.fill(dither, with: .color(Palette.orange))
            context.fill(solid, with: .color(Palette.orange))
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

    var body: some View {
        let shape = PixelCorners(step: 3, steps: 2)
        TimelineView(.animation(paused: !animating)) { timeline in
            ZStack {
                HoldBar(progress: max(shown ?? 0, hold.value(at: timeline.date.timeIntervalSinceReferenceDate)))
                Label(hold.completed ? "Approved" : "Hold to approve", systemImage: "checkmark")
                    .font(Typeface.sans(15, .semibold, relativeTo: .callout))
                    .lineLimit(1)
                    .minimumScaleFactor(0.7)
                    .foregroundStyle(hold.completed ? Color(hex: 0x1a120c) : Palette.text)
                    .shadow(color: hold.completed ? .clear : .black.opacity(0.7), radius: 4, y: 1)
                    .padding(.horizontal, 12)
            }
        }
        .frame(maxWidth: .infinity)
        .frame(height: max(44, height))
        .background(shape.fill(Color.white.opacity(0.06)))
        .clipShape(shape)
        .overlay(shape.strokeBorder(hold.completed ? Palette.orange : Palette.line2, lineWidth: 1))
        .pixelSweep(trigger: done, color: Color(hex: 0xffe0a6, opacity: 0.6))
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
        guard !hold.completed else { return }
        hold.complete()
        turn += 1
        animating = false
        done += 1
        onHeld?(true)
    }
}
