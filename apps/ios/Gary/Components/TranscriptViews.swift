import GaryKit
import SwiftUI

// The rows of a chat: the user's message, the agent's block (text, tool groups, recall, notices),
// approvals as buttons. The desktop's Transcript.tsx is the reference for what each row says.

/// What the user sent: the text, and the files with it. In a glass bubble on the right (Gary's
/// own), or plain under "You" on the left like Gary's answers when the theme's
/// `layout.messages` is plain (the desktop's data-messages).
struct UserBubble: View {
    let text: String
    let attachments: [AttachmentRef]
    let session: String?
    /// The chat, for the newest message only: what was typed lands on it as pixels
    /// (TextFlightOverlay), and until they have landed its own text is held back.
    var landing: ChatModel? = nil
    /// In a session Gary made, where he writes too: "You" over the owner's own words.
    var named = false

    var body: some View {
        let awaited = landing?.sentFlight?.text == text
        let plain = plainMessages(Look.shared.paint.theme)
        VStack(alignment: plain ? .leading : .trailing, spacing: 6) {
            if plain {
                Text("You").font(Typeface.sans(14, .semibold, relativeTo: .subheadline))
                    .accessibilityHidden(true)
            } else if named {
                Text("You").font(Typeface.label).foregroundStyle(Palette.muted)
                    .accessibilityHidden(true)
            }
            if !attachments.isEmpty {
                AttachmentStrip(files: attachments, session: session)
            }
            if !text.isEmpty {
                let words = Text(text)
                    .font(Typeface.body)
                    .opacity(awaited ? 0 : 1)
                    .animation(.easeOut(duration: 0.16), value: awaited)
                    .onGeometryChange(for: CGRect.self) { $0.frame(in: .global) } action: { rect in
                        landing?.sentRect = rect
                    }
                    .textSelection(.enabled)
                if plain {
                    words.frame(maxWidth: .infinity, alignment: .leading)
                } else {
                    words
                        .padding(.horizontal, 14)
                        .padding(.vertical, 10)
                        .garyGlass(16, strength: 0.16)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: plain ? .leading : .trailing)
        .padding(.leading, plain ? 0 : 40)
        .accessibilityElement(children: .combine)
        .accessibilityLabel("You: \(text)")
    }
}

/// Everything the agent did and said for one message, under its name and a still Quiff. The
/// newest answer has no still portrait: the live Quiff works under it (one Quiff per answer),
/// and it gets its portrait back when the next message starts.
struct AgentBlock: View {
    let agent: Agent
    let items: [Item]
    let label: String
    /// The model that wrote on after the first one, when a second did ("answered by").
    var answeredBy: String? = nil
    var openTools = false
    var portrait = true
    var onAnswer: ((ToolRow, Bool) -> Void)?
    var onReply: ((ToolRow, String?) -> Void)? = nil
    var onOpenArtifact: ((ArtifactRef) -> Void)?
    /// The session, for files the model sent (send_file).
    var session: String? = nil
    /// Send a next step the owner tapped. Given only for the last answer while no turn runs:
    /// without it the step buttons are not drawn.
    var onStep: ((NextStep) -> Void)? = nil
    /// Stop a subagent that works (API 36); without it its row has no Stop.
    var onStopChild: ((String) -> Void)? = nil
    /// On Gary's own page his name stands at the top, not on each answer.
    var headed = true
    /// Open a session Gary made, from its card.
    var onOpenSession: ((String) -> Void)? = nil

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            if headed { header }
            ForEach(items) { item in
                row(item)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var header: some View {
        HStack(spacing: 8) {
            if portrait {
                StillQuiff(colour: agent.colour, scale: 2)
                    // he is a little taller than the line and does not make it so
                    .frame(height: Self.line)
                    .accessibilityElement()
                    .accessibilityLabel(agent.name)
            }
            Text(agent.name).font(Typeface.sans(14, .semibold, relativeTo: .subheadline))
            Text(label).font(Typeface.chip).foregroundStyle(Palette.dim)
                .accessibilityIdentifier("answer-model")
            if let answeredBy {
                Text("answered by \(modelLabel(answeredBy))").font(Typeface.chip).foregroundStyle(Palette.dim)
                    .accessibilityIdentifier("answered-by")
            }
        }
        // as high with his picture as without it: it comes when the next message is sent
        .frame(minHeight: Self.line)
    }

    private static let line: CGFloat = 20

    /// A run of tool calls: what Gary sent to his sessions as cards, everything else as rows.
    private func calls(_ rows: [ToolRow]) -> some View {
        ForEach(Array(crewRuns(rows).enumerated()), id: \.offset) { _, run in
            switch run {
            case .cards(let cards):
                CrewCardsView(cards: cards) { id in onOpenSession?(id) }
            case .rows(let rows):
                ToolGroupView(
                    rows: rows, startOpen: openTools, onAnswer: onAnswer, onReply: onReply, onStopChild: onStopChild)
            }
        }
    }

    @ViewBuilder
    private func row(_ item: Item) -> some View {
        switch item {
        case .text(_, let text):
            if !sayingNothing(text) { MarkdownView(source: text) }
        case .tools(_, let rows):
            calls(rows)
        case .reports(_, let cards):
            CrewCardsView(cards: cards) { id in onOpenSession?(id) }
        case .recall(_, let ms, let results, let outcome):
            NoteRow(icon: "brain", text: recallText(outcome: outcome, results: results, ms: ms))
        case .compacted(_, let before, let after, let summarized):
            NoteRow(
                icon: "arrow.down.right.and.arrow.up.left",
                text: (summarized ? "Compacted the session" : "Trimmed old tool output")
                    + ": \(compactNumber(before)) to \(compactNumber(after)) tokens")
        case .skill(_, let name):
            NoteRow(icon: "book.closed", text: "Used the skill \(name) for this message")
        case .summary(_, let text):
            SummaryCard(text: text)
        case .notice(_, let tone, let text):
            NoteRow(
                icon: tone == .error ? "exclamationmark.triangle" : tone == .note ? "person.2" : "stop.circle",
                text: text, error: tone == .error)
        case .artifact(_, let card):
            ArtifactCardView(card: card) { ref in onOpenArtifact?(ref) }
        case .sent(_, let files):
            SentFilesView(files: files, session: session)
        case .review(_, let review):
            ReviewCardView(review: review)
        case .steps(_, let steps):
            if let onStep { NextStepsView(steps: steps, onStep: onStep) }
        case .user, .fromMain:
            EmptyView()
        }
    }
}

/// At the top of a fork: where it came from, and the way back.
struct ForkedFromRow: View {
    let origin: ForkOrigin
    let open: (String) -> Void

    var body: some View {
        HStack(spacing: 6) {
            Image(systemName: "arrow.triangle.branch").font(.system(size: 12))
            Text("Forked from").font(Typeface.small)
            if let title = origin.title {
                Button(title.isEmpty ? "the chat" : title) { open(origin.id) }
                    .font(Typeface.small)
                    .foregroundStyle(Palette.orange)
                    .buttonStyle(.plain)
                    .lineLimit(1)
                    .accessibilityIdentifier("fork-origin")
            } else {
                Text("a chat that was deleted").font(Typeface.small)
            }
        }
        .foregroundStyle(Palette.muted)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("forked-from")
    }
}

struct NoteRow: View {
    let icon: String
    let text: String
    var error = false

    var body: some View {
        Label {
            Text(text).font(Typeface.small)
        } icon: {
            Image(systemName: icon).font(.system(size: 12))
        }
        .foregroundStyle(error ? Palette.error : Palette.muted)
    }
}

struct SummaryCard: View {
    let text: String
    @State private var open = false

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Button {
                withAnimation(.snappy) { open.toggle() }
            } label: {
                HStack {
                    Image(systemName: "arrow.down.right.and.arrow.up.left").font(.system(size: 12))
                    Text("Earlier turns were summarized").font(Typeface.small)
                    Spacer()
                    Image(systemName: "chevron.down").rotationEffect(.degrees(open ? 180 : 0))
                }
                .foregroundStyle(Palette.muted)
            }
            .buttonStyle(.plain)
            if open { MarkdownView(source: text, font: Typeface.callout) }
        }
        .padding(12)
        .garyCard(12)
    }
}

/// Review after build: one round of the separate reviewer, its verdict as a chip, and its
/// findings by severity with file:line in mono. A finding with a suggested fix shows it on a tap.
/// No Quiff here: the one by the composer is the screen's.
struct ReviewCardView: View {
    let review: ReviewRound
    /// Findings whose fix is shown ("severity-index").
    @State private var open: Set<String> = []

