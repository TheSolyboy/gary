import Foundation
import GaryKit
import Testing

// Delegation that does not block the chat (API 35, docs/design/agentic.md): the subagents of a
// delegate call that returned at once stay live under its row, an approval one of them asks is a
// row with the usual card, and their report turn starts with a note. The events are what gary
// serve (gary/server/app.py) sends.

@Suite("Delegation in the background: live subagents, their approvals, the report turn")
struct DelegationTests {
    static func event(_ type: String, seq: Int, _ fields: [String: JSONValue]) -> WireEvent {
        WireEvent(type, seq: seq, fields)
    }

    /// A turn that delegates two tasks and ends at once, the subagents still working.
    static func handedOff() -> Transcript {
        var t = Transcript()
        t.startTurn(text: "look at A and B")
        t.apply(event("tool_started", seq: 1, ["id": .string("d1"), "name": .string("delegate"), "summary": .string("2 tasks")]))
        t.apply(event("subagent_started", seq: 2, ["call_id": .string("d1"), "child_id": .string("c1"), "name": .string("alpha")]))
        t.apply(event("subagent_started", seq: 3, ["call_id": .string("d1"), "child_id": .string("c2"), "name": .string("beta")]))
        t.apply(event("tool_finished", seq: 4, ["id": .string("d1"), "name": .string("delegate"), "is_error": .bool(false), "seconds": .number(0), "preview": .string("Started 2")]))
        t.apply(event("text_delta", seq: 5, ["text": .string("Handed both off.")]))
        t.apply(event("stream_end", seq: 6, [:]))
        return t
    }

    @Test func theSubagentsStayLiveWhenTheTurnThatStartedThemEnds() {
        let t = Self.handedOff()
        #expect(!t.running)
        #expect(workingChildren(t).map(\.id) == ["c1", "c2"])
        #expect(t.row(id: "d1")?.status == .ok)
    }

    @Test func aCallThatWaitedStopsItsSubagentsWhenItsTurnIsStopped() {
        var t = Transcript()
        t.startTurn(text: "go")
        t.apply(Self.event("tool_started", seq: 1, ["id": .string("d1"), "name": .string("delegate")]))
        t.apply(Self.event("subagent_started", seq: 2, ["call_id": .string("d1"), "child_id": .string("c1"), "name": .string("alpha")]))
        t.apply(Self.event("interrupted", seq: 3, [:]))
        #expect(workingChildren(t).isEmpty)
        #expect(t.row(id: "d1")?.children.first?.state == "stopped")
    }

    @Test func theWatchKeepsTheirRowsLiveWhileNoTurnRuns() {
        var t = Self.handedOff()
        t.apply(Self.event("subagent_update", seq: 0, ["child_id": .string("c2"), "doing": .string("read_file notes.md")]))
        #expect(t.row(id: "d1")?.children.last?.line == "read_file notes.md")
        t.apply(Self.event("subagent_finished", seq: 0, ["child_id": .string("c1"), "state": .string("stopped")]))
        t.apply(Self.event("subagent_finished", seq: 0, ["child_id": .string("c2"), "state": .string("done")]))
        #expect(workingChildren(t).isEmpty)
        #expect(t.row(id: "d1")?.children.map(\.line) == ["stopped", "done"])
    }

    @Test func aSubagentsApprovalIsARowWithTheUsualCard() {
        var t = Self.handedOff()
        // a delegate turn that holds it, while the chat is otherwise idle (its events follow on)
        t.running = true
        t.apply(Self.event("approval_needed", seq: 7, [
            "id": .string("a1"), "name": .string("terminal"), "summary": .string("rm -rf scratch"),
            "reason": .string("Deletes files"), "child": .string("alpha"), "child_id": .string("c1"),
        ]))
        let asked = t.row(id: "a1")
        #expect(asked?.status == .waiting && asked?.approval?.state == .pending)
        #expect(asked?.approval?.reason == "alpha asks. Deletes files")
        #expect(t.row(id: "d1")?.children.first?.line == "waiting for approval")
        t.answerApproval(id: "a1", approved: true)
        t.apply(Self.event("stream_end", seq: 8, [:]))
        // the subagent goes on: its approval row is not stopped with the turn that held it
        #expect(t.row(id: "a1")?.status == .ok)
        t.apply(Self.event("subagent_update", seq: 0, ["child_id": .string("c1"), "doing": .string("terminal rm -rf scratch")]))
        #expect(t.row(id: "a1")?.approval?.state == .approved)
        #expect(t.row(id: "d1")?.children.first?.approvalID == nil)
    }

