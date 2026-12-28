import SwiftUI
import UIKit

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

    private var places: [String: Place] = [:]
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

    /// A row's own view, behind it: where it is, is asked when it is looked for. What SwiftUI tells
    /// of a row's place can be of a step on the way: older messages laid out, and the chat not yet
    /// moved by as much (told so once in CI, while the screen showed no such thing).
    final class Place { weak var view: UIView? }

    func row(_ id: String, _ view: UIView) {
        let place = Place()
        place.view = view
        places[id] = place
    }

    func gone(_ id: String, _ view: UIView) {
        if places[id]?.view == nil || places[id]?.view === view { places[id] = nil }
    }

    /// Where messages can be read on the screen: between the bars, the composer and the keyboard, as
    /// it is laid out. Not from the scroll view's insets: a short chat has one of its own at the
    /// top, and iOS may go on telling an old one.
    func readable(_ rect: CGRect) { area = rect }

    func scrolled(_ g: ScrollGeometry) {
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
        let rows = places.compactMapValues { place in
            place.view.flatMap { $0.window == nil ? nil : $0.convert($0.bounds, to: nil) }
        }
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
            + "bottom=\(bottom ? 1 : 0) rows=\(rows.count) jumps=\(jumps) from=\(Int(area.minY)) to=\(Int(area.maxY)) \(geometry)"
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
            content.background { ProbedPlace(probe: probe, id: id) }
        } else {
            content
        }
    }
}

/// Nothing to see, as large as the row it stands behind.
private struct ProbedPlace: UIViewRepresentable {
    let probe: ScrollProbe
    let id: String

    final class Standing { var gone: (() -> Void)? }

    func makeCoordinator() -> Standing { Standing() }

    func makeUIView(context: Context) -> UIView {
        let view = UIView()
        view.isUserInteractionEnabled = false
        view.isAccessibilityElement = false
        return view
    }

    func updateUIView(_ view: UIView, context: Context) {
        context.coordinator.gone?()
        probe.row(id, view)
        context.coordinator.gone = { [weak probe, weak view, id] in
            if let view { probe?.gone(id, view) }
        }
    }

    static func dismantleUIView(_ view: UIView, coordinator: Standing) { coordinator.gone?() }
}
