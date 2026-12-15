import GaryKit
import SwiftUI

/// The context meter, in the dot matrix of the desktop's DotMeter: 24 columns of 6 cells, filled
/// from the left as the chat uses its window, and a mark column where compaction starts. Drawn
/// in one pass; the colours are read by the caller, so a theme change redraws it.
struct ContextDots: View {
    /// What the chat uses of its window, 0 to 1.
    let share: Double
    /// The mark, in whole percent; nil draws none.
    let mark: Int?
    /// A finger is on the meter: the mark is drawn at full strength.
    let pressed: Bool
    var columns = 24
    var rows = 6

    var body: some View {
        let empty = Palette.dotEmpty
        let full = Palette.dotFull
        let light = Palette.orangeLight
        let markColor = pressed ? Palette.orange : Palette.hi.opacity(0.16)
        // where the mark runs through lit cells it stays visible: a lighter column
        let markOver = pressed ? Palette.orangeLight : Palette.hi.opacity(0.7)
        let lit = filledCells(share: share, columns: columns, rows: rows)
        let at = mark.map { markColumn(percent: $0, columns: columns) } ?? -1
        let cols = columns
        let rowCount = rows
        Canvas { context, size in
            let gap: CGFloat = 3
            let cell = (size.width - gap * CGFloat(cols - 1)) / CGFloat(cols)
            let top = (size.height - (cell * CGFloat(rowCount) + gap * CGFloat(rowCount - 1))) / 2
            for column in 0..<cols {
                for row in 0..<rowCount {
                    let index = column * rowCount + row
                    let on = index < lit
                    let edge = on && index >= lit - rowCount
                    let mark = column == at
                    let color = on ? (mark ? markOver : (edge ? light : full)) : (mark ? markColor : empty)
                    let rect = CGRect(
                        x: CGFloat(column) * (cell + gap),
                        y: top + CGFloat(rowCount - 1 - row) * (cell + gap),
                        width: cell, height: cell)
                    context.fill(Path(roundedRect: rect, cornerRadius: 1.5), with: .color(color))
                }
            }
        }
    }
}

/// The "Context" part of the chat's sheet: how much of the window is used, the meter with its
/// mark, the way to move the mark, and Compact now. A press or a drag on the meter sets where
/// compaction starts, for every chat (it is the config's `compression.threshold`), and is saved
/// when the finger lifts. Nothing is compacted by moving the mark: a chat that is over it is told
/// so, and is compacted with its next message.
struct ContextSection: View {
    @Bindable var chat: ChatModel
    @Environment(AppModel.self) private var app
    /// The level being set (a press, a drag or VoiceOver's steps) and not yet saved, or being
    /// saved: shown instead of the saved one until the daemon has answered.
    @State private var unsaved: Int?
    @State private var touching = false
    /// Whether a drag that began is across the meter (it sets) or along the list (it scrolls).
    @State private var across: Bool?
    @State private var saving = false
    @State private var problem: String?
    @State private var saved = 0
    @State private var debounce: Task<Void, Never>?

    private var settings: CompressionSettings? { app.config?.compression }
    private var window: Int? { chat.session?.contextWindow }
    private var tokens: Int? { chat.transcript.contextTokens ?? chat.session?.contextTokens }
    private var bounds: ThresholdBounds { settings?.bounds ?? ThresholdBounds() }
    private var canSet: Bool { (settings?.enabled ?? false) && (window ?? 0) > 0 }
    private var off: Bool { settings?.enabled == false }

    /// The mark in whole percent: the one being set, else this chat's own (`compact_at` of the
    /// session), else the config's.
    private var percent: Int? {
        if let unsaved { return unsaved }
        if let at = chat.session?.compactAt, let window, window > 0 {
            return Int((Double(at) / Double(window) * 100).rounded())
        }
        return settings?.percent
    }

    private var share: Double {
        guard let tokens, let window, window > 0 else { return 0 }
        return Double(tokens) / Double(window)
    }

    var body: some View {
        Section {
            usedRow
            meterRow
            notes
            compactRow
        } header: {
            Text("Context")
        } footer: {
            if canSet { Text("Press or drag the meter to choose where compaction starts, for every chat.") }
        }
        .listRowBackground(Palette.hi.opacity(0.05))
        .sensoryFeedback(.selection, trigger: unsaved.map { markColumn(percent: $0) }) { _, new in new != nil }
        .sensoryFeedback(.impact(weight: .light), trigger: saved)
        .onAppear { demo() }
    }

    // --- rows ------------------------------------------------------------------------------

    @ViewBuilder
    private var usedRow: some View {
        if let tokens {
            HStack {
                Text("In use").font(Typeface.callout)
                Spacer()
                Text("\(compactNumber(tokens)) tokens")
                    .font(Typeface.mono(13, relativeTo: .footnote))
                    .foregroundStyle(Palette.muted)
            }
        }
    }

