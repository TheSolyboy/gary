import Foundation

// Review after build and next steps as buttons (API 20): a separate reviewer's verdict on the
// code a turn changed, and the next steps the model offered with the suggest tool. A port of
// the parts of apps/desktop/src/lib/transcript.ts that read them, live (review_started,
// review_finished, suggestions) and stored (a message's `meta`).

/// What `meta.auto` says on a review's automatic fix message (gary/agent/review.py): Gary's
/// words, not the owner's.
public let autoReview = "review"

/// One finding of a review round.
public struct ReviewFinding: Sendable, Equatable, Hashable {
    public var severity: String
    public var file: String
    public var line: Int
    public var problem: String
    public var fix: String

    public init(severity: String, file: String = "", line: Int = 0, problem: String, fix: String = "") {
        self.severity = severity
        self.file = file
        self.line = line
        self.problem = problem
        self.fix = fix
    }

    /// Where it is: file:line, or the file, or nothing.
    public var place: String {
        if !file.isEmpty, line > 0 { return "\(file):\(line)" }
        return file
    }
}

/// A next step the model offered, shown as a button under the last answer.
public struct NextStep: Sendable, Equatable, Hashable {
    public var label: String
    public var prompt: String
    /// "quality_gate": the daemon sends its fixed gate prompt with `prompt` appended.
    public var action: String

    public init(label: String, prompt: String, action: String = "") {
        self.label = label
        self.prompt = prompt
        self.action = action
    }

    public var isQualityGate: Bool { action == "quality_gate" }
}

/// One review round: `checking` while the reviewer works, then its verdict (pass, fix, or error
/// when the review itself failed; stopped when the turn was stopped).
public struct ReviewRound: Sendable, Equatable {
    public var round: Int
    public var verdict: String
    public var files: [String]
    public var findings: [ReviewFinding]
    public var error: String
    /// Gary runs an automatic turn now to fix the blocker and should findings.
    public var fixing: Bool

    public init(
        round: Int, verdict: String, files: [String] = [], findings: [ReviewFinding] = [], error: String = "",
        fixing: Bool = false
    ) {
        self.round = round
        self.verdict = verdict
        self.files = files
        self.findings = findings
        self.error = error
        self.fixing = fixing
    }

    /// From a review_started / review_finished event's fields or a stored `meta.reviews` entry.
    /// `verdict` overrides the one in `raw` (review_started has none: it is checking).
    public init(_ raw: [String: JSONValue], verdict: String? = nil) {
        let round = Int(raw["round"]?.numberValue ?? 1)
        self.round = round > 0 ? round : 1
        self.verdict = verdict ?? raw["verdict"]?.stringValue ?? "error"
        self.files = (raw["files"]?.arrayValue ?? []).map(\.text)
        self.findings = reviewFindings(raw["findings"])
        self.error = raw["error"]?.text ?? ""
        self.fixing = raw["fixing"]?.boolValue ?? false
    }

    /// The last round said fix but no round is left: the findings stay open.
    public var leftOpen: Bool { verdict == "fix" && !fixing && error.isEmpty }
}

public let severities = ["blocker", "should", "nit"]

/// A severity's heading on the card.
public func severityName(_ severity: String) -> String {
    switch severity {
    case "blocker": "Blockers"
    case "should": "Should fix"
    case "nit": "Nits"
    default: severity
    }
}

/// The findings of one severity.
public struct FindingGroup: Sendable, Equatable, Identifiable {
    public var severity: String
    public var findings: [ReviewFinding]

    public var id: String { severity }
}

/// Findings by severity, blockers first; empty groups left out, unknown severities last.
public func findingGroups(_ findings: [ReviewFinding]) -> [FindingGroup] {
    var order = severities
    for finding in findings where !order.contains(finding.severity) { order.append(finding.severity) }
    return order.compactMap { severity in
        let group = findings.filter { $0.severity == severity }
        return group.isEmpty ? nil : FindingGroup(severity: severity, findings: group)
    }
}

func reviewFindings(_ raw: JSONValue?) -> [ReviewFinding] {
    (raw?.arrayValue ?? []).compactMap { value in
        guard let f = value.objectValue else { return nil }
        let problem = f["problem"]?.text ?? ""
        guard !problem.isEmpty else { return nil }
        let line = f["line"]?.numberValue ?? Double(f["line"]?.stringValue ?? "") ?? 0
        return ReviewFinding(
            severity: f["severity"]?.stringValue ?? "should", file: f["file"]?.text ?? "",
            line: line.isFinite ? Int(line) : 0, problem: problem, fix: f["fix"]?.text ?? "")
    }
}

/// The steps of a suggestions event or a stored `meta.suggestions`: at most three, each with a
/// label and a prompt.
public func nextSteps(_ raw: JSONValue?) -> [NextStep] {
    let steps = (raw?.arrayValue ?? []).compactMap { value -> NextStep? in
        guard let s = value.objectValue else { return nil }
        let step = NextStep(
            label: s["label"]?.text ?? "", prompt: s["prompt"]?.text ?? "", action: s["action"]?.text ?? "")
        return step.label.isEmpty || step.prompt.isEmpty ? nil : step
    }
    return Array(steps.prefix(3))
}
