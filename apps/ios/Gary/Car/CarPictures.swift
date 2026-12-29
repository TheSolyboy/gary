import GaryKit
import UIKit

/// The pictures on the car's screen: the visualizer chosen on this phone, in the theme's colours,
/// one short loop for each state. CarPlay plays them itself and takes no live drawing, so they
/// show who talks and do not follow the voice. They stand on a tile of the theme's ground, so
/// they read on the car's light screen too.
@MainActor
struct CarPictures {
    /// The largest picture the template takes, in points.
    static let side = 150.0
    /// Few and large dots: on a small car screen the whole picture is some 40 points wide.
    /// Even, as the field is: with an odd number the middle stood half a dot to the left.
    static let cells = 22
    /// The visualizer is drawn in a larger field and its middle is shown, so it fills the tile.
    static let field = 30
    static let count = 24
    static let seconds = 3.0

    let scale: Double
    let moving: Bool
    var kind = VisualizerKind.of(UserDefaults.standard.string(forKey: VoiceModeModel.visualizerKey))

    func image(for screen: CarScreen) -> UIImage? {
        let paint = Look.shared.paint
        let ramps = voiceToneRamps(paint.rgb)
        let strength = voiceStrength(glow: paint.theme.pixelsGlow)
        let ground = UIColor(paint.ground)
        guard moving, let phase = screen.picture else {
            // at rest: a still picture, quiet for a pause
            var still = VisualizerFrames(kind: kind)
            let phase = screen.picture ?? .listening
            still.frame(
                w: Self.field, h: Self.field, dt: 0, sound: screen.picture == nil ? .silence : voiceDemoSound(at: 1),
                phase: phase, moving: false, ramps: ramps, strength: screen.picture == nil ? strength * 0.6 : strength)
            return draw(still.pixels, ground: ground)
        }
        var frames = VisualizerFrames(kind: kind)
        let step = Self.seconds / Double(Self.count)
        let blend = Self.count / 3
        var drawn: [[UInt8]] = []
        for i in 0..<(Self.count + blend) {
            let sound = phase == .thinking ? VoiceSound.silence : voiceDemoSound(at: Double(i) * step)
            frames.frame(
                w: Self.field, h: Self.field, dt: i == 0 ? 0 : step, sound: sound, phase: phase, moving: true,
                ramps: ramps, strength: strength)
            drawn.append(frames.pixels)
        }
        let images = loopFrames(drawn, count: Self.count).compactMap { draw($0, ground: ground) }
        return UIImage.animatedImage(with: images, duration: Self.seconds)
    }

    /// One frame as the visualizer's dots on the tile.
    private func draw(_ pixels: [UInt8], ground: UIColor) -> UIImage? {
        let left = (Self.field - Self.cells) / 2
        // the visualizers stand a little above the middle (0.44)
        let top = max(0, Int((Double(Self.field) * 0.44 - Double(Self.cells) / 2).rounded()))
        guard let whole = voicePicture(pixels, w: Self.field, h: Self.field),
            let picture = whole.cropping(to: CGRect(x: left, y: top, width: Self.cells, height: Self.cells))
        else { return nil }
        let size = CGSize(width: Self.side, height: Self.side)
        let format = UIGraphicsImageRendererFormat()
        format.scale = scale
        format.opaque = false
        return UIGraphicsImageRenderer(size: size, format: format).image { context in
            let c = context.cgContext
            UIBezierPath(roundedRect: CGRect(origin: .zero, size: size), cornerRadius: 28).addClip()
            ground.setFill()
            c.fill(CGRect(origin: .zero, size: size))
            let cell = Self.side / Double(Self.cells)
            c.interpolationQuality = .none
            UIImage(cgImage: picture).draw(in: CGRect(origin: .zero, size: size))
            // the gaps between the dots, as on the phone
            let gap = cell * 0.2
            for i in 0...Self.cells {
                // half on each side of a dot, so the picture stands in the middle of the tile
                let at = Double(i) * cell - gap / 2
                c.fill(CGRect(x: at, y: 0, width: gap, height: Self.side))
                c.fill(CGRect(x: 0, y: at, width: Self.side, height: gap))
            }
        }
    }
}
