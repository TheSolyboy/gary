import CoreGraphics
import GaryKit
import SwiftUI
import UIKit

/// Quiff's sprite sheet, read once from the bundle, and recoloured once per agent colour.
@MainActor
final class QuiffAssets {
    static let shared = QuiffAssets()

    let sheet: QuiffSheet?
    private let pixels: [UInt8]
    private let width: Int
    private let height: Int
    private var images: [String: CGImage] = [:]
    private var frames: [String: CGImage] = [:]

    private init() {
        guard let url = Bundle.main.url(forResource: "quiff-sprites", withExtension: "json"),
            let data = try? Data(contentsOf: url),
            let sheet = try? QuiffSheet.decode(data),
            let image = UIImage(named: "quiff-sprites.png")?.cgImage
                ?? Bundle.main.url(forResource: "quiff-sprites", withExtension: "png")
                .flatMap({ UIImage(contentsOfFile: $0.path)?.cgImage })
        else {
            self.sheet = nil
            pixels = []
            width = 0
            height = 0
            return
        }
        self.sheet = sheet
        width = image.width
        height = image.height
        var buffer = [UInt8](repeating: 0, count: image.width * image.height * 4)
        let w = image.width
        let h = image.height
        buffer.withUnsafeMutableBytes { raw in
            guard
                let context = CGContext(
                    data: raw.baseAddress, width: w, height: h, bitsPerComponent: 8, bytesPerRow: w * 4,
                    space: CGColorSpaceCreateDeviceRGB(),
                    bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
            else { return }
            context.interpolationQuality = .none
            context.draw(image, in: CGRect(x: 0, y: 0, width: w, height: h))
        }
        pixels = buffer
    }

    /// The whole sheet in an agent's colour.
    func image(colour: String?) -> CGImage? {
        guard let sheet, width > 0 else { return nil }
        let key = colour?.lowercased() ?? Agent.garyColour
        if let cached = images[key] { return cached }
        var copy = pixels
        recolor(&copy, from: sheet.palette, to: agentPalette(colour, base: sheet.palette))
        guard let provider = CGDataProvider(data: Data(copy) as CFData),
            let made = CGImage(
                width: width, height: height, bitsPerComponent: 8, bitsPerPixel: 32,
                bytesPerRow: width * 4, space: CGColorSpaceCreateDeviceRGB(),
                bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.premultipliedLast.rawValue),
                provider: provider, decode: nil, shouldInterpolate: false, intent: .defaultIntent)
        else { return nil }
        images[key] = made
        return made
    }

    /// One frame of a state, cut from the sheet in an agent's colour.
    func frame(_ size: QuiffSize, _ state: QuiffState, index: Int, colour: String?) -> CGImage? {
        guard let sheet else { return nil }
        return frame(size, named: state.rawValue, anim: sheet.anim(size, state), index: index, colour: colour)
    }

    /// One frame of a pose by name (a state, or a jump move: crouch, air, land).
    func frame(_ size: QuiffSize, named pose: String, index: Int, colour: String?) -> CGImage? {
        guard let sheet, let anim = sheet.anim(size, named: pose) else { return nil }
        return frame(size, named: pose, anim: anim, index: index, colour: colour)
    }

    private func frame(_ size: QuiffSize, named pose: String, anim: QuiffAnim, index: Int, colour: String?) -> CGImage? {
        guard let image = image(colour: colour) else { return nil }
        guard !anim.frames.isEmpty, anim.size.count == 2 else { return nil }
        let at = anim.frames[index % anim.frames.count]
        let key = "\(colour?.lowercased() ?? "")|\(size.rawValue)|\(pose)|\(index % anim.frames.count)"
        if let cached = frames[key] { return cached }
        let rect = CGRect(x: at[0], y: at[1], width: anim.size[0], height: anim.size[1])
        guard let cut = image.cropping(to: rect) else { return nil }
        frames[key] = cut
        return cut
    }
}

/// Quiff, alive: plays a state's frames, keeps each state on screen at least 600 ms, and holds
/// still when motion is off. Whole-pixel scale, never smoothed.
struct QuiffView: View {
    var state: QuiffState
    /// Whose picture it is, for VoiceOver.
    var name = "Gary"
    var colour: String? = nil
    var size: QuiffSize = .full
    var scale: CGFloat = 3
    /// A tool call that started: shown for its moment even when the call ended before the next
    /// frame, then whatever `state` says.
    var pulse: QuiffState? = nil
    var pulseCount = 0

