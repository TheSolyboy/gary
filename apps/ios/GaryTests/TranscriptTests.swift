import Foundation
import GaryKit
import Testing

// The same event sequences as apps/desktop/src/lib/transcript.test.ts.

@Suite("A live turn")
struct LiveTurnTests {
    @Test func streamsTextToolRowsAndUsageIntoOneAnswer() {
        var ev = Events()
        var t = Transcript()
        t.startTurn(text: "list the files")
        #expect(t.running)
        t.apply([
            ev("memory_recalled", ["ms": 320, "results": 5, "outcome": "ok"]),
            ev("text_delta", ["text": "Let me "]),
            ev("text_delta", ["text": "look."]),
            ev("step_usage", ["input_tokens": 10, "output_tokens": 5, "cache_read_tokens": 100, "cache_write_tokens": 0]),
            ev("tool_started", ["id": "t1", "name": "terminal", "summary": "ls -la"]),
            ev("tool_finished", ["id": "t1", "name": "terminal", "is_error": false, "seconds": 0.4, "preview": "total 8\n..."]),
            ev("text_delta", ["text": "Two files."]),
            ev("turn_done", ["stop_reason": "end_turn"]),
            ev("stream_end"),
        ])
        #expect(t.kinds == ["user", "recall", "text", "tools", "text"])
        #expect(t.text(at: 2) == "Let me look.")
        let rows = t.tools(at: 3)
        #expect(rows.count == 1)
        #expect(rows[0].id == "t1")
        #expect(rows[0].summary == "ls -la")
        #expect(rows[0].status == .ok)
        #expect(rows[0].seconds == 0.4)
        #expect(rows[0].preview == "total 8")
        #expect(!t.running)
        #expect(t.seq == 9)
        #expect(t.contextTokens == 115)
    }

    @Test func ignoresEventsItHasAlreadyDrawnSoAttachingAgainIsSafe() {
        var ev = Events()
        let first = [ev("text_delta", ["text": "A"]), ev("text_delta", ["text": "B"])]
        var t = Transcript()
        t.startTurn(text: "q")
        t.apply(first)
        t.apply([first[0], first[1], ev("text_delta", ["text": "C"])])
        #expect(t.text(at: 1) == "ABC")
    }

