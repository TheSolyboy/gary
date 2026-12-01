import SwiftUI

/// A bar in the dot matrix: square cells, filled from the left (STYLE.md: 6 px cells, 3 px gaps,
/// empty white at 6%, filled #b9671f, the one in focus in the light orange with a glow).
struct DotBar: View {
    /// 0 to 1.
    let fraction: Double
    var cells = 24
    var size: CGFloat = 6
    var gap: CGFloat = 3

    var body: some View {
        let filled = Int((fraction * Double(cells)).rounded())
        HStack(spacing: gap) {
            ForEach(0..<cells, id: \.self) { index in
                RoundedRectangle(cornerRadius: 1)
                    .fill(index < filled ? (index == filled - 1 ? Palette.orangeLight : Palette.dotFull) : Palette.dotEmpty)
                    .frame(width: size, height: size)
                    .shadow(color: index == filled - 1 ? Palette.orange.opacity(0.7) : .clear, radius: 3)
            }
        }
        .accessibilityElement()
        .accessibilityLabel("\(Int((fraction * 100).rounded())) percent")
    }
}

/// Columns of dots, one per day, tallest the busiest; the last column (today) lit.
struct DotChart: View {
    let values: [Int]
    var rows = 8
    var size: CGFloat = 6
    var gap: CGFloat = 3

    var body: some View {
        let top = max(values.max() ?? 0, 1)
        HStack(alignment: .bottom, spacing: gap * 2) {
            ForEach(Array(values.enumerated()), id: \.offset) { index, value in
                let lit = value == 0 ? 0 : max(1, Int((Double(value) / Double(top) * Double(rows)).rounded()))
                VStack(spacing: gap) {
                    ForEach((0..<rows).reversed(), id: \.self) { row in
                        RoundedRectangle(cornerRadius: 1)
                            .fill(
                                row < lit
                                    ? (index == values.count - 1 ? Palette.orangeLight : Palette.dotFull)
                                    : Palette.dotEmpty
                            )
                            .frame(width: size, height: size)
                    }
                }
            }
        }
        .accessibilityHidden(true)
    }
}
