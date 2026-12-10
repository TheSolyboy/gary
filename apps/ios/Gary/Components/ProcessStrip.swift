import GaryKit
import SwiftUI

/// Gary's background tasks in this chat, just above the message field: one line with what
/// runs (or the one that just ended), and on a tap the list, each with Stop while it runs.
/// Ended ones stay for a minute so their result is seen.
struct ProcessStrip: View {
    let chat: ChatModel
    @State private var open = false
    /// The task whose Stop asks first (while a theme's picture is worn: Look.asksFirst).
    @State private var stopping: BackgroundProcess?

    var body: some View {
        TimelineView(.periodic(from: .now, by: 1)) { context in
            let shown = chat.processes.filter { $0.shown(now: context.date) }
                .sorted { ($0.running ? 0 : 1, -$0.started) < ($1.running ? 0 : 1, -$1.started) }
            if !shown.isEmpty {
                VStack(alignment: .leading, spacing: 6) {
                    Button {
                        withAnimation(.snappy(duration: 0.25)) { open.toggle() }
                    } label: {
                        summary(shown, now: context.date)
                    }
                    .buttonStyle(.plain)
                    .accessibilityIdentifier("processes-strip")
                    if open {
                        ForEach(shown) { process in
                            row(process, now: context.date)
                        }
                    }
                }
                .padding(.horizontal, 12)
                .padding(.vertical, 8)
                .garyCard(12, selected: false)
                .transition(.opacity.combined(with: .move(edge: .bottom)))
            }
        }
        // stopping a task cannot be taken back: with a theme's picture under the app, iOS asks
        .confirmationDialog(
            "Stop this task?", isPresented: Binding(get: { stopping != nil }, set: { if !$0 { stopping = nil } }),
            titleVisibility: .visible, presenting: stopping
        ) { process in
            Button("Stop", role: .destructive) {
                stopping = nil
                Task { await chat.killProcess(process) }
            }
        } message: { process in
            Text(process.command)
        }
    }

    private func summary(_ shown: [BackgroundProcess], now: Date) -> some View {
        let running = shown.filter(\.running)
        let first = running.first ?? shown[0]
        return HStack(spacing: 8) {
            dot(first)
            if running.count > 1 {
                Text("\(running.count) background tasks")
                    .font(Typeface.sans(13, .semibold, relativeTo: .footnote))
            } else {
                Text(first.shortCommand)
                    .font(Typeface.mono(12, relativeTo: .footnote))
                    .lineLimit(1)
                    .truncationMode(.middle)
            }
            Spacer(minLength: 4)
            Text(status(first, now: now))
                .font(Typeface.chip)
                .foregroundStyle(first.running ? Palette.orangeLight : (first.failed ? Palette.error : Palette.dim))
            Image(systemName: open ? "chevron.down" : "chevron.up")
                .font(.system(size: 10, weight: .semibold))
                .foregroundStyle(Palette.dim)
        }
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
        .accessibilityLabel(running.isEmpty ? "Background task ended" : "\(running.count) background tasks running")
    }

    private func row(_ process: BackgroundProcess, now: Date) -> some View {
        HStack(spacing: 8) {
            dot(process)
            Text(process.shortCommand)
                .font(Typeface.mono(12, relativeTo: .footnote))
                .foregroundStyle(Palette.muted)
                .lineLimit(1)
                .truncationMode(.middle)
            Spacer(minLength: 4)
            Text(status(process, now: now))
                .font(Typeface.chip)
                .foregroundStyle(process.failed ? Palette.error : Palette.dim)
            if process.running {
                Button {
                    if Look.shared.asksFirst {
                        stopping = process
                    } else {
                        Task { await chat.killProcess(process) }
                    }
                } label: {
                    Image(systemName: "stop.fill").font(.system(size: 10))
                }
                .buttonStyle(GaryButtonStyle(kind: .quiet))
                .accessibilityLabel("Stop \(process.shortCommand)")
            }
        }
    }

    private func dot(_ process: BackgroundProcess) -> some View {
        Circle()
            .fill(process.running ? Palette.orange : (process.failed ? Palette.error : Palette.dim))
            .frame(width: 7, height: 7)
    }

    private func status(_ process: BackgroundProcess, now: Date) -> String {
        let time = duration(process.seconds(now: now))
        if process.running { return time }
        if process.state == "killed" { return "stopped" }
        return "exit \(process.exitCode ?? 0) · \(time)"
    }
}
