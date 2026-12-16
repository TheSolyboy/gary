import GaryKit
import SwiftUI
import UIKit

// Gary's look on the phone (docs/design/STYLE.md): warm dark ground with orange light behind the
// content, glass tinted warm, Plus Jakarta Sans for words, Geist Mono for times and commands and
// the dot-matrix face for counts. Every colour and font the screens use comes from here, made
// from the theme the app wears (App/Look.swift, docs/themes.md); the pixel layer (dithered
// glows, dot-matrix numbers, the hold) is Components/Pixel.swift.

extension Color {
    init(hex: UInt32, opacity: Double = 1) {
        self.init(
            .sRGB,
            red: Double((hex >> 16) & 0xFF) / 255,
            green: Double((hex >> 8) & 0xFF) / 255,
            blue: Double(hex & 0xFF) / 255,
            opacity: opacity)
    }

    /// "#rrggbb", as agents carry their colour; nil for anything else.
    init?(hexString: String) {
        guard let value = rgb(hexString) else { return nil }
        self.init(
            .sRGB, red: Double(value.0) / 255, green: Double(value.1) / 255,
            blue: Double(value.2) / 255, opacity: 1)
    }
}

/// The colours the screens draw with, from the theme the app wears (Look). In Gary's own theme
/// each is the exact colour it always was. Read them in a view's body (not once into a constant),
/// so the view redraws when the theme changes.
enum Palette {
    private static var paint: Paint { Look.shared.paint }

    static var ground: Color { paint.ground }
    static var orange: Color { paint.orange }
    static var orangeLight: Color { paint.orangeLight }
    static var text: Color { paint.text }
    static var muted: Color { paint.muted }
    static var dim: Color { paint.dim }
    static var line: Color { paint.tint.opacity(0.08) }
    static var line2: Color { paint.tint.opacity(0.13) }
    static var ok: Color { paint.ok }
    static var planned: Color { paint.planned }
    static var error: Color { paint.error }
    /// A link in a composer: blue, the one place the eye expects it.
    static var link: Color { paint.link }
    static var dotEmpty: Color { paint.hi.opacity(0.06) }
    static var dotFull: Color { paint.dotFull }
    /// Towards the text: white in a dark theme, the text colour in a light one (overlays,
    /// hovers, the faint grounds of rows). Use it where the app had white at a low opacity.
    static var hi: Color { paint.hi }
    /// Towards the ground: black in a dark theme, white in a light one.
    static var lo: Color { paint.lo }
    /// Shadows (softer in a light theme).
    static var shade: Color { paint.shade }
    /// Text on the orange and the white buttons.
    static var onButton: Color { paint.onButton }
    static var onWhite: Color { paint.onWhite }
    /// The glow's brightest step and the deepest step of the voice wave.
    static var glow: Color { paint.glow }
    static var voiceDeep: Color { paint.voiceDeep }
    /// The pale gold of a completed hold's sweep.
    static var done: Color { paint.done }
    /// The ground behind an artifact's page while it loads.
    static var artGround: Color { paint.artGround }

    /// The orange button: "New chat", the main action on a screen.
    static var orangeButton: LinearGradient {
        LinearGradient(colors: [paint.orangeLight, paint.buttonEnd], startPoint: .top, endPoint: .bottom)
    }
    /// The white button: Send.
    static var whiteButton: LinearGradient {
        LinearGradient(colors: [paint.hi, paint.whiteEnd], startPoint: .top, endPoint: .bottom)
    }

    /// Any token of the theme's palette (GaryKit palette(): `mem-exp`, `o-ember`, ...).
    static func token(_ name: String) -> Color {
        paint.colour(name)
    }

    /// An agent keeps the colour its owner gave it, in every theme.
    static func agent(_ agent: Agent) -> Color {
        Color(hexString: agent.colour) ?? orange
    }
}

enum Weight {
    case regular, medium, semibold, bold

    var system: Font.Weight {
        switch self {
        case .regular: .regular
        case .medium: .medium
        case .semibold: .semibold
        case .bold: .bold
        }
    }

    var systemUI: UIFont.Weight {
        switch self {
        case .regular: .regular
        case .medium: .medium
        case .semibold: .semibold
        case .bold: .bold
        }
    }
}

/// The fonts, as the theme picks them from the fixed list (schema.py FONTS): the words in Plus
/// Jakarta Sans, the system face, a serif or the mono; times and commands in Geist Mono or the
/// system's mono; counts in Doto, the mono or the sans. Nothing is downloaded. The bundled faces
/// scale with Dynamic Type like `relativeTo`; a system face is sized for the text size the
/// phone had when the view was drawn.
enum Typeface {
    private static var theme: Theme { Look.shared.paint.theme }