    private var checking: Bool { review.verdict == "checking" }

    private var verdict: (text: String, tone: Chip.Tone) {
        switch review.verdict {
        case "checking": ("checking", .plain)
        case "pass": ("pass", .ok)
        case "fix": ("fix", .running)
        case "stopped": ("stopped", .plain)
        default: ("failed", .error)
        }
    }

    var body: some View {
        let groups = findingGroups(review.findings)
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                Image(systemName: "checkmark.shield")
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(Palette.orangeLight)
                    .accessibilityHidden(true)
                Text("Review").font(Typeface.sans(14, .semibold, relativeTo: .subheadline))
                Text("round \(review.round)").font(Typeface.chip).foregroundStyle(Palette.dim)
                Spacer(minLength: 6)
                if checking { StatusIcon(status: .running) }
                Chip(text: verdict.text, tone: verdict.tone)
                    .accessibilityIdentifier("review-verdict")
            }
            if checking, !review.files.isEmpty {
                let files = review.files.count == 1 ? review.files[0] : "\(review.files.count) files"
                Text("Checking \(Text(files).font(Typeface.mono(12.5, relativeTo: .footnote)))")
                    .font(Typeface.small)
                    .foregroundStyle(Palette.muted)
                    .lineLimit(2)
                    .truncationMode(.middle)
            }
            if !review.error.isEmpty {
                Text(review.error).font(Typeface.small).foregroundStyle(Palette.error)
            }
            ForEach(groups) { group in
                VStack(alignment: .leading, spacing: 6) {
                    HStack(spacing: 6) {
                        Text(severityName(group.severity)).font(Typeface.label)
                        Text("\(group.findings.count)").font(Typeface.chip).foregroundStyle(Palette.dim)
                    }
                    .foregroundStyle(tint(group.severity))
                    .accessibilityAddTraits(.isHeader)
                    ForEach(Array(group.findings.enumerated()), id: \.offset) { index, finding in
                        findingRow(finding, key: "\(group.severity)-\(index)")
                    }
                }
                .accessibilityIdentifier("review-\(group.severity)")
            }
            if review.verdict == "pass", groups.isEmpty { note("No findings.") }
            if review.fixing { note("Gary fixes the blocker and should findings now.") }
            if review.leftOpen { note("No review rounds left. These findings stay open.") }
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .garyCard(13)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("review-card")
    }

