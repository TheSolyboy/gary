import GaryKit
import ImageIO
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
///
/// A theme package (schema 2, API 27) also brings a background picture: Gary sends it (the phone
/// never reaches GitHub), its bytes are checked, it is made small enough for the screen and kept
/// on the phone next to its key (the theme's id and rev), so it is there at the next launch.
@Observable
final class Look: @unchecked Sendable {
    static let shared = Look()

    /// What is worn, previewed and kept.
    private(set) var wear = ThemeWear()
    /// The colours, fonts, glass and corners drawn with now, made once per change.
    private(set) var paint = Paint(.gary)
    /// Goes up with every change of the paint: a UIKit view or a web view compares it.
    private(set) var stamp = 0
    /// The ink of Gary's own cards (the approval, Gary's own questions, the preview bar), made
    /// with the paint.
    private(set) var card = CardPaint(.gary)

    /// The theme's background picture, ready to draw; nil without one (or while it comes).
    private(set) var picture: UIImage?
    /// Why the theme's picture could not be worn (the Themes page says it).
    private(set) var pictureProblem: String?
    /// The picture is on its way from Gary.
    private(set) var pictureLoading = false

    @ObservationIgnored private var keep: ThemeKeep?
    /// The key of the picture in `picture`, and of the one being fetched.
    @ObservationIgnored private var pictureKey: String?
    @ObservationIgnored private var wanted: String?
    /// The bytes of a picture fetched during a preview, kept until Keep (then written for the next
    /// launch) or until another picture is worn.
    @ObservationIgnored private var previewBytes: Data?
    /// Gary, when it can send a theme's files (API 27); nil before connecting and below that.
    @ObservationIgnored private var source: GaryClient?

    init() {
        let group = Bundle.main.object(forInfoDictionaryKey: "GaryKeychainGroup") as? String
        let keep = ThemeKeep(accessGroup: group)
        self.keep = keep
        var start = ThemeWear()
        start.restore(keep.load())
        wear = start
        paint = Paint(start.theme)
        card = CardPaint(start.theme)
        // the picture kept with the theme: there in the first frame, no request
        if let wanted = start.picture, let kept = KeptPicture.decode(Look.readKept()), kept.key == wanted.key {
            picture = Look.image(kept.data)
            pictureKey = picture == nil ? nil : wanted.key
        }
    }

    var theme: Theme { wear.theme }
    var previewing: String? { wear.previewing }
    /// The id of the theme the app wears now (Gary's own is `defaultThemeID`).
    var wornID: String { wear.id }
    /// A tap that lets Gary do more or destroys something asks first, in a dialog iOS draws:
    /// while the theme lays a picture under the app (GaryKit themeAsksFirst).
    var asksFirst: Bool { themeAsksFirst(wear.theme) }

    /// Wear what Gary's list says (a preview in progress is left alone unless `ending`: Use,
    /// Keep and Remove end it).
    func follow(_ list: ThemeList?, ending: Bool = false) {
        var next = wear
        next.follow(list, ending: ending)
        take(next)
    }

    /// Dress the whole app in a theme until Keep or Back (`rev`: an installed package's, so its
    /// picture can be fetched).
    func preview(_ id: String, _ theme: Theme, rev: String? = nil) {
        var next = wear
        next.apply(id, theme, rev: rev, preview: true)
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
        Look.removeKept()
    }

    /// Ask Gary again for a picture that could not be had (a refresh, the app back to the front).
    func retryPicture() {
        guard pictureProblem != nil, pictureKey == nil, wanted == nil else { return }
        pictureProblem = nil
        followPicture()
    }

    /// Where a theme's picture comes from: this Gary when it sends a theme's files (API 27), or
    /// nil (not connected, an older Gary: a picture kept on the phone still shows).
    func pictures(from client: GaryClient?) {
        source = client
        if client != nil { followPicture() }
    }

    private func take(_ next: ThemeWear) {
        guard next != wear else { return }
        let keptBefore = wear.keptData
        let themeBefore = wear.theme
        wear = next
        if next.theme != themeBefore {
            paint = Paint(next.theme)
            card = CardPaint(next.theme)
            stamp += 1
        }
        let kept = next.keptData
        if kept != keptBefore { keep?.save(kept) }
        followPicture()
    }

    // --- the background picture ------------------------------------------------------------------

