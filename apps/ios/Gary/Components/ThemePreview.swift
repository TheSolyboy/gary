import GaryKit
import SwiftUI

/// A theme's live preview: a sliver of the app (a bit of rail, a glass panel with a heading, text
/// and muted text, status chips, a row of dot-chart cells, the main button and a link) drawn from
/// that theme's own values only (GaryKit PreviewPaint), never from the look the app wears, so
/// twenty cards show twenty looks at once. The same picture as the desktop's
/// components/ThemePreview.tsx and the website's gallery, so a theme looks the same everywhere.
/// It is a picture: fixed sizes, one label for VoiceOver.
struct ThemePreviewView: View {
    let theme: Theme?
    let name: String
    var height: CGFloat = 148

    var body: some View {
        if let theme {
            picture(PreviewPaint(theme))
                .frame(height: height)
                .accessibilityElement(children: .ignore)
                .accessibilityLabel("A preview of the theme \(name), drawn from its own colours")
                .accessibilityAddTraits(.isImage)
        } else {
            Text("No preview")
                .font(Typeface.small)
                .foregroundStyle(Palette.muted)
                .frame(maxWidth: .infinity)
                .frame(height: height)
                .background(RoundedRectangle(cornerRadius: Corners.of(10)).fill(Palette.hi.opacity(0.03)))
                .overlay(RoundedRectangle(cornerRadius: Corners.of(10)).strokeBorder(Palette.line, lineWidth: 1))
        }
    }

    private func picture(_ paint: PreviewPaint) -> some View {
        let c = paint.theme.colors
        let bg = colour(c.bg)
        let text = colour(c.text)
        let line = text.opacity(paint.lineAlpha)
        let control = CGFloat(paint.controlRadius)
        // the frame's own corner follows the app's card radius, like the desktop's .thm-pv
        let outer = RoundedRectangle(cornerRadius: Corners.of(10))
        return ZStack {
            bg
            PreviewGlow(colour: colour(c.glow).opacity(paint.glowAlpha))
                .opacity(paint.glow)
            HStack(alignment: .top, spacing: 9) {
                rail(paint, line: line, control: control)
                panel(paint, line: line, control: control)
            }
            .padding(10)
        }
        .clipShape(outer)
        .overlay(outer.strokeBorder(line, lineWidth: 1))
    }

    private func rail(_ paint: PreviewPaint, line: Color, control: CGFloat) -> some View {
        let c = paint.theme.colors
        let accent = colour(c.accent)
        return VStack(spacing: 7) {
            ForEach(0..<4, id: \.self) { index in
                let on = index == 1
                RoundedRectangle(cornerRadius: control)
                    .fill(on ? accent.opacity(paint.tintAlpha) : Color.clear)
                    .overlay(RoundedRectangle(cornerRadius: control).strokeBorder(on ? accent : line, lineWidth: 1))
                    .overlay(
                        RoundedRectangle(cornerRadius: min(control, 2))
                            .fill(on ? colour(c.accent2) : colour(c.dim))
                            .frame(width: 8, height: 8)
                    )
                    .frame(width: 22, height: 22)
                    .shadow(color: on ? accent.opacity(paint.tintAlpha) : .clear, radius: 6)
            }
            Spacer(minLength: 0)
        }
        .padding(.top, 2)
    }