    @ViewBuilder
    private func findingRow(_ finding: ReviewFinding, key: String) -> some View {
        let shown = open.contains(key)
        let lines = VStack(alignment: .leading, spacing: 3) {
            if !finding.place.isEmpty {
                Text(finding.place)
                    .font(Typeface.mono(12, relativeTo: .footnote))
                    .foregroundStyle(Palette.orangeLight)
                    .lineLimit(1)
                    .truncationMode(.middle)
            }
            Text(finding.problem)
                .font(Typeface.small)
                .foregroundStyle(Palette.text)
                .multilineTextAlignment(.leading)
                .fixedSize(horizontal: false, vertical: true)
            if shown {
                Text("Fix: \(finding.fix)")
                    .font(Typeface.small)
                    .foregroundStyle(Palette.muted)
                    .multilineTextAlignment(.leading)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.leading, 8)
        .overlay(alignment: .leading) {
            Rectangle().fill(tint(finding.severity).opacity(0.5)).frame(width: 2)
        }
        if finding.fix.isEmpty {
            lines
        } else {
            Button {
                withAnimation(.snappy(duration: 0.2)) {
                    if shown { open.remove(key) } else { open.insert(key) }
                }
            } label: {
                lines.contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityHint(shown ? "Hides the suggested fix" : "Shows the suggested fix")
        }
    }

    private func note(_ text: String) -> some View {
        Text(text).font(Typeface.small).foregroundStyle(Palette.muted)
    }

    private func tint(_ severity: String) -> Color {
        switch severity {
        case "blocker": Palette.error
        case "should": Palette.orangeLight
        default: Palette.muted
        }
    }
}

/// Next steps under the last answer: a tap sends the step, its label as the message. In a row
/// when they fit, else one under the other.
struct NextStepsView: View {
    let steps: [NextStep]
    let onStep: (NextStep) -> Void

    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 8) { buttons }
            VStack(alignment: .leading, spacing: 8) { buttons }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("next-steps")
    }