    @Test func theReportTurnStartsWithANoteOnce() {
        var t = Self.handedOff()
        let reported = Self.event("subagents_reported", seq: 1, [
            "call_id": .string("d1"),
            "children": .array([
                .object(["child_id": .string("c1"), "name": .string("alpha"), "state": .string("stopped")]),
                .object(["child_id": .string("c2"), "name": .string("beta"), "state": .string("done")]),
            ]),
            "interrupted": .bool(false),
        ])
        let text = "The subagents you delegated to are done: alpha (stopped), beta (done)."
        #expect(subagentsNote(reported) == text)
        t.running = true
        var first = reported
        first.seq = 7
        t.apply(first)
        var again = reported
        again.seq = 0
        t.apply(again)
        let notes = t.items.compactMap { item -> String? in
            if case .notice(_, .note, let said) = item { return said }
            return nil
        }
        #expect(notes == [text])
    }

    @Test func aStoredReportTurnAndTheChatsSubagentsAreDrawnFromTheSession() throws {
        let json = #"""
        {"id": "s1", "profile": "default", "agent": "gary", "title": "x", "model": "fake/fake-1", "cwd": "", "created_at": 1, "updated_at": 2, "effort": null, "running": false,
         "children": [{"id": "c1", "title": "Subagent: alpha", "parent_call": "d1", "run_state": "running", "model": "fake/fake-1"}],
         "messages": [
          {"role": "user", "content": [{"type": "text", "text": "look at A"}]},
          {"role": "assistant", "content": [{"type": "tool_use", "id": "d1", "name": "delegate", "input": {"tasks": [{"goal": "A"}]}}]},
          {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "d1", "content": "Started 1 subagent(s) in the background: alpha."}]},
          {"role": "assistant", "content": [{"type": "text", "text": "Handed it off."}]},
          {"role": "user", "content": [{"type": "text", "text": "[Gary note] The subagents you delegated to are done: alpha (done).\n\n## alpha: done in 3 s, 1 requests\nA is fine.\n\nThis note comes from Gary, not from the user."}]},
          {"role": "assistant", "content": [{"type": "text", "text": "A is fine."}]}
         ]}
        """#
        let detail = try JSONDecoder().decode(SessionDetail.self, from: Data(json.utf8))
        #expect(detail.children == [ChildSession(id: "c1", title: "Subagent: alpha", parentCall: "d1", runState: "running")])
        let t = Transcript.from(messages: detail.messages, children: detail.children)
        #expect(t.row(id: "d1")?.children.map(\.name) == ["alpha"])
        #expect(workingChildren(t).count == 1)
        let notes = t.items.compactMap { item -> String? in
            if case .notice(_, .note, let said) = item { return said }
            return nil
        }
        #expect(notes == ["The subagents you delegated to are done: alpha (done)."])
        // the note is not drawn as the owner's words
        let said = t.items.compactMap { item -> String? in
            if case .user(_, let text, _) = item { return text }
            return nil
        }
        #expect(said == ["look at A"])
    }

    @Test func voiceModeSaysASubagentWorksWhileItWorksInTheBackground() {
        #expect(voiceHelperLine(Self.handedOff()) == "A subagent is working on it · 2 tasks")
    }

    @Test func backgroundDelegationIsApi35() {
        #expect(hasBackgroundDelegation(35) && !hasBackgroundDelegation(34) && !hasBackgroundDelegation(nil))
    }
}