    private func panel(_ paint: PreviewPaint, line: Color, control: CGFloat) -> some View {
        let c = paint.theme.colors
        let card = RoundedRectangle(cornerRadius: CGFloat(paint.cardRadius))
        return VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .firstTextBaseline) {
                Text("This morning").font(face(paint.sansFace, 12.5, .semibold)).foregroundStyle(colour(c.text))
                Spacer(minLength: 8)
                Text("12").font(face(paint.displayFace, 15, .bold)).foregroundStyle(colour(c.accent2))
            }
            Text("Read 12 pages, saved 3 memories.")
                .font(face(paint.sansFace, 11.5, .regular)).foregroundStyle(colour(c.text)).lineLimit(1)
            Text("Next run 07:30, market brief")
                .font(face(paint.monoFace, 10.5, .regular)).foregroundStyle(colour(c.muted)).lineLimit(1)
            HStack(spacing: 4) {
                chip("done", c.ok, paint, control)
                chip("queued", c.wait, paint, control)
                chip("failed", c.err, paint, control)
            }
            .padding(.top, 1)
            HStack(spacing: 3) {
                ForEach(Array(PreviewPaint.dots.enumerated()), id: \.offset) { _, level in
                    RoundedRectangle(cornerRadius: min(control, 2))
                        .fill(level == 5 ? colour(c.accent2) : colour(c.accent).opacity(PreviewPaint.dotAlpha(level)))
                        .frame(height: 7)
                }
            }
            Spacer(minLength: 0)
            HStack(spacing: 10) {
                Text("Approve")
                    .font(face(paint.sansFace, 11, .semibold))
                    .foregroundStyle(Color(rgb: paint.onAccent))
                    .padding(.horizontal, 10)
                    .frame(height: 22)
                    .background(RoundedRectangle(cornerRadius: control).fill(colour(c.accent)))
                Text("See details")
                    .font(face(paint.sansFace, 11, .regular))
                    .foregroundStyle(colour(c.link))
                    .underline()
            }
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 8)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .background(card.fill(colour(c.panel).opacity(paint.glassAlpha)))
        .overlay(card.strokeBorder(line, lineWidth: 1))
    }

    private func chip(_ word: String, _ hex: String, _ paint: PreviewPaint, _ control: CGFloat) -> some View {
        Text(word)
            .font(face(paint.monoFace, 10, .regular))
            .foregroundStyle(colour(hex))
            .padding(.horizontal, 6)
            .padding(.vertical, 1)
            .background(RoundedRectangle(cornerRadius: control).fill(colour(hex).opacity(paint.tintAlpha)))
    }

    private func colour(_ hex: String) -> Color {
        Color(rgb: RGB(hex: hex))
    }

    /// One of PreviewPaint's faces at a fixed size (the preview is a picture).
    private func face(_ name: String, _ size: CGFloat, _ weight: Weight) -> Font {
        switch name {
        case "system": return .system(size: size, weight: weight.system)
        case "serif": return .system(size: size, weight: weight.system, design: .serif)
        case "mono-system": return .system(size: size, weight: weight.system, design: .monospaced)
        case "mono-geist": return .custom(weight == .regular ? "GeistMono-Regular" : "GeistMono-Medium", fixedSize: size)
        case "doto": return .custom("Doto-Black", fixedSize: size)
        default:
            let file =
                switch weight {
                case .regular: "PlusJakartaSans-Regular"
                case .medium: "PlusJakartaSans-Medium"
                case .semibold: "PlusJakartaSans-SemiBold"
                case .bold: "PlusJakartaSans-Bold"
                }
            return .custom(file, fixedSize: size)
        }
    }
}

/// The preview's light: two soft glows in the theme's glow colour (top right, bottom left), the
/// second layer dithered through a 2 px checker, as the desktop's preview draws it.
private struct PreviewGlow: View {
    let colour: Color

    var body: some View {
        let tint = colour
        ZStack {
            glows(tint).opacity(0.45)
            glows(tint).mask { Checker() }
        }
        .allowsHitTesting(false)
    }

    private func glows(_ tint: Color) -> some View {
        GeometryReader { proxy in
            let size = proxy.size
            ZStack {
                RadialGradient(
                    colors: [tint, .clear], center: UnitPoint(x: 0.72, y: -0.12), startRadius: 0,
                    endRadius: max(size.width, size.height) * 0.62)
                RadialGradient(
                    colors: [tint, .clear], center: UnitPoint(x: -0.04, y: 1.12), startRadius: 0,
                    endRadius: max(size.width, size.height) * 0.45)
            }
        }
    }
}

/// Every other 2 px square: the dither of the preview's light.
private struct Checker: View {
    var body: some View {
        Canvas { context, size in
            var path = Path()
            let cell: CGFloat = 2
            var y: CGFloat = 0
            var row = 0
            while y < size.height {
                var x: CGFloat = row % 2 == 0 ? 0 : cell
                while x < size.width {
                    path.addRect(CGRect(x: x, y: y, width: cell, height: cell))
                    x += cell * 2
                }
                y += cell
                row += 1
            }
            context.fill(path, with: .color(.black))
        }
    }
}