    @ViewBuilder
    private var buttons: some View {
        ForEach(Array(steps.enumerated()), id: \.offset) { _, step in
            Button {
                onStep(step)
            } label: {
                HStack(spacing: 6) {
                    if step.isQualityGate {
                        Image(systemName: "checkmark.shield").font(.system(size: 13, weight: .semibold))
                    }
                    Text(step.label).lineLimit(2).multilineTextAlignment(.leading)
                }
            }
            .buttonStyle(GaryButtonStyle(kind: .quiet))
            .accessibilityIdentifier("next-step")
            .accessibilityHint(
                step.isQualityGate ? "Runs the quality gate: tests, review, build, smoke test" : "Sends this as your message")
        }
    }
}

/// A run of tool calls: one summary line ("Ran 3 commands, read 2 files"), the live count and
/// what runs now, folded by default. Failures and approvals are never hidden.
struct ToolGroupView: View {
    let rows: [ToolRow]
    var startOpen = false
    var onAnswer: ((ToolRow, Bool) -> Void)?
    var onReply: ((ToolRow, String?) -> Void)? = nil
    var onStopChild: ((String) -> Void)? = nil
    @State private var open: Bool?

    private var isOpen: Bool { open ?? startOpen }
    private var live: Bool { rows.contains { $0.status == .running || $0.status == .waiting } }
    private var grouped: Bool { rows.count >= groupFrom }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if grouped {
                Button {
                    withAnimation(.snappy(duration: 0.25)) { open = !isOpen }
                } label: {
                    header
                }
                .buttonStyle(.plain)
                .accessibilityHint(isOpen ? "Hides the calls" : "Shows every call")
                .accessibilityIdentifier("tool-group")
            }
            ForEach(visibleRows(rows, open: isOpen)) { row in
                ToolLine(row: row, onAnswer: onAnswer, onReply: onReply)
                if !row.children.isEmpty {
                    ChildRowsView(children: row.children, onStop: onStopChild)
                }
            }
        }
        .padding(.vertical, 4)
        .garyCard(13)
    }

    private var header: some View {
        TimelineView(.periodic(from: .now, by: live ? 0.5 : 3600)) { context in
            HStack(spacing: 10) {
                StatusIcon(status: live ? .running : rows.allSatisfy(\.failed) ? .error : .ok)
                (Text(groupSummary(rows))
                    + Text(groupDoing(rows).map { " · \($0)" } ?? "").foregroundStyle(Palette.orangeLight))
                    .font(Typeface.sans(14, .medium, relativeTo: .subheadline))
                    .lineLimit(2)
                Spacer(minLength: 6)
                let failures = rows.filter(\.failed).count
                if failures > 0 { Chip(text: "\(failures) failed", tone: .error) }
                Text(total(now: context.date)).font(Typeface.chip).foregroundStyle(Palette.dim)
                Image(systemName: "chevron.down")
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(Palette.dim)
                    .rotationEffect(.degrees(isOpen ? 180 : 0))
            }
            .padding(.horizontal, 12)
            .padding(.vertical, CGFloat(spaced(10, .toolRow, Look.shared.paint.theme)))
            .background(
                live
                    ? LinearGradient(
                        colors: [Palette.orange.opacity(0.18), .clear], startPoint: .leading, endPoint: .trailing)
                    : LinearGradient(colors: [.clear], startPoint: .leading, endPoint: .trailing))
            .contentShape(Rectangle())
        }
    }

    private func total(now: Date) -> String {
        if live {
            guard let first = rows.compactMap(\.startedAt).min() else { return "" }
            return duration(max(0, now.timeIntervalSince(first)))
        }
        guard rows.allSatisfy({ $0.seconds != nil }) else { return "" }
        return duration(rows.reduce(0) { $0 + ($1.seconds ?? 0) })
    }
}

