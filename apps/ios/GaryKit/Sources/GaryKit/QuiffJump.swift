import Foundation

// Quiff's jump out of the composer into the transcript, and its hop down to a new message: where
// it is and which frame shows at each moment. A port of apps/desktop/src/lib/quiffJump.ts, pure
// so the tests can step through it; the app's overlay (QuiffFlightOverlay) draws it.
//
// A point is where Quiff's feet are: the bottom centre of its idle body, in screen points. Every
// pose is drawn with its idle-body corner placed from that point, so the body does not slide when
// the frames change.

public struct QuiffPoint: Sendable, Equatable {
    public var x: Double
    public var y: Double

    public init(x: Double, y: Double) {
        self.x = x
        self.y = y
    }
}

/// jump: out of the composer into the transcript (the first message). hop: from under one answer
/// down to under the new message (a lower arc). fade: Motion is reduced, so no flight, a fade out
/// where it was and a fade in where it goes.
public enum QuiffFlightKind: String, Sendable, Equatable {
    case jump, hop, fade
}

public enum QuiffJump {
    public static let crouchMs = 150.0
    public static let flightMs = 450.0
    public static let landMs = 150.0
    public static let fadeMs = 150.0

    /// How long a flight of this kind takes, in ms.
    public static func totalMs(_ kind: QuiffFlightKind) -> Double {
        kind == .fade ? fadeMs * 2 : crouchMs + flightMs + landMs
    }

    /// How high the arc rises over the higher of the two points, in points.
    public static func arcHeight(_ kind: QuiffFlightKind, from: QuiffPoint, to: QuiffPoint) -> Double {
        let distance = hypot(to.x - from.x, to.y - from.y)
        if kind == .hop { return min(48, max(24, distance * 0.3)).rounded() }
        return min(90, max(60, 60 + distance * 0.05)).rounded()
    }

    /// A thrown body: even speed across, and a parabola that tops out `height` over the higher
    /// of the two ends, so it rises, turns and comes down onto where it lands (up to the first
    /// message as much as down to the next one). y(u) = y0 + d·u − A·u(1 − u). Screen y grows
    /// downwards, so "higher" is the smaller y.
    public static func arcY(_ u: Double, from y0: Double, to y1: Double, height: Double) -> Double {
        let d = y1 - y0
        let k = y0 - min(y0, y1) + height  // from the start up to the top, > 0
        let a = d + 2 * k + (max(0, (d + 2 * k) * (d + 2 * k) - d * d)).squareRoot()
        return y0 + d * u - a * u * (1 - u)
    }
}

/// One moment of a flight: the pose (a jump move, or the state shown while fading), its frame,
/// where the feet are (whole points), how opaque, and whether the flight is over.
public struct QuiffFlightFrame: Sendable, Equatable {
    public var pose: String
    public var index: Int
    public var at: QuiffPoint
    public var opacity: Double
    public var done: Bool
}

/// The frame `t` ms into a flight from `from` (where Quiff stands now) to `to` (under the
/// newest message). `rest` is the state the real Quiff shows there, drawn while it fades in.
public func quiffFlightFrame(
    _ kind: QuiffFlightKind, t: Double, from: QuiffPoint, to: QuiffPoint, sheet: QuiffSheet,
    size: QuiffSize = .full, rest: QuiffState = .idle
) -> QuiffFlightFrame {
    func whole(_ p: QuiffPoint) -> QuiffPoint { QuiffPoint(x: p.x.rounded(), y: p.y.rounded()) }
    func frame(_ pose: String, _ elapsed: Double) -> Int {
        guard let anim = sheet.anim(size, named: pose), !anim.frames.isEmpty else { return 0 }
        return min(anim.frames.count - 1, max(0, Int(elapsed / Double(max(anim.ms, 1)))))
    }
    let total = QuiffJump.totalMs(kind)
    if kind == .fade {
        if t < QuiffJump.fadeMs {
            return QuiffFlightFrame(
                pose: "idle", index: 0, at: whole(from), opacity: 1 - max(0, t) / QuiffJump.fadeMs, done: false)
        }
        let into = min(1, (t - QuiffJump.fadeMs) / QuiffJump.fadeMs)
        return QuiffFlightFrame(pose: rest.rawValue, index: 0, at: whole(to), opacity: into, done: t >= total)
    }
    if t < QuiffJump.crouchMs {
        return QuiffFlightFrame(
            pose: "crouch", index: frame("crouch", max(0, t)), at: whole(from), opacity: 1, done: false)
    }
    if t < QuiffJump.crouchMs + QuiffJump.flightMs {
        let u = (t - QuiffJump.crouchMs) / QuiffJump.flightMs
        let height = QuiffJump.arcHeight(kind, from: from, to: to)
        let at = QuiffPoint(
            x: from.x + (to.x - from.x) * u, y: QuiffJump.arcY(u, from: from.y, to: to.y, height: height))
        return QuiffFlightFrame(
            pose: "air", index: frame("air", t - QuiffJump.crouchMs), at: whole(at), opacity: 1, done: false)
    }
    let landed = t - QuiffJump.crouchMs - QuiffJump.flightMs
    return QuiffFlightFrame(
        pose: "land", index: frame("land", min(landed, QuiffJump.landMs - 1)), at: whole(to), opacity: 1,
        done: t >= total)
}

extension QuiffSheet {
    /// The idle body of a size, in Quiff pixels: width and height.
    public func bodySize(_ size: QuiffSize) -> (width: Int, height: Int) {
        let idle = anim(size, .idle)
        return (idle.size.first ?? 16, idle.size.count > 1 ? idle.size[1] : 13)
    }

    /// The feet of a Quiff drawn in its size's box at `scale`, whose box has its top left corner
    /// at (`left`, `top`): the idle body's corner sits (-box.left, -box.top) Quiff pixels in.
    public func feet(left: Double, top: Double, size: QuiffSize, scale: Double) -> QuiffPoint {
        let box = sheet(size).box
        let body = bodySize(size)
        return QuiffPoint(
            x: left + (Double(-box[0]) + Double(body.width) / 2) * scale,
            y: top + (Double(-box[1]) + Double(body.height)) * scale)
    }

    /// Where a pose's frame goes so the idle body's feet land on `at`: its top left corner in
    /// whole points, and its size in points. Nil when the sheet has no such pose.
    public func poseRect(_ pose: String, at: QuiffPoint, size: QuiffSize, scale: Double)
        -> (x: Double, y: Double, width: Double, height: Double)?
    {
        guard let anim = anim(size, named: pose), anim.anchor.count == 2, anim.size.count == 2 else { return nil }
        let body = bodySize(size)
        let cornerX = at.x - Double(body.width) * scale / 2
        let cornerY = at.y - Double(body.height) * scale
        return (
            (cornerX - Double(anim.anchor[0]) * scale).rounded(),
            (cornerY - Double(anim.anchor[1]) * scale).rounded(),
            Double(anim.size[0]) * scale, Double(anim.size[1]) * scale
        )
    }
}