    /// The words: Plus Jakarta Sans in Gary's theme, scaled with Dynamic Type like `style`.
    static func sans(_ size: CGFloat, _ weight: Weight = .regular, relativeTo style: Font.TextStyle = .body)
        -> Font
    {
        switch theme.sans {
        case "system": return .system(size: scaled(size, style), weight: weight.system)
        case "serif": return .system(size: scaled(size, style), weight: weight.system, design: .serif)
        case "mono": return mono(size, weight, relativeTo: style)
        default:
            let name =
                switch weight {
                case .regular: "PlusJakartaSans-Regular"
                case .medium: "PlusJakartaSans-Medium"
                case .semibold: "PlusJakartaSans-SemiBold"
                case .bold: "PlusJakartaSans-Bold"
                }
            return .custom(name, size: size, relativeTo: style)
        }
    }

    /// Geist Mono (or the system's mono), for numbers, times, commands and status chips.
    static func mono(_ size: CGFloat, _ weight: Weight = .regular, relativeTo style: Font.TextStyle = .body)
        -> Font
    {
        if theme.mono == "system" {
            return .system(size: scaled(size, style), weight: weight.system, design: .monospaced)
        }
        return .custom(weight == .regular ? "GeistMono-Regular" : "GeistMono-Medium", size: size, relativeTo: style)
    }

    static var title: Font { sans(30, .regular, relativeTo: .largeTitle) }
    static var headline: Font { sans(17, .semibold, relativeTo: .headline) }
    static var body: Font { sans(16, .regular, relativeTo: .body) }
    static var callout: Font { sans(15, .regular, relativeTo: .callout) }
    static var small: Font { sans(13, .regular, relativeTo: .footnote) }
    static var label: Font { sans(12, .medium, relativeTo: .caption) }
    static var chip: Font { mono(11.5, .medium, relativeTo: .caption2) }
    static var code: Font { mono(13.5, .regular, relativeTo: .footnote) }

    /// `body` for UIKit (the composer's text view), scaled with Dynamic Type the same way.
    static var bodyUI: UIFont {
        let base: UIFont
        switch theme.sans {
        case "system":
            base = .systemFont(ofSize: 16)
        case "serif":
            let plain = UIFont.systemFont(ofSize: 16)
            base = plain.fontDescriptor.withDesign(.serif).map { UIFont(descriptor: $0, size: 16) } ?? plain
        case "mono":
            base =
                theme.mono == "system"
                ? .monospacedSystemFont(ofSize: 16, weight: .regular)
                : UIFont(name: "GeistMono-Regular", size: 16) ?? .monospacedSystemFont(ofSize: 16, weight: .regular)
        default:
            base = UIFont(name: "PlusJakartaSans-Regular", size: 16) ?? .systemFont(ofSize: 16)
        }
        return UIFontMetrics(forTextStyle: .body).scaledFont(for: base)
    }

    /// `size` at the phone's text size now, the way a bundled face scales `relativeTo` style.
    private static func scaled(_ size: CGFloat, _ style: Font.TextStyle) -> CGFloat {
        UIFontMetrics(forTextStyle: uiStyle(style)).scaledValue(for: size)
    }

    private static func uiStyle(_ style: Font.TextStyle) -> UIFont.TextStyle {
        switch style {
        case .largeTitle: .largeTitle
        case .title: .title1
        case .title2: .title2
        case .title3: .title3
        case .headline: .headline
        case .subheadline: .subheadline
        case .callout: .callout
        case .footnote: .footnote
        case .caption: .caption1
        case .caption2: .caption2
        default: .body
        }
    }
}

/// The ground every screen stands on: dark, with warm light behind the content. Without
/// something behind it glass looks flat, so it is always there. The light is drawn as
/// ordered-dither pixels that drift (DitherGlow). In the chat the pixels are out at the edges
/// only: they keep out of `calm` (the transcript) and thin out around it, so text is never read
/// on top of them (the desktop's `data-calm`). A theme's background picture lies between the
/// ground colour and the light, under its veil (the desktop's Backdrop); never on Settings or
/// Connect (`guarded`), where a picture could draw controls that are not there.
struct GaryBackground: View {
    /// A sheet is over this screen: the glow holds its frame.
    var covered = false
    /// What the glow keeps out of, in the screen's (global) coordinates.
    var calm: [CGRect] = []
    /// A page where a tap changes what Gary may do or who reaches him: no picture.
    var guarded = false

