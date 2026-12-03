import Foundation
import GaryKit
import Testing

// Review after build and next steps as buttons (API 20): the same event sequences and stored
// messages as apps/desktop/src/lib/transcript.test.ts, and the shapes gary serve sends.

private let blocker: JSONValue = [
    "severity": "blocker", "file": "calc.py", "line": 3, "problem": "add() subtracts", "fix": "use +",
]
private let nit: JSONValue = ["severity": "nit", "file": "calc.py", "line": 0, "problem": "no docstring", "fix": ""]
private let gate: JSONValue = ["label": "Run the quality gate", "prompt": "the calc module", "action": "quality_gate"]
private let deploy: JSONValue = ["label": "Deploy", "prompt": "deploy it", "action": ""]

extension Transcript {
    fileprivate var reviews: [ReviewRound] {
        items.compactMap { item in
            if case .review(_, let review) = item { return review }
            return nil
        }
    }

    fileprivate var steps: [NextStep]? {
        for item in items {
            if case .steps(_, let steps) = item { return steps }
        }
        return nil
    }

    fileprivate var userTexts: [String] {
        items.compactMap { item in
            if case .user(_, let text, _) = item { return text }
            return nil
        }
    }
}

@Suite("Review after build")
struct ReviewTests {
    @Test func drawsACheckingCardLiveThenItsVerdictThenTheFixTurnsWords() {
        var ev = Events()
        var t = Transcript()
        t.startTurn(text: "add an add function")
        t.apply([ev("text_delta", ["text": "Done."]), ev("review_started", ["round": 1, "files": ["calc.py"]])])
        #expect(t.reviews == [ReviewRound(round: 1, verdict: "checking", files: ["calc.py"])])
        t.apply([
            ev("review_finished", ["round": 1, "verdict": "fix", "findings": [blocker, nit], "error": "", "fixing": true])
        ])
        #expect(t.reviews.count == 1)
        #expect(t.reviews[0].verdict == "fix" && t.reviews[0].fixing && t.reviews[0].files == ["calc.py"])
        #expect(t.reviews[0].findings.map(\.place) == ["calc.py:3", "calc.py"])
        #expect(!t.reviews[0].leftOpen)
        t.apply([
            ev("text_delta", ["text": "Fixed add()."]),
            ev("review_started", ["round": 2, "files": ["calc.py"]]),
            ev("review_finished", ["round": 2, "verdict": "pass", "findings": [], "error": "", "fixing": false]),
            ev("turn_done", ["stop_reason": "end_turn"]),
            ev("stream_end"),
        ])
        #expect(t.kinds == ["user", "text", "review", "text", "review"])
        #expect(t.reviews.last?.round == 2 && t.reviews.last?.verdict == "pass")
    }

    @Test func aStoppedTurnLeavesTheCardStoppedAndAFailedReviewShowsItsError() {
        var ev = Events()
        var t = Transcript()
        t.startTurn(text: "x")
        t.apply([ev("review_started", ["round": 1, "files": ["a.py", "b.py"]]), ev("interrupted")])
        #expect(t.reviews.first?.verdict == "stopped")
        t.apply([
            ev("review_finished", ["round": 1, "verdict": "error", "findings": [], "error": "The review took too long."])
        ])
        #expect(t.reviews.last?.verdict == "error")
        #expect(t.reviews.last?.error == "The review took too long.")
    }

    @Test func theLastRoundsFixFindingsStayOpen() {
        let last = ReviewRound(
            ["round": 2, "verdict": "fix", "findings": .array([blocker]), "error": "", "fixing": false])
        #expect(last.leftOpen)
        #expect(!ReviewRound(["round": 2, "verdict": "fix", "error": "boom"]).leftOpen)
    }

    @Test func drawsTheSameCardsFromHistoryAndTheFixMessageIsNotTheOwnersWords() {
        let stored = [
            StoredMessage(role: "user", text: "add an add function"),
            StoredMessage(
                role: "assistant", text: "Done.",
                meta: [
                    "reviews": [
                        [
                            "round": 1, "verdict": "fix", "findings": [blocker, nit], "error": "", "files": ["calc.py"],
                            "fixing": true,
                        ]
                    ]
                ]),
            StoredMessage(
                role: "user", text: "[Review] An independent reviewer checked your change (round 1) and found:",
                meta: ["auto": "review", "round": 1, "findings": 1]),
            StoredMessage(
                role: "assistant", text: "Fixed add().",
                meta: [
                    "reviews": [
                        ["round": 2, "verdict": "pass", "findings": [], "error": "", "files": ["calc.py"], "fixing": false]
                    ]
                ]),
        ]
        let t = Transcript.from(messages: stored)
        #expect(t.kinds == ["user", "text", "review", "text", "review"])
        #expect(t.userTexts == ["add an add function"])
        #expect(t.reviews[0].round == 1 && t.reviews[0].verdict == "fix" && t.reviews[0].fixing)
        #expect(t.reviews[0].findings.count == 2)
        // joining the turn while it fixes: the replay starts at the owner's message, not Gary's
        #expect(Transcript.beforeRunningTurn(stored).count == 1)
    }

    @Test func groupsFindingsBySeverityBlockersFirst() {
        let findings = [
            ReviewFinding(severity: "nit", file: "calc.py", problem: "no docstring"),
            ReviewFinding(severity: "odd", problem: "something else"),
            ReviewFinding(severity: "blocker", file: "calc.py", line: 3, problem: "add() subtracts"),
        ]
        #expect(findingGroups(findings).map(\.severity) == ["blocker", "nit", "odd"])
        #expect(findings[2].place == "calc.py:3")
        #expect(findings[0].place == "calc.py")
        #expect(findings[1].place == "")
        #expect(severityName("should") == "Should fix")
    }