    /// Wear the picture the theme wants: the one shown already, the one kept on the phone, or ask
    /// Gary for it. A theme without one takes the picture off.
    private func followPicture() {
        guard let wanted = wear.picture else {
            self.wanted = nil
            pictureKey = nil
            if picture != nil { picture = nil }
            if pictureProblem != nil { pictureProblem = nil }
            if pictureLoading { pictureLoading = false }
            previewBytes = nil
            return
        }
        if pictureKey == wanted.key {
            // a preview kept: its picture is the one to find at the next launch now
            if wear.previewing == nil, let bytes = previewBytes {
                Look.writeKept(KeptPicture(key: wanted.key, data: bytes))
                previewBytes = nil
            }
            return
        }
        if self.wanted == wanted.key { return }
        // never another theme's picture while this one's comes
        picture = nil
        pictureKey = nil
        pictureProblem = nil
        previewBytes = nil
        if let kept = KeptPicture.decode(Look.readKept()), kept.key == wanted.key, let image = Look.image(kept.data) {
            picture = image
            pictureKey = wanted.key
            return
        }
        guard let source else {
            self.wanted = nil
            pictureLoading = false
            return
        }
        self.wanted = wanted.key
        pictureLoading = true
        Task { @MainActor [weak self] in
            let result: Result<Data, any Error>
            do {
                result = .success(try await source.themePicture(wanted.id, name: wanted.name))
            } catch {
                result = .failure(error)
            }
            self?.took(result, for: wanted)
        }
    }

    /// The answer for a picture: worn when it is still the one wanted.
    private func took(_ result: Result<Data, any Error>, for wanted: ThemePictureWanted) {
        guard self.wanted == wanted.key else { return }
        self.wanted = nil
        pictureLoading = false
        switch result {
        case .success(let data):
            guard let image = Look.image(data) else {
                pictureProblem = "\(wanted.name) could not be read as a picture."
                return
            }
            picture = image
            pictureKey = wanted.key
            // kept for the next launch; a preview's only once it is kept
            if wear.previewing == nil {
                Look.writeKept(KeptPicture(key: wanted.key, data: data))
            } else {
                previewBytes = data
            }
        case .failure(let error):
            pictureProblem = ThemeProblem.of(error).message
        }
    }

    /// The picture made small enough for any iPhone's screen (it can be up to 8192 px on a side),
    /// decoded once, here; nil when its bytes are not a picture.
    static func image(_ data: Data) -> UIImage? {
        // an animated picture is not drawn at all, not even its first frame (a theme's pictures are
        // still); a picture kept from before this rule is judged here as well
        guard themePictureType(data) != nil, themePictureIsStill(data),
            let source = CGImageSourceCreateWithData(data as CFData, nil)
        else {
            return nil
        }
        let options: [CFString: Any] = [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceShouldCacheImmediately: true,
            kCGImageSourceThumbnailMaxPixelSize: 2400,
        ]
        guard let image = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary) else { return nil }
        return UIImage(cgImage: image)
    }

    /// The picture kept on the phone: one file in Caches (iOS may empty it; Gary sends it again).
    private static var keptURL: URL? {
        FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask).first?
            .appendingPathComponent("gary-theme-picture.bin")
    }

    private static func readKept() -> Data? {
        guard let url = keptURL else { return nil }
        return try? Data(contentsOf: url)
    }

    private static func writeKept(_ kept: KeptPicture) {
        guard let url = keptURL else { return }
        try? kept.encoded.write(to: url, options: [.atomic])
    }

    private static func removeKept() {
        guard let url = keptURL else { return }
        try? FileManager.default.removeItem(at: url)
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

/// The ink of Gary's own cards (GaryKit CardInk.swift, the desktop's lib/ink.ts): drawn in the
/// worn theme's colours only when every word on them reads in it, else in Gary's own, on an
/// opaque ground of their own, so no theme colour, glass or picture decides whether they read.
/// In exactly Gary's own theme they keep the glass they always had.
struct CardPaint {
    /// The theme the card's words are drawn in (GaryKit cardTheme).
    let theme: Theme
    let paint: Paint
    /// The app wears exactly Gary's own theme: the card keeps its warm glass.
    let glass: Bool
    /// The card's opaque ground: the panel colour at 60 % over the ground.
    let ground: Color
    /// The approval's reason line.
    let reason: Color
    /// What a refusal is written in.
    let refusal: Color
    let scheme: ColorScheme

    init(_ worn: Theme) {
        let own = cardTheme(worn)
        let paint = Paint(own)
        theme = own
        self.paint = paint
        glass = worn.looksLikeGary
        ground = Color(rgb: cardGround(own))
        reason = paint.colour(cardReasonToken(own))
        refusal = paint.error
        scheme = own.isLight ? .light : .dark
    }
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
