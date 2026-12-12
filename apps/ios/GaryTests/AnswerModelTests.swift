import Foundation
import GaryKit
import Testing

// The same cases as apps/desktop/src/lib/answerModel.test.ts: the header over an answer names the
// model that wrote it.

private let opus = "claude/claude-opus-5-5"
private let haiku = "claude/claude-haiku-5-5"
private let sonnet = "claude/claude-sonnet-5-5"

private func said(_ text: String, model: String? = nil) -> StoredMessage {
    StoredMessage(
        role: "assistant", content: [ContentBlock(type: "text", text: text)],
        meta: model.map { .object(["model": .string($0)]) })
}

private func answer(_ t: Transcript) -> [Item] { t.items.filter { $0.kind != "user" } }

@Suite("The model named over an answer")
struct AnswerModelTests {
    @Test func isTheVoiceModelsWhileASpokenAnswerStreamsInAChatOnAnotherModel() {
        var ev = Events()
        var t = Transcript()
        t.startTurn(text: "hello?")
        t.apply([ev("step_started", ["model": .string(haiku)]), ev("text_delta", ["text": "Hi!"])])
        #expect(t.answerModels(of: answer(t)).model == haiku)
        #expect(t.answerModels(of: answer(t)).by == nil)
        t.apply([ev("turn_done", ["stop_reason": "end_turn"]), ev("stream_end")])
        #expect(t.answerModels(of: answer(t)).model == haiku)
        #expect(t.step == nil)
    }

    @Test func namesTheModelOfAStepThatOnlyCallsTools() {
        var ev = Events()
        var t = Transcript()
        t.startTurn(text: "read it")
        t.apply([
            ev("step_started", ["model": .string(haiku)]),
            ev("tool_started", ["id": "a", "name": "read_file", "summary": "a.py"]),
        ])
        #expect(t.writers(of: answer(t)) == [haiku])
    }

    @Test func aTurnThatWentOverToAnotherModelSaysWhoWentOn() {
        var ev = Events()
        var t = Transcript()
        t.startTurn(text: "go")
        t.apply([
            ev("step_started", ["model": .string(opus)]),
            ev("retrying", ["seconds": 2, "attempt": 1, "attempts": 3, "model": .string(opus), "reason": "529"]),
            ev("model_fallback", ["model": .string(opus), "fallback": .string(sonnet), "reason": "529"]),
            ev("step_started", ["model": .string(sonnet)]),
            ev("text_delta", ["text": "On the spare."]),
        ])
        // Opus wrote nothing: the answer is Sonnet's, once
        #expect(t.answerModels(of: answer(t)).model == sonnet)
        #expect(t.answerModels(of: answer(t)).by == nil)
        t.apply([
            ev("tool_started", ["id": "a", "name": "read_file", "summary": "a.py"]),
            ev("step_started", ["model": .string(haiku)]),
            ev("text_delta", ["text": "Done."]),
        ])
        let who = t.answerModels(of: answer(t))
        #expect(who.model == sonnet)
        #expect(who.by == haiku)
    }

    @Test func aDaemonThatDoesNotSayLeavesTheChatsModel() {
        var ev = Events()
        var t = Transcript()
        t.startTurn(text: "hi")
        t.apply([ev("text_delta", ["text": "Hi."]), ev("stream_end")])
        #expect(t.models.isEmpty)
        #expect(t.answerModels(of: answer(t)).model == nil)
    }

    @Test func doesNotStampALaterTurnOnAnOlderDaemonWithTheLastTurnsModel() {
        var ev = Events()
        var t = Transcript()
        t.startTurn(text: "one")
        t.apply([ev("step_started", ["model": .string(haiku)]), ev("text_delta", ["text": "A"]), ev("stream_end")])
        t.startTurn(text: "two")
        t.apply([ev("text_delta", ["text": "B"])])
        #expect(Array(t.models.values) == [haiku])
    }

    @Test func fromHistoryIsWhatWroteEachAnswer() {
        let t = Transcript.from(messages: [
            StoredMessage(role: "user", text: "one"),
            said("First, on Opus.", model: opus),
            StoredMessage(role: "user", text: "two (spoken)"),
            said("Second, on Haiku.", model: haiku),
            StoredMessage(role: "user", text: "three, an old message"),
            said("Third, with no record."),
        ])
        let texts = answer(t)
        #expect(texts.count == 3)
        #expect(t.answerModels(of: [texts[0]]).model == opus)
        #expect(t.answerModels(of: [texts[1]]).model == haiku)
        #expect(t.answerModels(of: [texts[2]]).model == nil)
    }

    @Test func fromHistoryNamesEveryStepOfATurnThatWentOverToAnotherModel() {
        let t = Transcript.from(messages: [
            StoredMessage(role: "user", text: "go"),
            StoredMessage(
                role: "assistant", content: [ContentBlock(type: "tool_use", id: "a", name: "read_file")],
                meta: .object(["model": .string(sonnet)])),
            StoredMessage(role: "user", content: [ContentBlock(type: "tool_result", toolUseID: "a", content: "x")]),
            said("Done.", model: haiku),
        ])
        let who = t.answerModels(of: answer(t))
        #expect(who.model == sonnet)
        #expect(who.by == haiku)
    }

    @Test func theStoredTurnLooksLikeTheLiveOne() {
        var ev = Events()
        var live = Transcript()
        live.startTurn(text: "hello?")
        live.apply([ev("step_started", ["model": .string(haiku)]), ev("text_delta", ["text": "Hi!"]), ev("stream_end")])
        let stored = Transcript.from(messages: [StoredMessage(role: "user", text: "hello?"), said("Hi!", model: haiku)])
        #expect(live.answerModels(of: answer(live)) == stored.answerModels(of: answer(stored)))
    }
}
