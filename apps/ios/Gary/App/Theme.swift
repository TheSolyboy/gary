import GaryKit
import SwiftUI
import UIKit

// Gary's look on the phone (docs/design/STYLE.md): warm dark ground with orange light behind the
// content, glass tinted warm, Plus Jakarta Sans for words, Geist Mono for times and commands and
// the dot-matrix face for counts. Every colour and font the screens use comes from here; the
// pixel layer (dithered glows, dot-matrix numbers, the hold) is Components/Pixel.swift.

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

enum Palette {
    static let ground = Color(hex: 0x0d0a08)
    static let orange = Color(hex: 0xf2902b)
    static let orangeLight = Color(hex: 0xffb35c)
    static let text = Color(hex: 0xefe9e3)
    static let muted = Color(hex: 0x9a9089)
    static let dim = Color(hex: 0x6d655f)
    static let line = Color(red: 1, green: 236 / 255, blue: 220 / 255, opacity: 0.08)
    static let line2 = Color(red: 1, green: 236 / 255, blue: 220 / 255, opacity: 0.13)
    static let ok = Color(hex: 0x5bd68a)
    static let planned = Color(hex: 0x8f78f0)
    static let error = Color(hex: 0xf06a4f)
    /// A link in a composer: blue, the one place the eye expects it.
    static let link = Color(hex: 0x6cb1ff)
    static let dotEmpty = Color(white: 1, opacity: 0.06)
    static let dotFull = Color(hex: 0xb9671f)

    /// The orange button: "New chat", the main action on a screen.
    static var orangeButton: LinearGradient {
        LinearGradient(colors: [Color(hex: 0xffb35c), Color(hex: 0xef8a24)], startPoint: .top, endPoint: .bottom)
    }
    /// The white button: Send.
    static var whiteButton: LinearGradient {
        LinearGradient(colors: [.white, Color(hex: 0xd9d3cd)], startPoint: .top, endPoint: .bottom)
    }

    static func agent(_ agent: Agent) -> Color {
        Color(hexString: agent.colour) ?? orange
    }
}

enum Weight {
    case regular, medium, semibold, bold
}

enum Typeface {
    /// Plus Jakarta Sans, scaled with Dynamic Type like `style`.
    static func sans(_ size: CGFloat, _ weight: Weight = .regular, relativeTo style: Font.TextStyle = .body)
        -> Font
    {
        let name =
            switch weight {
            case .regular: "PlusJakartaSans-Regular"
            case .medium: "PlusJakartaSans-Medium"
            case .semibold: "PlusJakartaSans-SemiBold"
            case .bold: "PlusJakartaSans-Bold"
            }
        return .custom(name, size: size, relativeTo: style)
    }

    /// Geist Mono, for numbers, times, commands and status chips.
    static func mono(_ size: CGFloat, _ weight: Weight = .regular, relativeTo style: Font.TextStyle = .body)
        -> Font
    {
        .custom(weight == .regular ? "GeistMono-Regular" : "GeistMono-Medium", size: size, relativeTo: style)
    }

    static let title = sans(30, .regular, relativeTo: .largeTitle)
    static let headline = sans(17, .semibold, relativeTo: .headline)
    static let body = sans(16, .regular, relativeTo: .body)
    static let callout = sans(15, .regular, relativeTo: .callout)
    static let small = sans(13, .regular, relativeTo: .footnote)
    static let label = sans(12, .medium, relativeTo: .caption)
    static let chip = mono(11.5, .medium, relativeTo: .caption2)
    static let code = mono(13.5, .regular, relativeTo: .footnote)

    /// `body` for UIKit (the composer's text view), scaled with Dynamic Type the same way.
    static var bodyUI: UIFont {
        let base = UIFont(name: "PlusJakartaSans-Regular", size: 16) ?? .systemFont(ofSize: 16)
        return UIFontMetrics(forTextStyle: .body).scaledFont(for: base)
    }
}

/// The ground every screen stands on: dark, with warm light behind the content. Without
/// something behind it glass looks flat, so it is always there. The light is drawn as
/// ordered-dither pixels that drift (DitherGlow). In the chat the pixels are out at the edges
/// only: they keep out of `calm` (the transcript) and thin out around it, so text is never read
/// on top of them (the desktop's `data-calm`).
struct GaryBackground: View {
    /// A sheet is over this screen: the glow holds its frame.
    var covered = false
    /// What the glow keeps out of, in the screen's (global) coordinates.
    var calm: [CGRect] = []

    var body: some View {
        ZStack {
            Palette.ground
            DitherGlow(field: .screen, covered: covered, calm: calm)
        }
        .ignoresSafeArea()
        .accessibilityHidden(true)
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
    /// Warm glass: iOS 26 Liquid Glass tinted with Gary's orange, with a hairline edge.
    func garyGlass(_ radius: CGFloat = 16, tint: Color = Palette.orange, strength: Double = 0.08) -> some View {
        self
            .glassEffect(.regular.tint(tint.opacity(strength)), in: .rect(cornerRadius: radius))
            .overlay(RoundedRectangle(cornerRadius: radius).strokeBorder(Palette.line, lineWidth: 1))
    }

    /// A flat card for long lists, where glass on every row would be too much.
    func garyCard(_ radius: CGFloat = 14, selected: Bool = false) -> some View {
        self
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
                                        Color(red: 40 / 255, green: 30 / 255, blue: 24 / 255, opacity: 0.55),
                                        Color(red: 24 / 255, green: 18 / 255, blue: 14 / 255, opacity: 0.5),
                                    ], startPoint: .top, endPoint: .bottom)))
            )
            .overlay(
                RoundedRectangle(cornerRadius: radius)
                    .strokeBorder(selected ? Palette.orange.opacity(0.35) : Palette.line, lineWidth: 1))
    }

    /// The screen's ground and Gary's text colour. `covered` while the screen shows a sheet over
    /// itself, so the glow under it stops drawing.
    func garyScreen(covered: Bool = false) -> some View {
        self
            .scrollContentBackground(.hidden)
            .background(GaryBackground(covered: covered))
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
            .background(RoundedRectangle(cornerRadius: 6).fill(colour.opacity(tone == .plain ? 0.1 : 0.16)))
    }
}

/// The orange primary button, the white Send button and the quiet one with a 1 px edge.
struct GaryButtonStyle: ButtonStyle {
    enum Kind {
        case orange, white, quiet
    }

    var kind: Kind = .orange

    func makeBody(configuration: Configuration) -> some View {
        let shape = RoundedRectangle(cornerRadius: 10)
        return configuration.label
            .font(Typeface.sans(15, .semibold, relativeTo: .callout))
            .foregroundStyle(kind == .quiet ? Palette.text : Color(hex: 0x1a120c))
            .padding(.horizontal, 16)
            .padding(.vertical, 11)
            .background {
                switch kind {
                case .orange: shape.fill(Palette.orangeButton)
                case .white: shape.fill(Palette.whiteButton)
                case .quiet:
                    shape.fill(Color.white.opacity(0.06))
                        .overlay(shape.strokeBorder(Palette.line2, lineWidth: 1))
                }
            }
            .opacity(configuration.isPressed ? 0.75 : 1)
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