    @Test func showsErrorsAndStopReasons() {
        var ev = Events()
        var t = Transcript()
        t.startTurn(text: "q")
        t.apply([
            ev("turn_done", ["stop_reason": "max_tokens", "detail": nil]),
            ev("turn_error", ["message": "APIError: overloaded"]),
            ev("stream_end"),
        ])
        #expect(Array(t.items.dropFirst()).map(\.kind) == ["notice", "notice"])
        #expect(t.text(at: 1) == "Stopped (max_tokens)")
        #expect(t.text(at: 2) == "APIError: overloaded")
        if case .notice(_, let tone, _) = t.items[2] { #expect(tone == .error) }
    }

    @Test func aCompactionSaysWhyItCouldNotMakeRoom() {
        var ev = Events()
        var t = Transcript()
        t.startTurn(text: "q")
        let notice = "Compaction could only bring this chat down to 52 000 tokens."
        t.apply([
            ev("context_compacted", ["tokens_before": 64000, "tokens_after": 30000, "summarized": true]),
            ev(
                "context_compacted",
                ["tokens_before": 68000, "tokens_after": 52000, "summarized": true, "notice": .string(notice)]),
        ])
        #expect(Array(t.items.dropFirst()).map(\.kind) == ["compacted", "compacted", "notice"])
        #expect(t.text(at: 3) == notice)
        if case .notice(_, let tone, _) = t.items[3] { #expect(tone == .muted) }
    }

    @Test func anInterruptStopsTheRunningRows() {
        var ev = Events()
        var t = Transcript()
        t.startTurn(text: "q")
        t.apply([ev("tool_started", ["id": "t1", "name": "terminal", "summary": "sleep 60"]), ev("interrupted")])
        #expect(!t.running)
        #expect(t.tools(at: 1).first?.status == .stopped)
        #expect(t.text(at: 2) == "Interrupted.")
    }
}

@Suite("Approvals")
struct ApprovalTests {
    func waiting() -> (Transcript, Events) {
        var ev = Events()
        var t = Transcript()
        t.startTurn(text: "delete it")
        t.apply([
            ev("tool_started", ["id": "t1", "name": "terminal", "summary": "rm -rf junk"]),
            ev("approval_needed", ["id": "t1", "name": "terminal", "summary": "rm -rf junk", "reason": "deletes files"]),
        ])
        return (t, ev)
    }

    @Test func aPendingApprovalWaitsForAButton() {
        let (t, _) = waiting()
        let pending = t.pendingApprovals
        #expect(pending.count == 1)
        #expect(pending[0].id == "t1")
        #expect(pending[0].status == .waiting)
        #expect(pending[0].approval == Approval(reason: "deletes files", state: .pending))
    }

    @Test func approveRunsTheToolAndTheRowEndsOK() {
        var (t, ev) = waiting()
        t.answerApproval(id: "t1", approved: true)
        #expect(t.pendingApprovals.isEmpty)
        #expect(t.tools(at: 1)[0].status == .running)
        #expect(t.tools(at: 1)[0].approval?.state == .approved)
        t.apply(ev("tool_finished", ["id": "t1", "is_error": false, "seconds": 0.1, "preview": ""]))
        #expect(t.tools(at: 1)[0].status == .ok)
        #expect(t.tools(at: 1)[0].approval?.state == .approved)
    }

    @Test func denyEndsTheRowAsDeniedEvenThoughTheToolReportsAnError() {
        var (t, ev) = waiting()
        t.answerApproval(id: "t1", approved: false)
        t.apply(ev("tool_finished", ["id": "t1", "is_error": true, "seconds": 0, "preview": "The user denied"]))
        #expect(t.tools(at: 1)[0].status == .denied)
        #expect(t.tools(at: 1)[0].approval?.state == .denied)
    }

    @Test func aFailedAnswerCanBeGivenAgain() {
        var (t, _) = waiting()
        t.answerApproval(id: "t1", approved: true)
        t.approvalFailed(id: "t1")
        #expect(t.pendingApprovals.count == 1)
    }
}

@Suite("Stored sessions")
struct StoredSessionTests {
    let messages: [StoredMessage] = [
        StoredMessage(role: "user", text: "Read /etc/hostname"),
        StoredMessage(role: "assistant", content: [
            ContentBlock(type: "thinking", text: ""),
            ContentBlock(type: "tool_use", id: "a", name: "read_file", summary: "/etc/hostname"),
            ContentBlock(type: "tool_use", id: "b", name: "terminal", summary: "rm x"),
        ]),
        StoredMessage(role: "user", content: [
            ContentBlock(type: "tool_result", toolUseID: "a", content: "     1\thomebox"),
            ContentBlock(type: "tool_result", toolUseID: "b", content: "The user denied this action.", isError: true),
        ]),
        StoredMessage(role: "assistant", content: [ContentBlock(type: "text", text: "It says `homebox`.")]),
        StoredMessage(role: "user", text: summaryPrefix + "We talked."),
    ]

    @Test func drawsTheSameRowsAsALiveTurn() {
        let t = Transcript.from(messages: messages)
        #expect(t.kinds == ["user", "tools", "text", "summary"])
        let rows = t.tools(at: 1)
        #expect(rows.map(\.name) == ["read_file", "terminal"])
        #expect(rows[0].summary == "/etc/hostname")
        #expect(rows[0].status == .ok)
        #expect(rows[0].preview == "homebox")
        #expect(rows[1].status == .denied)
        #expect(t.text(at: 3) == "We talked.")
        #expect(t.toolCounts.map { $0.0 } == ["read_file", "terminal"])
        #expect(t.toolCounts.map { $0.1 } == [1, 1])
    }

    @Test func cutsAtTheRunningTurnsPromptSoAReplayDoesNotDrawItTwice() {
        let running =
            Array(messages.prefix(4)) + [
                StoredMessage(role: "user", text: "next"),
                StoredMessage(role: "assistant", content: [ContentBlock(type: "tool_use", id: "c", name: "terminal")]),
                StoredMessage(role: "user", content: [ContentBlock(type: "tool_result", toolUseID: "c", content: "")]),
            ]
        let kept = Transcript.beforeRunningTurn(running)
        #expect(kept.count == 5)
        #expect(kept[4].content == [ContentBlock(type: "text", text: "next")])
    }

    @Test func readsStoredMessagesAsGaryServeSendsThem() throws {
        let json = #"""
            {"id":"s1","profile":"default","title":"Hi","model":"anthropic/claude","cwd":"/","created_at":1,"updated_at":2,
             "message_count":2,"context_tokens":null,"context_window":200000,"compact_at":150000,"running":false,
             "usage":{"input_tokens":1},
             "messages":[{"role":"user","content":"hello"},
                         {"role":"user","content":[{"type":"attachment","id":"u1","name":"a.png","media_type":"image/png","size":10,"kind":"image"}]},
                         {"role":"assistant","content":[{"type":"text","text":"Hi."},{"type":"tool_use","id":"x","name":"terminal","input":{"command":"ls"},"summary":"ls"}]}]}
            """#
        let detail = try JSONDecoder().decode(SessionDetail.self, from: Data(json.utf8))
        #expect(detail.id == "s1")
        #expect(detail.summary.agentID == "gary")
        let t = Transcript.from(messages: detail.messages)
        #expect(t.kinds == ["user", "user", "text", "tools"])
        if case .user(_, _, let files) = t.items[1] {
            #expect(files.map(\.name) == ["a.png"])
            #expect(files.first?.kind == "image")
        } else {
            Issue.record("the second item is not the attachment")
        }
    }
}

@Suite("A run of tool calls as one group")
struct ToolGroupTests {
    func row(_ name: String, _ status: ToolStatus = .ok, approval: Approval? = nil) -> ToolRow {
        ToolRow(id: "\(name)-\(UUID().uuidString)", name: name, status: status, approval: approval)
    }

    @Test func saysWhatTheRunDidInPlainWords() {
        #expect(
            groupSummary([row("terminal"), row("read_file"), row("terminal"), row("read_file"), row("terminal")])
                == "Ran 3 commands, read 2 files")
        #expect(
            groupSummary([row("patch_file"), row("web_search"), row("mcp_call"), row("weird_tool")])
                == "Edited 1 file, searched the web once, called 1 MCP tool, used 1 tool")
    }

    @Test func saysWhatRunsRightNowWhileTheGroupIsLive() {
        #expect(groupDoing([row("read_file"), row("terminal", .running)]) == "running")
        #expect(groupDoing([row("terminal", .waiting)]) == "waiting for approval")
        #expect(groupDoing([row("terminal")]) == nil)
    }

    @Test func foldsToNothingButWhatMustStayVisible() {
        let rows = [row("terminal"), row("read_file", .error), row("terminal", .denied), row("terminal")]
        #expect(visibleRows(rows, open: false).map(\.status) == [.error, .denied])
        #expect(visibleRows(rows, open: true).count == 4)
        let waiting = row("terminal", .waiting, approval: Approval(reason: "rm -rf", state: .pending))
        #expect(visibleRows([row("terminal"), waiting], open: false) == [waiting])
        #expect(visibleRows([row("terminal"), row("terminal", .running)], open: false).map(\.status) == [.running])
    }

    @Test func leavesASingleCallAsAPlainRow() {
        let one = [row("terminal")]
        #expect(visibleRows(one, open: false) == one)
        #expect(groupFrom == 2)
    }

    @Test func groupsConsecutiveCallsAndTextBetweenStartsANewGroup() {
        var t = Transcript()
        t.startTurn(text: "go")
        t.apply([
            WireEvent("tool_started", seq: 1, ["id": "a", "name": "terminal", "summary": "ls"]),
            WireEvent("tool_finished", seq: 2, ["id": "a", "seconds": 0.1]),
            WireEvent("tool_started", seq: 3, ["id": "b", "name": "read_file", "summary": "x"]),
            WireEvent("tool_finished", seq: 4, ["id": "b", "seconds": 0.1]),
            WireEvent("text_delta", seq: 5, ["text": "Now the next part."]),
            WireEvent("tool_started", seq: 6, ["id": "c", "name": "terminal", "summary": "pwd"]),
        ])
        let sizes = t.items.compactMap { item -> Int? in
            if case .tools(_, let rows) = item { return rows.count }
            return nil
        }
        #expect(sizes == [2, 1])
    }

    @Test func groupsTheCallsOfAStoredTurnAcrossModelSteps() {
        let t = Transcript.from(messages: [
            StoredMessage(role: "user", text: "go"),
            StoredMessage(role: "assistant", content: [ContentBlock(type: "tool_use", id: "1", name: "terminal", summary: "ls")]),
            StoredMessage(role: "user", content: [ContentBlock(type: "tool_result", toolUseID: "1", content: "a")]),
            StoredMessage(role: "assistant", content: [ContentBlock(type: "tool_use", id: "2", name: "read_file", summary: "a")]),
            StoredMessage(role: "user", content: [ContentBlock(type: "tool_result", toolUseID: "2", content: "boom", isError: true)]),
            StoredMessage(role: "assistant", content: [ContentBlock(type: "text", text: "Done.")]),
        ])
        let rows = t.tools(at: 1)
        #expect(groupSummary(rows) == "Ran 1 command, read 1 file")
        #expect(visibleRows(rows, open: false).map(\.id) == ["2"])
    }

    @Test func recallAddedToAStoredMessageIsARowNotTheUsersWords() {
        let t = Transcript.from(messages: [
            StoredMessage(role: "user", content: [
                ContentBlock(type: "text", text: "Hi"),
                ContentBlock(type: "text", text: "[Memories from earlier sessions that may be relevant.]\n- One. (2026-11-26)\n- Two."),
                ContentBlock(type: "text", text: "[Gary note] process p1 ended"),
            ]),
        ])
        guard case .user(_, let text, _)? = t.items.first else {
            Issue.record("no user item"); return
        }
        #expect(text == "Hi")
        guard case .recall(_, _, let results, _)? = t.items.last else {
            Issue.record("no recall row"); return
        }
        #expect(results == 2)
        #expect(recallText(outcome: "ok", results: 2, ms: -1) == "recalled 2 memories")
    }
}

@Suite("Questions")
struct QuestionTests {
    @Test func aClarifyQuestionWaitsAndIsAnswered() {
        var ev = Events()
        var t = Transcript()
        t.startTurn(text: "plan it")
        t.apply([
            ev("tool_started", ["id": "q1", "name": "clarify", "summary": "Which one?"]),
            ev("clarify_needed", ["id": "q1", "question": "Which one?", "choices": .array([.string("A"), .string("B")])]),
        ])
        #expect(t.row(id: "q1")?.question?.state == .pending)
        #expect(t.row(id: "q1")?.question?.choices == ["A", "B"])
        #expect(t.row(id: "q1")?.status == .waiting)
        t.answerQuestion(id: "q1", answer: "B")
        #expect(t.row(id: "q1")?.question?.state == .sending)
        t.apply([ev("tool_finished", ["id": "q1", "name": "clarify", "preview": "The user answered: B", "is_error": false])])
        #expect(t.row(id: "q1")?.question?.state == .answered)
        #expect(t.row(id: "q1")?.question?.answer == "B")
        #expect(t.row(id: "q1")?.status == .ok)
    }
}

@Suite("Files Gary sent")
struct SentFileTests {
    @Test func aSentImageIsDrawnAfterItsCallLiveAndFromHistory() {
        let png: JSONValue = .object([
            "type": .string("attachment"), "id": .string("aaaaaaaaaaaaaaaa"), "name": .string("banner.png"),
            "media_type": .string("image/png"), "size": .number(10), "kind": .string("image"),
        ])
        var ev = Events()
        var t = Transcript()
        t.startTurn(text: "send it")
        t.apply([
            ev("tool_started", ["id": "c1", "name": "send_file", "summary": "banner.png"]),
            ev("tool_finished", ["id": "c1", "name": "send_file", "preview": "Sent", "is_error": false, "sent": .array([png])]),
        ])
        guard case .sent(_, let files)? = t.items.last else { Issue.record("no sent item"); return }
        #expect(files.map(\.name) == ["banner.png"])
        let stored = Transcript.from(messages: [
            StoredMessage(role: "user", text: "send it"),
            StoredMessage(role: "assistant", content: [ContentBlock(type: "tool_use", id: "c1", name: "send_file", summary: "banner.png")]),
            StoredMessage(role: "user", content: [ContentBlock(type: "tool_result", toolUseID: "c1", content: .array([.object(["type": .string("text"), "text": .string("Sent")]), png]))]),
        ])
        #expect(stored.items.contains { $0.kind == "sent" })
    }
}

// A turn the daemon stopped for going in circles (tests/test_progress.py): the same turn_error
// and stored notice as the step limit, and its notes to the model in tool-result messages
// marked auto. The same cases as apps/desktop/src/lib/transcript.test.ts.
@Suite("A turn stopped for no progress")
struct NoProgressTests {
    static let notice =
        "Stopped: no progress. The last tool calls only brought back what had already been seen in this turn, even after the model was told. Say \"continue\" to go on."
    static let report = "The web service fails at start: port 8080 is already in use."

    static func call(_ id: String) -> StoredMessage {
        StoredMessage(
            role: "assistant",
            content: [
                ContentBlock(type: "text", text: "Reading the log."),
                ContentBlock(type: "tool_use", id: id, name: "terminal", summary: "journalctl -u web"),
            ])
    }

    static func result(_ id: String, note: String? = nil) -> StoredMessage {
        var content = [
            ContentBlock(type: "tool_result", toolUseID: id, content: .string("Dec 15 10:42:11 box web[4107]: error"))
        ]
        if let note { content.append(ContentBlock(type: "text", text: note)) }
        return StoredMessage(
            role: "user", content: content, meta: note == nil ? nil : .object(["auto": .string("progress")]))
    }

    static var stored: [StoredMessage] {
        [
            StoredMessage(role: "user", text: "Make it listen on 8081."),
            call("a"),
            result("a"),
            call("b"),
            result("b", note: "[Gary: no progress] 3 of your recent tool calls returned nothing new."),
            call("c"),
            result("c", note: "[Gary: stopped] Your tool calls kept returning what you had already seen."),
            StoredMessage(
                role: "assistant",
                content: [ContentBlock(type: "text", text: report), ContentBlock(type: "text", text: notice)]),
        ]
    }

    @Test func liveTheReportStreamsThenTheReasonAsAnErrorNotice() {
        var ev = Events()
        var t = Transcript()
        t.startTurn(text: "Make it listen on 8081.")
        t.apply([
            ev("tool_started", ["id": "c", "name": "terminal", "summary": "journalctl -u web"]),
            ev("tool_finished", ["id": "c", "name": "terminal", "is_error": false, "seconds": 0.1, "preview": "Dec 15"]),
            ev("text_delta", ["text": .string(NoProgressTests.report)]),
            ev("turn_error", ["message": .string(NoProgressTests.notice)]),
            ev("stream_end"),
        ])
        let last = t.items.count - 1
        #expect(t.text(at: last - 1) == NoProgressTests.report)
        #expect(t.text(at: last) == NoProgressTests.notice)
        if case .notice(_, let tone, _) = t.items[last] { #expect(tone == .error) }
        #expect(!t.running)
    }

    @Test func reopenedTheNotesStayHiddenAndTheReportAndReasonShow() {
        let t = Transcript.from(messages: NoProgressTests.stored)
        let users = t.items.filter { $0.kind == "user" }
        #expect(users.count == 1)
        let texts = t.items.indices.compactMap { t.text(at: $0) }
        #expect(!texts.contains { $0.contains("[Gary: no progress]") || $0.contains("[Gary: stopped]") })
        #expect(texts.last == "\(NoProgressTests.report)\n\n\(NoProgressTests.notice)")
        let rows = t.items.indices.flatMap { t.tools(at: $0) }
        #expect(rows.map(\.status) == [.ok, .ok, .ok])
        #expect(Transcript.beforeRunningTurn(NoProgressTests.stored).count == 1)
    }
}