    @Test func aFindingWithoutAProblemIsLeftOutAndMissingFieldsHaveDefaults() {
        let review = ReviewRound([
            "round": 1, "verdict": "fix",
            "findings": [["problem": "only a problem"], ["severity": "nit", "problem": ""], "not an object"],
        ])
        #expect(review.findings == [ReviewFinding(severity: "should", problem: "only a problem")])
        #expect(review.files.isEmpty && review.error.isEmpty && !review.fixing)
    }
}

@Suite("Next steps as buttons")
struct NextStepTests {
    @Test func comeLiveAtTheEndOfTheTurnAndGoWhenANewMessageIsSent() {
        var ev = Events()
        var t = Transcript()
        t.startTurn(text: "fix it")
        t.apply([
            ev("text_delta", ["text": "Fixed."]),
            ev("suggestions", ["steps": [gate, deploy, ["label": "", "prompt": "no label"]]]),
            ev("turn_done", ["stop_reason": "end_turn"]),
            ev("stream_end"),
        ])
        #expect(t.kinds.last == "steps")
        #expect(
            t.steps == [
                NextStep(label: "Run the quality gate", prompt: "the calc module", action: "quality_gate"),
                NextStep(label: "Deploy", prompt: "deploy it"),
            ])
        #expect(t.steps?.first?.isQualityGate == true)
        t.startTurn(text: "Run the quality gate")
        #expect(t.steps == nil)
        #expect(t.userTexts.last == "Run the quality gate")
    }

    @Test func aLaterSetReplacesTheEarlierOneAndAtMostThreeShow() {
        var ev = Events()
        var t = Transcript()
        t.startTurn(text: "x")
        t.apply([
            ev("suggestions", ["steps": [gate]]),
            ev("suggestions", ["steps": [deploy, deploy, deploy, deploy]]),
        ])
        #expect(t.kinds == ["user", "steps"])
        #expect(t.steps?.count == 3)
        t.apply([ev("suggestions", ["steps": []])])
        #expect(t.steps == nil)
    }

    @Test func fromHistoryOnlyUnderTheLastAnswerAndATappedStepShowsItsLabel() {
        let t = Transcript.from(messages: [
            StoredMessage(role: "user", text: "fix it"),
            StoredMessage(role: "assistant", text: "Fixed.", meta: ["suggestions": [gate]]),
            StoredMessage(
                role: "user", text: "Run the quality gate on what was just changed...",
                meta: ["label": "Run the quality gate"]),
            StoredMessage(role: "assistant", text: "All gates pass.", meta: ["suggestions": [deploy]]),
        ])
        #expect(t.kinds.filter { $0 == "steps" }.count == 1)
        #expect(t.kinds.last == "steps")
        #expect(t.steps == [NextStep(label: "Deploy", prompt: "deploy it")])
        #expect(t.userTexts == ["fix it", "Run the quality gate"])
        // without the meta (an older Gary) nothing extra is drawn
        #expect(Transcript.from(messages: [StoredMessage(role: "assistant", text: "hi")]).kinds == ["text"])
    }

    @Test func readsMetaAsGaryServeSendsItAndAnUnreadableMetaIsLeftOut() throws {
        let json = #"""
            [{"role": "user", "content": [{"type": "text", "text": "the parser"}], "meta": {"label": "Run the quality gate"}},
             {"role": "assistant", "content": [{"type": "text", "text": "ok"}], "meta": {"suggestions": [{"label": "Deploy", "prompt": "deploy it", "action": ""}]}},
             {"role": "assistant", "content": "plain"}]
            """#
        let messages = try JSONDecoder().decode([StoredMessage].self, from: Data(json.utf8))
        #expect(messages[0].meta?["label"]?.stringValue == "Run the quality gate")
        #expect(messages[2].meta == nil)
        let t = Transcript.from(messages: Array(messages.prefix(2)))
        #expect(t.userTexts == ["Run the quality gate"])
        #expect(t.steps == [NextStep(label: "Deploy", prompt: "deploy it")])
    }

    @Test func aTappedStepIsSentWithItsLabelAndAction() async throws {
        let transport = FakeTransport()
        transport.stream([.head(200), sseBytes("id: 1\nevent: stream_end\ndata: {\"type\": \"stream_end\"}\n\n")])
        let step = NextStep(label: "Run the quality gate", prompt: "the parser", action: "quality_gate")
        for try await _ in makeClient(transport).turn("s1", text: step.prompt, step: step) {}
        let body = try JSONDecoder().decode(
            JSONValue.self, from: try #require(transport.requests.last?.httpBody))
        #expect(body == ["text": "the parser", "label": "Run the quality gate", "action": "quality_gate"])

        transport.stream([.head(200), sseBytes("id: 1\nevent: stream_end\ndata: {\"type\": \"stream_end\"}\n\n")])
        let plain = NextStep(label: "Deploy", prompt: "deploy it")
        for try await _ in makeClient(transport).turn("s1", text: plain.prompt, step: plain) {}
        let second = try JSONDecoder().decode(
            JSONValue.self, from: try #require(transport.requests.last?.httpBody))
        #expect(second == ["text": "deploy it", "label": "Deploy"])
    }

    @Test func aWholeNumberIsSentAsOne() throws {
        let data = try JSONEncoder().encode(JSONValue.object(["max_rounds": .number(3), "threshold": .number(0.3)]))
        let text = String(decoding: data, as: UTF8.self)
        #expect(text.contains(#""max_rounds":3"#))
        #expect(!text.contains("3.0"))
        #expect(text.contains("0.3"))
    }
}