    private var meterRow: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .firstTextBaseline) {
                Text(label).font(Typeface.small).foregroundStyle(Palette.muted)
                Spacer()
                if let percent {
                    Text("\(percent)%")
                        .font(Typeface.dot(touching ? 30 : 20, relativeTo: .title3))
                        .foregroundStyle(touching ? Palette.orangeLight : Palette.muted)
                        .accessibilityHidden(true)
                }
            }
            GeometryReader { proxy in
                ContextDots(share: share, mark: percent, pressed: touching)
                    .contentShape(Rectangle())
                    .simultaneousGesture(drag(width: proxy.size.width))
                    .simultaneousGesture(tap(width: proxy.size.width))
            }
            .frame(height: 84)
            .accessibilityElement()
            .accessibilityLabel("Compaction threshold")
            .accessibilityValue(percent.map { "\($0) percent of the context window" } ?? "not known")
            .accessibilityHint(canSet ? "Swipe up or down to change where compaction starts." : "")
            .accessibilityAdjustableAction { direction in adjust(direction) }
            .accessibilityIdentifier("compaction-threshold")
        }
        .padding(.vertical, 4)
        .id("context")
    }

    private var label: String {
        if off { return "Compaction is off in the config." }
        if touching { return "Compact at (release to save)" }
        return "Compacts at"
    }

    @ViewBuilder
    private var notes: some View {
        if let words = overNote {
            NoteRow(icon: "info.circle", text: words)
                .accessibilityIdentifier("compaction-over")
        }
        if let problem {
            NoteRow(icon: "exclamationmark.triangle", text: problem, error: true)
                .accessibilityIdentifier("compaction-problem")
        }
    }

    private var overNote: String? {
        guard let percent else { return nil }
        return overTheMarkNote(
            enabled: !off, due: chat.session?.compactDue, previewing: unsaved != nil, tokens: tokens,
            window: window, percent: percent, compactAt: chat.session?.compactAt)
    }

    private var compactRow: some View {
        Button {
            Task { await chat.compact() }
        } label: {
            if chat.compacting {
                HStack(spacing: 8) {
                    ProgressView().tint(Palette.orange)
                    Text("Compacting…")
                }
            } else {
                Label("Compact now", systemImage: "arrow.down.right.and.arrow.up.left")
            }
        }
        .disabled(chat.transcript.running || chat.compacting)
        .accessibilityIdentifier("compact-now")
    }

    // --- pressing and dragging -----------------------------------------------------------------

    private func tap(width: CGFloat) -> some Gesture {
        SpatialTapGesture().onEnded { value in
            guard canSet else { return }
            set(bounds.percent(x: value.location.x, width: width))
            flushSoon()
        }
    }

    private func drag(width: CGFloat) -> some Gesture {
        DragGesture(minimumDistance: 6)
            .onChanged { value in
                guard canSet else { return }
                if across == nil { across = abs(value.translation.width) >= abs(value.translation.height) }
                guard across == true else { return }
                touching = true
                set(bounds.percent(x: value.location.x, width: width))
            }
            .onEnded { _ in
                let moved = across == true
                across = nil
                touching = false
                if moved && canSet { flushSoon() }
            }
    }

    private func set(_ percent: Int) {
        problem = nil
        if unsaved != percent { unsaved = percent }
    }

    private func adjust(_ direction: AccessibilityAdjustmentDirection) {
        guard canSet, let now = unsaved ?? percent else { return }
        switch direction {
        case .increment: set(bounds.step(now, by: 1))
        case .decrement: set(bounds.step(now, by: -1))
        @unknown default: return
        }
        // each step is announced; the save waits until the steps stop
        debounce?.cancel()
        debounce = Task { @MainActor in
            try? await Task.sleep(for: .seconds(0.8))
            guard !Task.isCancelled else { return }
            await flush()
        }
    }

    private func flushSoon() {
        debounce?.cancel()
        Task { @MainActor in await flush() }
    }

    /// Save the level that was set, and any newer one set while that went on. If Gary refuses,
    /// the mark goes back to where it was and the reason is shown.
    private func flush() async {
        guard !saving else { return }
        saving = true
        defer { saving = false }
        var changed = false
        while let value = unsaved {
            if value == settings?.percent {
                unsaved = nil
                break
            }
            let changes: [String: JSONValue] = ["compression": .object(["threshold": .number(Double(value) / 100)])]
            let ok = await app.changeConfig(changes)
            if ok {
                changed = true
            } else {
                problem = app.configProblem ?? "Gary did not take that."
                unsaved = nil
                break
            }
            if unsaved == value { unsaved = nil }
        }
        if changed {
            await chat.refreshSession()
            saved += 1
        }
    }

    /// The states the screenshots show (see apps/ios/ci/screenshots.sh).
    private func demo() {
        guard unsaved == nil, !saving else { return }
        switch app.launch.demo {
        case "context-drag":
            // a finger on the meter at 35 percent, not let go
            unsaved = 35
            touching = true
        case "context-save":
            // the mark moved to 30 percent and saved, as a lifted finger does
            unsaved = 30
            Task { @MainActor in await flush() }
        default:
            break
        }
    }
}
