import GaryKit
import SwiftUI

// Moved from Home (gone in round 2): Settings shows them under "Claude plan".

/// The Claude subscription's windows (5 hours, the week), as Anthropic counts them.
struct PlanCard: View {
    let windows: [PlanWindow]

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            SectionLabel(text: "Claude plan")
            ForEach(windows) { window in
                VStack(alignment: .leading, spacing: 6) {
                    HStack {
                        Text(window.label).font(Typeface.sans(14, .medium, relativeTo: .subheadline))
                        Spacer()
                        Text("\(Int(window.percent.rounded()))%")
                            .font(Typeface.mono(14, .medium, relativeTo: .subheadline))
                            .foregroundStyle(window.percent >= 85 ? Palette.error : Palette.orangeLight)
                    }
                    DotBar(fraction: min(max(window.percent / 100, 0), 1))
                    let resets = resetsIn(window.resetsAt)
                    if !resets.isEmpty {
                        Text(resets).font(Typeface.chip).foregroundStyle(Palette.dim)
                    }
                }
            }
        }
        .padding(16)
        .garyGlass(16)
    }
}

struct UsageCard: View {
    let usage: Usage

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .firstTextBaseline) {
                SectionLabel(text: "Tokens this week")
                Text(compactNumber(usage.week?.totalTokens ?? 0))
                    .font(Typeface.mono(16, .medium, relativeTo: .headline))
                    .foregroundStyle(Palette.orangeLight)
            }
            DotChart(values: usage.daily.suffix(7).map(\.totalTokens))
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .garyGlass(16)
    }
}

struct StatusLine: View {
    @Environment(AppModel.self) private var app

    var body: some View {
        if let status = app.status {
            HStack(spacing: 8) {
                Text("Gary \(status.version)")
                if let uptime = status.uptimeSeconds { Text("up \(duration(uptime))") }
                if let rss = status.rssBytes { Text(sizeText(rss)) }
                if !status.runningTurns.isEmpty { Text("\(status.runningTurns.count) running") }
            }
            .font(Typeface.chip)
            .foregroundStyle(Palette.dim)
            .frame(maxWidth: .infinity)
        }
    }
}
