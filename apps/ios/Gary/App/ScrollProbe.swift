import SwiftUI

/// What the transcript shows, by the app's own measure, for ScrollTests (`-garyDemo scroll-probe`,
/// a debug build only). A UI test sees a picture now and then and calls an empty list an empty
/// list; this looks twenty times a second at how much of the readable part is covered by messages,
/// so a chat that goes black for a moment, or stays so, is a number.
@MainActor
final class ScrollProbe {
    /// "covered=97 blank=0 worst=150 gap=8 sent=1 bottom=1 rows=20 jumps=0": percent covered now,
    /// for how long less than a fifth has been (ms) and the longest since his last message, the
    /// points between the last row and the composer, whether his newest message can be seen,
    /// whether the chat thinks it is at the bottom, how many rows are laid out, and how often what
    /// is read moved by more than a finger can.
    private var line = ""
    /// The simulator's processes share the Mac's /tmp with the test that reads it.
    static let file = URL(fileURLWithPath: "/tmp/gary-scroll-probe.log")
    private let started = Date()
    private var out: FileHandle?

    private var rows: [String: CGRect] = [:]
    private var area = CGRect.zero
    private var newest: String?
    private var last: String?
    private var filled = false
    private var bottom = true
    private var blankSince: Date?
    private var worst = 0
    private var geometry = ""
    private var beats = 0
    /// Where rows were at the last look, and how often what is read moved by more than a finger can.
    private var before: [String: CGRect] = [:]
    private var jumps = 0
    private var ticking: Task<Void, Never>?

    func watch() {
        try? Data().write(to: Self.file)
        out = try? FileHandle(forWritingTo: Self.file)
        ticking = Task { [weak self] in
            while !Task.isCancelled {
                self?.look()
                try? await Task.sleep(for: .milliseconds(50))
            }
        }
    }

    /// Something that decides where the chat goes, in its place in the account.
    func note(_ what: String) {
        out?.write(Data("# \(Int(Date().timeIntervalSince(started) * 1000)) \(what)\n".utf8))
    }

    private var screen: CGFloat {
        UIApplication.shared.connectedScenes.compactMap { ($0 as? UIWindowScene)?.screen.bounds.height }.first ?? 0
    }

    func row(_ id: String, _ rect: CGRect?) { rows[id] = rect }
    /// The scroll view fills the screen, under its bars, the composer and the keyboard: what can be
    /// read is what its insets leave.
    func scrolled(_ g: ScrollGeometry) {
        // a chat shorter than the screen is held at the bottom by an inset at its top, and iOS may go
        // on telling the one from before the chat came (seen in CI, with the chat drawn as it should
        // be): then the bars are what is left of the screen
        let short = g.contentSize.height < g.containerSize.height
        let top = short ? screen - g.contentInsets.bottom - g.containerSize.height : g.contentInsets.top
        area = CGRect(x: 0, y: top, width: g.containerSize.width, height: g.containerSize.height)
        geometry =
            "off=\(Int(g.contentOffset.y)) size=\(Int(g.contentSize.height)) shown=\(Int(g.containerSize.height)) "
            + "top=\(Int(g.contentInsets.top)) under=\(Int(g.contentInsets.bottom))"
    }

    /// What the chat holds now: its last row, his newest message, and whether it thinks it is at
    /// the bottom.
    func chat(last: String?, newest: String?, filled: Bool, bottom: Bool) {
        if newest != self.newest { worst = 0 }
        self.last = last
        self.newest = newest
        self.filled = filled
        self.bottom = bottom
    }

    private func look() {
        guard area.height > 0 else { return }
        let covered = rows.values.reduce(CGFloat(0)) { sum, rect in
            sum + max(0, min(rect.maxY, area.maxY) - max(rect.minY, area.minY))
        }
        let share = covered / area.height
        let seen = rows.filter { $0.value.maxY > area.minY && $0.value.minY < area.maxY }
        if !before.isEmpty, !seen.isEmpty, !seen.contains(where: { id, rect in before[id].map { abs($0.minY - rect.minY) < 500 } ?? false }) {
            jumps += 1
        }
        before = rows
        let now = Date()
        if filled, share < 0.2 {
            if blankSince == nil { blankSince = now }
        } else {
            blankSince = nil
        }
        let blank = blankSince.map { Int(now.timeIntervalSince($0) * 1000) } ?? 0
        worst = max(worst, blank)
        let gap = last.flatMap { rows[$0] }.map { String(Int((area.maxY - $0.maxY).rounded())) } ?? "none"
        let sent = newest.flatMap { rows[$0] }.map { $0.maxY > area.minY + 8 && $0.minY < area.maxY - 8 } ?? false
        let next =
            "covered=\(Int(share * 100)) blank=\(blank) worst=\(worst) gap=\(gap) sent=\(sent ? 1 : 0) "
            + "bottom=\(bottom ? 1 : 0) rows=\(rows.count) jumps=\(jumps) \(geometry)"
        beats += 1
        guard next != line || beats % 40 == 0 else { return }
        line = next
        out?.write(Data("t=\(Int(now.timeIntervalSince(started) * 1000)) \(next)\n".utf8))
    }
}

/// A row of the transcript, measured for the probe; nothing without one.
struct ProbedRow: ViewModifier {
    let probe: ScrollProbe?
    let id: String

    func body(content: Content) -> some View {
        if let probe {
            content
                .onGeometryChange(for: CGRect.self) { $0.frame(in: .global) } action: { probe.row(id, $0) }
                .onDisappear { probe.row(id, nil) }
        } else {
            content
        }
    }
}