struct StatusIcon: View {
    let status: ToolStatus
    @Environment(\.garyMotion) private var motion

    var body: some View {
        Group {
            switch status {
            case .ok:
                Image(systemName: "checkmark").foregroundStyle(Palette.ok)
            case .running, .waiting:
                if motion {
                    ProgressView().controlSize(.mini).tint(Palette.orange)
                } else {
                    Image(systemName: "circle.dotted").foregroundStyle(Palette.orange)
                }
            case .stopped:
                Image(systemName: "stop.fill").foregroundStyle(Palette.muted)
            case .error, .denied:
                Image(systemName: "xmark").foregroundStyle(Palette.error)
            }
        }
        .font(.system(size: 11, weight: .bold))
        .frame(width: 18, height: 18)
        .background(Circle().fill(Palette.hi.opacity(0.05)))
        .accessibilityHidden(true)
    }
}

/// Voice mode is open in this chat and its panel holds the approval card (VoicePanel): the
/// transcript says where to answer instead of drawing the same card a second time.
private struct ApprovalInPanelKey: EnvironmentKey {
    static var defaultValue: Bool { false }
}

extension EnvironmentValues {
    var approvalInPanel: Bool {
        get { self[ApprovalInPanelKey.self] }
        set { self[ApprovalInPanelKey.self] = newValue }
    }
}

/// One tool call: status icon, the tool's name in mono, what it did, the time on the right. A
/// call that waits for the user gets its approval card under it (in voice mode, a line that
/// points to the card in the panel).
struct ToolLine: View {
    let row: ToolRow
    var onAnswer: ((ToolRow, Bool) -> Void)?
    var onReply: ((ToolRow, String?) -> Void)? = nil
    @Environment(\.approvalInPanel) private var approvalInPanel

    private var active: Bool { row.status == .running || row.status == .waiting }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            TimelineView(.periodic(from: .now, by: row.status == .running ? 0.2 : 3600)) { context in
                HStack(alignment: .firstTextBaseline, spacing: 10) {
                    StatusIcon(status: row.status)
                    Text(row.name)
                        .font(Typeface.mono(12.5, .medium, relativeTo: .footnote))
                        .foregroundStyle(Palette.text)
                    Text(row.summary.isEmpty ? (row.preview ?? "") : row.summary)
                        .font(Typeface.mono(12.5, relativeTo: .footnote))
                        .foregroundStyle(Palette.muted)
                        .lineLimit(1)
                        .truncationMode(.middle)
                    Spacer(minLength: 4)
                    Text(time(now: context.date))
                        .font(Typeface.chip)
                        .foregroundStyle(row.status == .denied ? Palette.error : Palette.dim)
                }
            }
            .padding(.horizontal, 12)
            .padding(.vertical, CGFloat(spaced(8, .toolRow, Look.shared.paint.theme)))
            .background(
                active
                    ? LinearGradient(colors: [Palette.orange.opacity(0.2), .clear], startPoint: .leading, endPoint: .trailing)
                    : LinearGradient(colors: [.clear], startPoint: .leading, endPoint: .trailing))
            .accessibilityElement(children: .combine)
            .accessibilityLabel("\(row.name), \(row.summary), \(row.status.rawValue)")
            if let approval = row.approval, approval.state == .pending {
                if approvalInPanel {
                    Label("Waiting for your approval below, in voice mode.", systemImage: "checkmark.shield")
                        .font(Typeface.small)
                        .foregroundStyle(Palette.muted)
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.horizontal, 12)
                        .padding(.bottom, 8)
                        .accessibilityIdentifier("approval-in-panel")
                } else {
                    ApprovalCard(row: row, reason: approval.reason, onAnswer: onAnswer)
                        .padding(.horizontal, 10)
                        .padding(.bottom, 8)
                }
            }
            if let question = row.question, question.state == .pending {
                QuestionCard(row: row, question: question, onReply: onReply)
                    .padding(.horizontal, 10)
                    .padding(.bottom, 8)
            }
        }
    }

    private func time(now: Date) -> String {
        if row.status == .waiting { return "waiting" }
        if row.status == .running {
            return duration(max(0, now.timeIntervalSince(row.startedAt ?? now)))
        }
        if row.status == .denied { return "denied" }
        return row.seconds.map(duration) ?? ""
    }
}