    var body: some View {
        ZStack {
            Palette.ground
            if !guarded, let picture = Look.shared.picture {
                ThemePicture(image: picture, look: Look.shared.paint.theme.look)
            }
            DitherGlow(field: .screen, covered: covered, calm: calm)
        }
        .ignoresSafeArea()
        .accessibilityHidden(true)
    }
}

/// A theme's background picture as `background` says: covering the screen, fitted inside it, or
/// tiled at its own size; blurred, under a veil of the ground colour so text stays readable.
private struct ThemePicture: View {
    let image: UIImage
    let look: ThemeLook

    var body: some View {
        GeometryReader { proxy in
            let blur = CGFloat(look.blur)
            Group {
                switch look.fit {
                case "contain":
                    Image(uiImage: image).resizable().scaledToFit()
                        .frame(width: proxy.size.width, height: proxy.size.height)
                case "tile":
                    Image(uiImage: image).resizable(resizingMode: .tile)
                        .frame(width: proxy.size.width, height: proxy.size.height)
                default:
                    Image(uiImage: image).resizable().scaledToFill()
                        .frame(width: proxy.size.width, height: proxy.size.height)
                        .clipped()
                }
            }
            // a covering picture's blur reaches past the edges, as the desktop's inset does, so they
            // stay sharp; a fitted or tiled one keeps its clear parts clear (the ground shows)
            .blur(radius: blur, opaque: blur > 0 && look.fit == "cover")
            .overlay(Palette.ground.opacity(look.dim))
        }
    }
}

/// What a screen tells its ground: where its transcript is (`garyCalm`), where what stands under
/// the transcript starts (`garyCalmFloor`: the composer, which the scroll view runs under), and
/// whether a sheet is over it. All in the screen's (global) coordinates.
struct CalmFrame: Equatable, Sendable {
    var area: CGRect?
    var floor: CGFloat?
    var covered = false

    /// The rectangles the glow keeps out of.
    var rects: [CGRect] {
        guard let area else { return [] }
        let whole = CalmArea(
            left: Double(area.minX), top: Double(area.minY), right: Double(area.maxX), bottom: Double(area.maxY))
        guard let cut = whole.cut(at: floor.map { Double($0) }) else { return [] }
        return [CGRect(x: cut.left, y: cut.top, width: cut.right - cut.left, height: cut.bottom - cut.top)]
    }
}

struct CalmKey: PreferenceKey {
    static let defaultValue = CalmFrame()

    static func reduce(value: inout CalmFrame, nextValue: () -> CalmFrame) {
        let next = nextValue()
        value.area = next.area ?? value.area
        value.floor = next.floor ?? value.floor
        value.covered = value.covered || next.covered
    }
}

