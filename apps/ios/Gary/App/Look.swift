import GaryKit
import Observation
import SwiftUI
import UIKit

/// The theme the app wears (docs/themes.md): the active theme of the Gary it is connected to,
/// kept on the phone so it is there at launch, and the one being previewed on the Themes page.
/// GaryKit's ThemeWear decides what is worn; this holds it and the paint made from it. Every
/// colour, font, glass and corner the screens draw with comes from `paint` (through Palette,
/// Typeface, garyGlass, garyCard and Corners), so a view reading them redraws when it changes.
///
/// Gary's own theme gives his exact colours, so the app looks as it always did with no theme
/// chosen. What stays fixed is what stays fixed on the desktop: Quiff's colours, an agent's
/// colour, the memory types' hues, and pictures and video on black.
@Observable
final class Look: @unchecked Sendable {
    static let shared = Look()

    /// What is worn, previewed and kept.
    private(set) var wear = ThemeWear()
    /// The colours, fonts, glass and corners drawn with now, made once per change.
    private(set) var paint = Paint(.gary)
    /// Goes up with every change of the paint: a UIKit view or a web view compares it.
    private(set) var stamp = 0

    @ObservationIgnored private var keep: ThemeKeep?

    init() {
        let group = Bundle.main.object(forInfoDictionaryKey: "GaryKeychainGroup") as? String
        let keep = ThemeKeep(accessGroup: group)
        self.keep = keep
        var start = ThemeWear()
        start.restore(keep.load())
        wear = start
        paint = Paint(start.theme)
    }

    var theme: Theme { wear.theme }
    var previewing: String? { wear.previewing }

    /// Wear what Gary's list says (a preview in progress is left alone unless `ending`: Use,
    /// Keep and Remove end it).
    func follow(_ list: ThemeList?, ending: Bool = false) {
        var next = wear
        next.follow(list, ending: ending)
        take(next)
    }

    /// Dress the whole app in a theme until Keep or Back.
    func preview(_ id: String, _ theme: Theme) {
        var next = wear
        next.apply(id, theme, preview: true)
        take(next)
    }

    /// Leave a preview: back to what the list says, or to the theme worn before.
    func endPreview(_ list: ThemeList?) {
        var next = wear
        next.endPreview(list)
        take(next)
    }

    /// Back to Gary's own and forget the kept one (sign-out, another Gary).
    func reset() {
        var next = wear
        next.reset()
        take(next)
    }

    private func take(_ next: ThemeWear) {
        guard next != wear else { return }
        let keptBefore = wear.keptData
        let themeBefore = wear.theme
        wear = next
        if next.theme != themeBefore {
            paint = Paint(next.theme)
            stamp += 1
        }
        let kept = next.keptData
        if kept != keptBefore { keep?.save(kept) }
    }
}

/// One theme, ready to draw with: its colour tokens as SwiftUI colours, the glow's ramp, the
/// fonts, the glass and the corners. In Gary's theme every colour is his exact one.
struct Paint {
    let theme: Theme
    let rgb: [String: RGB]
    let ramp: [GlowColour]
    let scheme: ColorScheme

    // the tokens the screens use by name (Palette)
    let ground, orange, orangeLight, text, muted, dim, ok, planned, error, link: Color
    let dotFull, hi, lo, shade, tint, panel, glass2, glow, onButton, onWhite: Color
    let buttonEnd, whiteEnd, done, artGround, voiceDeep: Color
    let flight: [Color]

    init(_ theme: Theme) {
        self.theme = theme
        let rgb = palette(theme)
        self.rgb = rgb
        ramp = glowRamp(rgb, strength: theme.pixelsGlow)
        scheme = theme.isLight ? .light : .dark
        func c(_ token: String) -> Color { Color(rgb: rgb[token] ?? RGB(239, 233, 227)) }
        ground = c("bg")
        orange = c("o")
        orangeLight = c("o2")
        text = c("txt")
        muted = c("mut")
        dim = c("dim")
        ok = c("ok")
        planned = c("wait")
        error = c("err-ui")
        link = c("link")
        dotFull = c("o-dot")
        hi = c("hi")
        lo = c("lo")
        shade = c("shade")
        tint = c("tint")
        panel = c("panel")
        glass2 = c("glass2")
        glow = c("glow")
        onButton = c("on-btn")
        onWhite = c("on-white")
        buttonEnd = c("o-end")
        whiteEnd = c("gen-end")
        done = c("o-done")
        artGround = c("art-bg")
        voiceDeep = c("voice-deep")
        flight = [c("txt"), c("flight1"), c("flight2"), c("flight3"), c("o")]
    }

    /// Any token of the palette (`mem-exp`, `o-ember` ...), as a colour.
    func colour(_ token: String) -> Color {
        Color(rgb: rgb[token] ?? RGB(239, 233, 227))
    }

    /// The glass's opacity relative to Gary's (1 in his theme).
    var glassScale: Double { theme.glassOpacity / Theme.gary.glassOpacity }
    /// No blur in the theme: the glass is a flat panel instead of Liquid Glass.
    var flatGlass: Bool { theme.glassBlur == 0 }
    /// The lower stop of a card's gradient: .5 where the upper one is .55, as on the desktop.
    var glassLow: Double { theme.glassOpacity == Theme.gary.glassOpacity ? 0.5 : theme.glassOpacity * 0.5 / 0.55 }
}

extension Color {
    init(rgb: RGB, opacity: Double = 1) {
        self.init(
            .sRGB, red: Double(rgb.r) / 255, green: Double(rgb.g) / 255, blue: Double(rgb.b) / 255, opacity: opacity)
    }
}

/// A corner radius in the theme: GaryKit's themedCorner (under 4 stays, up to 12 follows the
/// controls' radius, larger the cards').
enum Corners {
    static func of(_ points: CGFloat) -> CGFloat {
        CGFloat(themedCorner(Double(points), Look.shared.paint.theme))
    }
}
