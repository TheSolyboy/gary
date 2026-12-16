import GaryKit
import SwiftUI

// Auto (docs/design/auto.md, API 34): the switch over the message box, and the usage split.

/// Over the message box of a chat in Auto: who answers this one message. Auto lets the fast model
/// decide; Smart and Fast overrule it for this message, and it goes back to Auto after sending.
struct AutoSwitch: View {
    @Bindable var chat: ChatModel

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Picker("Who answers this message", selection: $chat.pick) {
                ForEach(AutoPick.allCases) { pick in
                    Text(pick.label).tag(pick)
                }
            }
            .pickerStyle(.segmented)
            .accessibilityIdentifier("auto-pick")
            if let hint = chat.pick.hint {
                Text(hint)
                    .font(Typeface.chip)
                    .foregroundStyle(Palette.muted)
                    .accessibilityIdentifier("auto-pick-hint")
            }
        }
    }
}

/// Home's usage card for Auto: how many messages the fast model answered alone, how many it
/// handed over, and the tokens of each model; for the week or the month. Messages and tokens,
/// never prices (the plans are quota).
struct AutoUsageCard: View {
    let usage: AutoUsage
    @State private var month = false

    var body: some View {
        let period = month ? usage.month : usage.week
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .firstTextBaseline) {
                SectionLabel(text: "Auto")
                Spacer()
                Picker("Period", selection: $month) {
                    Text("Week").tag(false)
                    Text("Month").tag(true)
                }
                .pickerStyle(.segmented)
                .frame(maxWidth: 170)
                .accessibilityIdentifier("auto-usage-period")
            }
            let lines = autoUsageLines(period)
            if lines.isEmpty {
                Text(month ? "No message went through Auto this month yet." : "No message went through Auto this week yet.")
                    .font(Typeface.small)
                    .foregroundStyle(Palette.muted)
            } else {
                ForEach(lines.indices, id: \.self) { index in
                    HStack(alignment: .firstTextBaseline) {
                        Text(lines[index].title).font(Typeface.small).foregroundStyle(Palette.muted)
                        Spacer(minLength: 8)
                        Text(lines[index].value).font(Typeface.mono(13, .medium, relativeTo: .footnote))
                    }
                }
                Text("The messages the fast model answered alone never reached the smart model.")
                    .font(Typeface.chip)
                    .foregroundStyle(Palette.dim)
            }
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .garyGlass(16)
        .accessibilityIdentifier("usage-auto")
    }
}