extension View {
    /// Warm glass: iOS 26 Liquid Glass tinted with the accent, with a hairline edge. The theme's
    /// glass opacity scales the tint (Gary's own is .55); a theme with no blur gets a flat panel
    /// of its panel colour instead of glass.
    @ViewBuilder
    func garyGlass(_ radius: CGFloat = 16, tint: Color = Palette.orange, strength: Double = 0.08) -> some View {
        let paint = Look.shared.paint
        let corner = Corners.of(radius)
        if paint.flatGlass {
            self
                .background(RoundedRectangle(cornerRadius: corner).fill(paint.panel.opacity(paint.theme.glassOpacity)))
                .overlay(RoundedRectangle(cornerRadius: corner).strokeBorder(Palette.line, lineWidth: 1))
        } else if #available(iOS 26, *) {
            self
                .glassEffect(.regular.tint(tint.opacity(min(0.3, strength * paint.glassScale))), in: .rect(cornerRadius: corner))
                .overlay(RoundedRectangle(cornerRadius: corner).strokeBorder(Palette.line, lineWidth: 1))
        } else {
            let shape = RoundedRectangle(cornerRadius: corner)
            self
                .background {
                    shape.fill(.regularMaterial)
                    shape.fill(tint.opacity(min(0.3, strength * paint.glassScale)))
                }
                .overlay(shape.strokeBorder(Palette.line, lineWidth: 1))
        }
    }

    /// A flat card for long lists, where glass on every row would be too much.
    func garyCard(_ radius: CGFloat = 14, selected: Bool = false) -> some View {
        let paint = Look.shared.paint
        let radius = Corners.of(radius)
        return self
            .background(
                RoundedRectangle(cornerRadius: radius)
                    .fill(
                        selected
                            ? AnyShapeStyle(
                                LinearGradient(
                                    colors: [Palette.orange.opacity(0.28), Palette.orange.opacity(0.12)],
                                    startPoint: .leading, endPoint: .trailing))
                            : AnyShapeStyle(
                                LinearGradient(
                                    colors: [
                                        paint.panel.opacity(paint.theme.glassOpacity),
                                        paint.glass2.opacity(paint.glassLow),
                                    ], startPoint: .top, endPoint: .bottom)))
            )
            .overlay(
                RoundedRectangle(cornerRadius: radius)
                    .strokeBorder(selected ? Palette.orange.opacity(0.35) : Palette.line, lineWidth: 1))
    }

    /// The screen's ground and Gary's text colour. `covered` while the screen shows a sheet over
    /// itself, so the glow under it stops drawing. `guarded` on Settings and Connect: the theme's
    /// colours, never its picture.
    func garyScreen(covered: Bool = false, guarded: Bool = false) -> some View {
        self
            .scrollContentBackground(.hidden)
            .background(GaryBackground(covered: covered, guarded: guarded))
            .foregroundStyle(Palette.text)
            .tint(Palette.orange)
    }

    /// The chat's ground: the same pixels, out at the edges only. They keep out of what the
    /// screen marks with `garyCalm()` and thin out around it.
    func garyChatScreen() -> some View {
        self
            .scrollContentBackground(.hidden)
            .backgroundPreferenceValue(CalmKey.self) { frame in
                GaryBackground(covered: frame.covered, calm: frame.rects)
            }
            .foregroundStyle(Palette.text)
            .tint(Palette.orange)
    }

    /// This view is read (the chat's transcript): the screen's glow keeps out of it.
    func garyCalm() -> some View {
        background {
            GeometryReader { proxy in
                Color.clear.preference(key: CalmKey.self, value: CalmFrame(area: proxy.frame(in: .global)))
            }
        }
    }

    /// This view stands under the calm one (the composer): the calm area ends at its top.
    func garyCalmFloor() -> some View {
        background {
            GeometryReader { proxy in
                Color.clear.preference(key: CalmKey.self, value: CalmFrame(floor: proxy.frame(in: .global).minY))
            }
        }
    }

    /// A sheet is over this screen: its glow holds its frame.
    func garyCalmCovered(_ covered: Bool) -> some View {
        background {
            Color.clear.preference(key: CalmKey.self, value: CalmFrame(covered: covered))
        }
    }
}

/// A status chip: mono, a tinted ground (running orange, done green, planned purple).
struct Chip: View {
    enum Tone {
        case running, ok, planned, error, plain
    }

    let text: String
    var tone: Tone = .plain

    var colour: Color {
        switch tone {
        case .running: Palette.orange
        case .ok: Palette.ok
        case .planned: Palette.planned
        case .error: Palette.error
        case .plain: Palette.muted
        }
    }

    var body: some View {
        Text(text)
            .font(Typeface.chip)
            .foregroundStyle(tone == .plain ? Palette.muted : colour)
            .padding(.horizontal, 7)
            .padding(.vertical, 3)
            .background(RoundedRectangle(cornerRadius: Corners.of(6)).fill(colour.opacity(tone == .plain ? 0.1 : 0.16)))
    }
}

/// The orange primary button, the white Send button and the quiet one with a 1 px edge.
struct GaryButtonStyle: ButtonStyle {
    enum Kind {
        case orange, white, quiet
    }

    var kind: Kind = .orange

    func makeBody(configuration: Configuration) -> some View {
        let part: ButtonPart =
            switch kind {
            case .orange: .main
            case .white: .white
            case .quiet: .quiet
            }
        return configuration.label
            .font(Typeface.sans(15, .semibold, relativeTo: .callout))
            .foregroundStyle(part.foreground)
            .padding(.horizontal, 16)
            .padding(.vertical, 11)
            .background { ButtonGround(part: part, corner: 10) }
            .opacity(configuration.isPressed ? 0.75 : 1)
    }
}

/// What a button is: the main one (orange), Send (white), a quiet one, a red one.
enum ButtonPart {
    case main, white, quiet, danger

    /// The colour of its words in the theme's `buttons.style` (the desktop's .ab, .gen rules).
    var foreground: Color {
        foreground(in: Look.shared.paint)
    }

    /// The same in a given paint (Gary's own cards draw in theirs: CardPaint).
    func foreground(in paint: Paint) -> Color {
        let dress = buttonDress(paint.theme)
        switch self {
        case .main: return dress == .outline ? paint.orangeLight : paint.onButton
        case .white: return dress == .outline ? paint.text : paint.onWhite
        case .quiet: return paint.text
        case .danger: return paint.error
        }
    }
}