/// A delegate call's subagents under its row (API 36: they may work on after the call returned):
/// name, what each does or how it ended, and Stop on one that works.
struct ChildRowsView: View {
    let children: [ChildRow]
    var onStop: ((String) -> Void)?

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            ForEach(children) { child in
                ChildLine(child: child, onStop: onStop)
            }
        }
        .padding(.leading, 34)
        .padding(.trailing, 12)
        .padding(.bottom, 8)
    }
}

struct ChildLine: View {
    let child: ChildRow
    var onStop: ((String) -> Void)?

    var body: some View {
        HStack(spacing: 8) {
            Image(systemName: icon)
                .font(.system(size: 11))
                .foregroundStyle(child.working ? Palette.orange : child.state == "done" ? Palette.ok : Palette.dim)
            Text(child.name)
                .font(Typeface.sans(13, .medium, relativeTo: .footnote))
                .foregroundStyle(Palette.text)
            Text(child.line)
                .font(Typeface.small)
                .foregroundStyle(Palette.muted)
                .lineLimit(1)
                .truncationMode(.middle)
            Spacer(minLength: 4)
            if child.working, let onStop {
                Button("Stop") { onStop(child.id) }
                    .font(Typeface.small)
                    .foregroundStyle(Palette.error)
                    .buttonStyle(.plain)
                    .accessibilityHint("Stops this subagent. Its report says it was stopped.")
                    .accessibilityIdentifier("stop-subagent")
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("subagent-\(child.state)")
    }

    private var icon: String {
        if child.working { return "circle.dotted" }
        switch child.state {
        case "done": return "checkmark"
        case "stopped": return "stop.circle"
        default: return "xmark"
        }
    }
}

/// Approve or deny a tool call. Deny is a tap; Approve is a hold (HoldToApprove), since what
/// waits here is something Gary can't take back.
///
/// Gary's own card (docs/themes.md, "Gary's own cards"): its words are drawn in the card's ink
/// (Look.card: the theme's colours only when every word reads in them, else Gary's own), on an
/// opaque ground of its own, the command whole. As the hold starts and as it completes the card
/// is checked again (GaryKit cardRefusal: the ink, and its words wholly on screen); a card that
/// fails says why and takes no answer. In exactly Gary's own theme it keeps its glass.
struct ApprovalCard: View {
    let row: ToolRow
    let reason: String
    var onAnswer: ((ToolRow, Bool) -> Void)?
    @Environment(AppModel.self) private var app
    /// Where a card in the transcript can be read (ChatView); nil in voice mode's panel.
    @Environment(\.cardArea) private var area
    /// The hold was kept to the end and the answer is on its way: Deny is off.
    @State private var held = false
    /// Where the card's words are on screen, for the check before an answer.
    @State private var words: CGRect?
    /// Why the last hold was not taken.
    @State private var refused: String?

    var body: some View {
        let ink = Look.shared.card
        VStack(alignment: .leading, spacing: 12) {
            // no Quiff here: the one by the composer already says it waits for you
            HStack(alignment: .top, spacing: 12) {
                VStack(alignment: .leading, spacing: 3) {
                    Label(
                        "Approve this \(row.name == "terminal" ? "command" : "action")?",
                        systemImage: "checkmark.shield"
                    )
                    .font(Typeface.sans(15, .semibold, relativeTo: .headline))
                    .foregroundStyle(ink.paint.text)
                    .fixedSize(horizontal: false, vertical: true)
                    Text(reason).font(Typeface.small).foregroundStyle(ink.reason)
                        .fixedSize(horizontal: false, vertical: true)
                    // at most a third of the room the chat has, so the words fit it at any text size
                    CommandLines(text: row.summary, colour: ink.paint.orangeLight, room: area.map { $0.height / 3 })
                }
                .onGeometryChange(for: CGRect.self) { $0.frame(in: .global) } action: { rect in
                    words = rect
                }
            }
            if let refused {
                Text(refused)
                    .font(Typeface.small)
                    .foregroundStyle(ink.refusal)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("approval-refused")
            }
            if let onAnswer {
                HStack(spacing: 10) {
                    Button(role: .destructive) {
                        onAnswer(row, false)
                    } label: {
                        // as wide as its word: the hold takes the rest of the row
                        Text("Deny").fixedSize().frame(minHeight: 22)
                    }
                    .buttonStyle(CardButtonStyle(paint: ink.paint))
                    .disabled(held)
                    .accessibilityIdentifier("deny")
                    HoldToApprove(
                        shown: app.launch.demo == "hold" ? 0.62 : nil,
                        onHeld: { held = $0 },
                        paint: ink.paint,
                        refuse: { check() },
                        onRefused: { refused = $0 }
                    ) {
                        refused = nil
                        onAnswer(row, true)
                    }
                }
            }
        }
        .padding(14)
        .garyCardGround(ink, 14, tint: ink.paint.orange)
    }

    /// Why an answer may not be taken now, or nil.
    private func check() -> String? {
        cardRefusal(ink: Look.shared.card.theme, words: words.map(screenBox), area: area.map(screenBox))
    }
}

/// A rectangle on screen for GaryKit.
func screenBox(_ rect: CGRect) -> ScreenBox {
    ScreenBox(x: Double(rect.minX), y: Double(rect.minY), width: Double(rect.width), height: Double(rect.height))
}

/// A command shown whole on Gary's card: it wraps, and past about a dozen lines it scrolls inside
/// the card instead of making the card taller than the screen. Its height grows with the text
/// size, up to `room`.
private struct CommandLines: View {
    let text: String
    let colour: Color
    /// The most it may take (nil: no limit but its own).
    var room: CGFloat? = nil
    @ScaledMetric(relativeTo: .footnote) private var most: CGFloat = 200
    /// How tall its lines are, measured.
    @State private var tall: CGFloat = 0

    private var cap: CGFloat { max(60, min(most, room ?? most)) }

    var body: some View {
        if tall > cap {
            ScrollView {
                lines
            }
            .frame(height: cap)
            .scrollIndicators(.visible)
        } else {
            lines
        }
    }

    private var lines: some View {
        Text(text)
            .font(Typeface.mono(12, relativeTo: .footnote))
            .foregroundStyle(colour)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { height in
                tall = height
            }
    }
}

/// A question the model asked (clarify): a button per choice, or the user's own words.
struct QuestionCard: View {
    let row: ToolRow
    let question: Question
    var onReply: ((ToolRow, String?) -> Void)?
    @State private var typed = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Label(question.text, systemImage: "questionmark.bubble")
                .font(Typeface.sans(15, .semibold, relativeTo: .headline))
                .fixedSize(horizontal: false, vertical: true)
            if let onReply {
                ForEach(Array(question.choices.enumerated()), id: \.offset) { _, choice in
                    Button {
                        onReply(row, choice)
                    } label: {
                        Text(choice).multilineTextAlignment(.leading).frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .buttonStyle(GaryButtonStyle(kind: .quiet))
                }
                HStack(spacing: 10) {
                    TextField("Your answer", text: $typed, axis: .vertical)
                        .font(Typeface.small)
                        .lineLimit(1...4)
                        .submitLabel(.send)
                        .onSubmit { send() }
                        .accessibilityIdentifier("question-answer")
                    Button {
                        send()
                    } label: {
                        Image(systemName: "arrow.up")
                    }
                    .buttonStyle(GaryButtonStyle(kind: .orange))
                    .disabled(typed.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    .accessibilityLabel("Send answer")
                }
                Button {
                    onReply(row, nil)
                } label: {
                    Text("Decide yourself").frame(maxWidth: .infinity)
                }
                .buttonStyle(GaryButtonStyle(kind: .quiet))
                .accessibilityIdentifier("question-skip")
            }
        }
        .padding(14)
        .garyGlass(14, tint: Palette.orange, strength: 0.18)
    }

    private func send() {
        let answer = typed.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !answer.isEmpty else { return }
        onReply?(row, answer)
    }
}

/// Quiff in the composer of a new chat, before its first message: where the agent is picked.
/// On the first message it jumps into the transcript (LiveQuiffRow) and the composer has none.
struct QuiffDock: View {
    let chat: ChatModel

    var body: some View {
        HStack(spacing: 8) {
            QuiffView(
                state: chat.quiffState, name: chat.agent.name, colour: chat.agent.colour, size: .full, scale: 2, pulse: chat.pulseState,
                pulseCount: chat.pulseCount
            )
            .onGeometryChange(for: CGRect.self) { $0.frame(in: .global) } action: { rect in
                chat.quiffRect = rect
            }
            Text(chat.quiffState == .idle ? "ready" : chat.quiffState.label)
                .font(Typeface.label)
                .foregroundStyle(Palette.dim)
        }
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("turn-quiff")
        .accessibilityValue("composer")
    }
}

/// The live Quiff in the transcript, under the newest content, like Claude's mark under its
/// answer: the turn's state and the seconds while one runs, "done" for a moment after, waiting
/// for you, remembering, sleeping. Hidden while a flight brings it here (the overlay draws it
/// then), so there is one Quiff on screen.
struct LiveQuiffRow: View {
    let chat: ChatModel

    /// The body lines up with the answer's text: the box starts this far left of the body.
    private var pull: CGFloat {
        CGFloat(QuiffAssets.shared.sheet?.full.box.first ?? -6) * 2
    }

    private var status: String? {
        let state = chat.quiffState
        return state == .idle ? nil : state.label
    }

    var body: some View {
        let flying = chat.flight != nil
        HStack(spacing: 8) {
            QuiffView(
                state: chat.quiffState, name: chat.agent.name, colour: chat.agent.colour, size: .full, scale: 2, pulse: chat.pulseState,
                pulseCount: chat.pulseCount
            )
            .onGeometryChange(for: CGRect.self) { $0.frame(in: .global) } action: { rect in
                chat.quiffRect = rect
                chat.liveRect = rect
            }
            if !flying, let status {
                Text(status)
                    .font(Typeface.label)
                    .foregroundStyle(chat.transcript.running ? Palette.orangeLight : Palette.dim)
                if chat.transcript.running {
                    let started = chat.turnStartedAt ?? Date()
                    TimelineView(.periodic(from: started, by: 1)) { context in
                        Text("\(max(0, Int(context.date.timeIntervalSince(started))))s")
                            .font(Typeface.dot(13, relativeTo: .caption2))
                            .foregroundStyle(Palette.dim)
                    }
                }
            }
            Spacer(minLength: 0)
        }
        .padding(.leading, pull)
        .padding(.top, -10)
        .opacity(flying ? 0 : 1)
        .accessibilityElement(children: .combine)
        // While the flight is up it is the one Quiff. accessibilityHidden alone did not take
        // this waiting one out of the tree on iOS 26, so it also drops the id meanwhile.
        .accessibilityIdentifier(flying ? "turn-quiff-waiting" : "turn-quiff")
        .accessibilityValue("transcript")
        .accessibilityHidden(flying)
    }
}