    @Environment(\.garyMotion) private var motion
    @State private var showing = QuiffShowing(state: .idle, since: 0)
    @State private var started = false

    private var assets: QuiffAssets { QuiffAssets.shared }

    var body: some View {
        Group {
            if let sheet = assets.sheet {
                let box = sheet.sheet(size).box
                if motion {
                    TimelineView(.animation(minimumInterval: 0.1)) { context in
                        picture(sheet: sheet, box: box, now: context.date.timeIntervalSince1970 * 1000)
                    }
                } else {
                    picture(sheet: sheet, box: box, now: nil)
                }
            } else {
                Color.clear.frame(width: 16 * scale, height: 13 * scale)
            }
        }
        .accessibilityElement()
        .accessibilityLabel("\(name), \(state.label)")
        .onAppear {
            if !started {
                started = true
                showing = QuiffShowing(state: state, since: Date().timeIntervalSince1970 * 1000)
            }
        }
        .onChange(of: pulseCount) { _, _ in
            if let pulse { want(pulse) }
            want(state)
        }
        .onChange(of: state) { _, wanted in
            want(wanted)
        }
    }

    private func want(_ wanted: QuiffState) {
        let now = Date().timeIntervalSince1970 * 1000
        if let sheet = assets.sheet {
            showing = showing.settle(sheet, size: size, now: now).ask(wanted, now: now)
        } else {
            showing = QuiffShowing(state: wanted, since: now)
        }
    }

    @ViewBuilder
    private func picture(sheet: QuiffSheet, box: [Int], now: Double?) -> some View {
        let shown: QuiffShowing = now.map { showing.settle(sheet, size: size, now: $0) } ?? QuiffShowing(state: state, since: 0)
        let anim = sheet.anim(size, shown.state)
        let index = now.map { quiffFrame(anim, elapsed: $0 - shown.since, rest: quiffRestMs(shown.state)) ?? 0 } ?? 0
        let offset = sheet.offset(size, shown.state)
        ZStack(alignment: .topLeading) {
            if let frame = assets.frame(size, shown.state, index: index, colour: colour) {
                Image(decorative: frame, scale: 1)
                    .interpolation(.none)
                    .resizable()
                    .frame(width: CGFloat(anim.size[0]) * scale, height: CGFloat(anim.size[1]) * scale)
                    .offset(x: CGFloat(offset.x) * scale, y: CGFloat(offset.y) * scale)
            }
        }
        .frame(width: CGFloat(box[2]) * scale, height: CGFloat(box[3]) * scale, alignment: .topLeading)
        .clipped()
    }
}

/// Gary at rest, as he is drawn (16 x 13) and nothing beside him: where he stands still, next to a
/// name. Every pixel of his is `scale` points, never smoothed. There is a flattened drawing of him in
/// the sheet too (`compact`): it is not him, and is not used.
struct StillQuiff: View {
    static let pixels = CGSize(width: 16, height: 13)
    var colour: String? = nil
    var scale: CGFloat = 1

    var body: some View {
        Group {
            if let frame = QuiffAssets.shared.frame(.full, .idle, index: 0, colour: colour) {
                Image(decorative: frame, scale: 1).interpolation(.none).resizable()
            } else {
                Color.clear
            }
        }
        .frame(width: Self.pixels.width * scale, height: Self.pixels.height * scale)
    }
}

// --- the Motion setting -------------------------------------------------------------------------

private struct GaryMotionKey: EnvironmentKey {
    static let defaultValue = true
}

private struct GaryBigMotionKey: EnvironmentKey {
    static let defaultValue = true
}

extension EnvironmentValues {
    /// True when things may move: the Motion setting, and Reduce Motion when it is followed.
    var garyMotion: Bool {
        get { self[GaryMotionKey.self] }
        set { self[GaryMotionKey.self] = newValue }
    }

    /// True when the big animations may play (Quiff's jump to a new message, what was typed
    /// flying up to it): the Big animations switch, and never when `garyMotion` is false.
    var garyBigMotion: Bool {
        get { self[GaryBigMotionKey.self] }
        set { self[GaryBigMotionKey.self] = newValue }
    }
}