/// A button's ground in the theme: Gary's own (glass: the gradients and the faint fill with an
/// edge), solid (the panel colour; the main one the flat accent) or outline (an edge only), with
/// the corners `buttons.shape` asks for (round: the theme's radius, pill, square). `paint`: the
/// paint of Gary's own card it is on (nil: the app's).
struct ButtonGround: View {
    let part: ButtonPart
    /// The corner in Gary's own theme.
    var corner: CGFloat = 10
    var paint: Paint? = nil

    var body: some View {
        let p = paint ?? Look.shared.paint
        let theme = p.theme
        let line2 = p.tint.opacity(0.13)
        let shape = RoundedRectangle(cornerRadius: CGFloat(buttonCorner(Double(corner), theme)))
        switch buttonDress(theme) {
        case .glass:
            switch part {
            case .main:
                shape.fill(LinearGradient(colors: [p.orangeLight, p.buttonEnd], startPoint: .top, endPoint: .bottom))
            case .white:
                shape.fill(LinearGradient(colors: [p.hi, p.whiteEnd], startPoint: .top, endPoint: .bottom))
            case .quiet:
                shape.fill(p.hi.opacity(0.06))
                    .overlay(shape.strokeBorder(line2, lineWidth: 1))
            case .danger:
                shape.fill(p.error.opacity(0.06))
                    .overlay(shape.strokeBorder(p.error.opacity(0.35), lineWidth: 1))
            }
        case .solid:
            switch part {
            case .main: shape.fill(p.orange)
            case .white: shape.fill(p.hi)
            case .quiet, .danger: shape.fill(p.panel)
            }
        case .outline:
            switch part {
            case .main: shape.strokeBorder(p.orange, lineWidth: 1.5)
            case .white, .quiet: shape.strokeBorder(p.text.opacity(0.3), lineWidth: 1)
            case .danger: shape.strokeBorder(p.error.opacity(0.35), lineWidth: 1)
            }
        }
    }
}

/// A button on Gary's own card (the approval's Deny, the preview bar, the Remove question): the
/// app's button in the card's ink. In Gary's own theme it is exactly GaryButtonStyle (or the
/// Themes page's small one, `small`).
struct CardButtonStyle: ButtonStyle {
    let paint: Paint
    var part: ButtonPart = .quiet
    var small = false

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(Typeface.sans(small ? 14 : 15, .semibold, relativeTo: .callout))
            .foregroundStyle(part.foreground(in: paint))
            .padding(.horizontal, small ? 13 : 16)
            .padding(.vertical, small ? 0 : 11)
            .frame(minHeight: small ? 36 : nil)
            .background { ButtonGround(part: part, corner: small ? 9 : 10, paint: paint) }
            .opacity(configuration.isPressed ? 0.75 : 1)
    }
}

/// Where a card of Gary's in the chat's transcript can be read now, in the screen's (global)
/// coordinates: the scroll view less its bars, the composer and the keyboard (ChatView). Nil
/// where a card is not in a scrolling list (voice mode's panel).
private struct CardAreaKey: EnvironmentKey {
    static var defaultValue: CGRect? { nil }
}

extension EnvironmentValues {
    var cardArea: CGRect? {
        get { self[CardAreaKey.self] }
        set { self[CardAreaKey.self] = newValue }
    }
}

extension View {
    /// The ground of Gary's own card: the warm glass it always had while the app wears exactly
    /// Gary's own theme, else an opaque ground of its own (no glass, no picture through it) with
    /// a hairline edge, and the card's light or dark for what iOS draws in it.
    @ViewBuilder
    func garyCardGround(_ ink: CardPaint, _ radius: CGFloat = 14, tint: Color, strength: Double = 0.18) -> some View {
        let corner = Corners.of(radius)
        if ink.glass {
            self.garyGlass(radius, tint: tint, strength: strength)
        } else {
            self
                .background(RoundedRectangle(cornerRadius: corner).fill(ink.ground))
                .overlay(RoundedRectangle(cornerRadius: corner).strokeBorder(ink.paint.tint.opacity(0.13), lineWidth: 1))
                .environment(\.colorScheme, ink.scheme)
        }
    }
}

/// A small heading over a group: uppercase-free, dim, medium weight.
struct SectionLabel: View {
    let text: String

    var body: some View {
        Text(text)
            .font(Typeface.label)
            .foregroundStyle(Palette.dim)
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityAddTraits(.isHeader)
    }
}
