import GaryKit
import SwiftUI
import UIKit

/// The picture on the car's screen: the phone's Columns, drawn by the same code
/// (GaryKit's Visualizers.swift), one short loop for each state. CarPlay plays the loops itself and
/// takes no live drawing. It is as large as the template lets a picture be beside a title, and stands
/// on Gary's own dark ground whatever the car's screen or the phone's theme is.
@MainActor
struct CarPictures {
    /// The largest picture the template shows, in points: 150 wide, and some 46 high under a title.
    static let size = CGSize(width: 150, height: 46)
    /// Two points a cell, so every dot is a whole number of pixels on a 2x and a 3x screen.
    static let cell = 2.0
    static let across = Int(size.width / cell)
    static let down = Int(size.height / cell)
    static let count = 24
    static let seconds = 1.6
    /// The columns' first steps from nothing are not in the loop.
    static let before = 6

    /// Gary's own colours, not the theme's: the ground is always his dark one.
    static let colours = palette(.gary)
    /// A step up from the window's ground, so the car's screen is brown and not black.
    static let ground = UIColor(Color(rgb: colours["tip-end"] ?? RGB(28, 21, 16)))

    let moving: Bool
    /// Before iOS 27 the template has no ground of the app's: the picture brings its own.
    var tile = false

    func image(for screen: CarScreen) -> UIImage? {
        let ramps = voiceToneRamps(Self.colours)
        var frames = VisualizerFrames(kind: .columns)
        guard moving, let phase = screen.picture else {
            let phase = screen.picture ?? .listening
            frames.frame(
                w: Self.across, h: Self.down, dt: 0, sound: Self.sound(for: screen, at: 0.4), phase: phase, moving: false,
                ramps: ramps, strength: screen.picture == nil ? 0.6 : 1)
            return draw(frames.pixels)
        }
        let step = Self.seconds / Double(Self.count)
        let blend = Self.count / 4
        var drawn: [[UInt8]] = []
        for i in 0..<(Self.before + Self.count + blend) {
            frames.frame(
                w: Self.across, h: Self.down, dt: i == 0 ? 0 : step, sound: Self.sound(for: screen, at: Double(i) * step),
                phase: phase, moving: true, ramps: ramps, strength: 1)
            if i >= Self.before { drawn.append(frames.pixels) }
        }
        return UIImage.animatedImage(
            with: loopFrames(drawn, count: Self.count).compactMap(draw), duration: Self.seconds)
    }

    /// The sound a state is drawn with: a voice for the two who talk, and next to nothing else.
    static func sound(for screen: CarScreen, at time: Double) -> VoiceSound {
        let level: Double
        switch screen {
        case .hearing: level = 0.62
        case .speaking: level = 0.8
        case .listening: level = 0.12
        default: return .silence
        }
        var sound = VoiceSound(level: level, instant: level)
        for band in 0..<voiceBands {
            let at = Double(band)
            let tilt = max(0.15, 1 - at / 44)
            sound.bands[band] = min(1, level * 1.5) * tilt * (0.62 + 0.38 * sin(time * 11 + at * 1.9) * sin(time * 5 + at))
        }
        return sound
    }

    /// One frame as the visualizer's dots, each four fifths of its cell as on the phone.
    private func draw(_ pixels: [UInt8]) -> UIImage? {
        guard let picture = voicePicture(pixels, w: Self.across, h: Self.down) else { return nil }
        let format = UIGraphicsImageRendererFormat()
        // ten pixels a cell: the gaps are whole ones
        format.scale = 5
        format.opaque = false
        return UIGraphicsImageRenderer(size: Self.size, format: format).image { context in
            let c = context.cgContext
            c.interpolationQuality = .none
            UIImage(cgImage: picture).draw(in: CGRect(origin: .zero, size: Self.size))
            // half a gap on each side of a dot, so the picture stands in the middle
            let gap = Self.cell * 0.2
            c.setBlendMode(.clear)
            for i in 0...Self.across {
                c.fill(CGRect(x: Double(i) * Self.cell - gap / 2, y: 0, width: gap, height: Self.size.height))
            }
            for i in 0...Self.down {
                c.fill(CGRect(x: 0, y: Double(i) * Self.cell - gap / 2, width: Self.size.width, height: gap))
            }
            guard tile else { return }
            c.setBlendMode(.destinationOver)
            Self.ground.setFill()
            UIBezierPath(roundedRect: CGRect(origin: .zero, size: Self.size), cornerRadius: 10).fill()
        }
    }

    /// Fills the template behind everything (iOS 27).
    static func backdrop() -> UIImage {
        let size = CGSize(width: 64, height: 64)
        return UIGraphicsImageRenderer(size: size).image { context in
            ground.setFill()
            context.fill(CGRect(origin: .zero, size: size))
        }
    }

    /// A button's word: the template shows a button's picture and not its title. Every word in the
    /// same size of letters.
    static func word(_ text: String) -> UIImage {
        let size = CGSize(width: 110, height: 36)
        let font = UIFont.systemFont(ofSize: 22, weight: .semibold)
        let image = UIGraphicsImageRenderer(size: size).image { _ in
            let how: [NSAttributedString.Key: Any] = [.font: font, .foregroundColor: UIColor.white]
            let wide = (text as NSString).size(withAttributes: how)
            (text as NSString).draw(
                at: CGPoint(x: (size.width - wide.width) / 2, y: (size.height - wide.height) / 2), withAttributes: how)
        }
        image.accessibilityLabel = text
        return image
    }
}
