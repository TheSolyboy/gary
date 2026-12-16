import Foundation
import GaryKit
import Testing

// Auto (docs/design/auto.md, API 34): the shapes the daemon answers (copied from the handoff at the
// end of the design note, captured from the daemon with its fake model), the hand-over as one line
// of the transcript (live and from history), the overrule for one message, "ask the smart model
// instead", and the usage split. The same cases as apps/desktop/src/lib/auto.test.ts where the
// desktop has them.

private let opus = "claude/claude-opus-5-5"
private let haiku = "claude/claude-haiku-5-5"

private func decode<T: Decodable>(_ json: String, as type: T.Type = T.self) throws -> T {
    try JSONDecoder().decode(T.self, from: Data(json.utf8))
}

private func assistant(_ blocks: [ContentBlock], model: String) -> StoredMessage {
    StoredMessage(role: "assistant", content: blocks, meta: .object(["model": .string(model)]))
}

private func handOverCall(_ id: String = "toolu_1", reason: String = "a proof with a catch") -> ContentBlock {
    ContentBlock(type: "tool_use", id: id, name: "hand_over", summary: reason, input: .object(["reason": .string(reason)]))
}

private func result(_ id: String, _ text: String, error: Bool = false) -> StoredMessage {
    StoredMessage(
        role: "user",
        content: [ContentBlock(type: "tool_result", toolUseID: id, content: .string(text), isError: error)])
}

private func hands(_ t: Transcript) -> [HandOver] {
    t.items.compactMap { item in
        if case .handover(_, let hand) = item { return hand }
        return nil
    }
}

private func userKeys(_ t: Transcript) -> [String] {
    t.items.compactMap { item in
        if case .user(let key, _, _) = item { return key }
        return nil
    }
}

@Suite("Auto: what the daemon answers")
struct AutoShapeTests {
    static let models = """
        {"providers": [{"name": "claude", "access": "subscription", "models": ["claude-opus-5-5", "claude-haiku-5-5"]}],
         "efforts": ["low", "medium"], "default_effort": "medium",
         "auto": {"fast": "claude/claude-haiku-5-5", "fast_effort": "low", "smart": "claude/claude-opus-5-5",
                  "smart_effort": "", "default": false}}
        """

    @Test func theModelsListSaysWhatAutoRunsOn() throws {
        let models: Models = try decode(Self.models)
        let auto = try #require(models.auto)
        #expect(auto.fast == haiku && auto.smart == opus && auto.fastEffort == "low")
        #expect(auto.smartEffort == "" && !auto.isDefault && auto.hasFast)
        #expect(auto.line == "Haiku 5.5 answers, hands hard messages to Opus 5.5")
        // Auto is not a model: the picker's list is what it was
        #expect(models.all == [opus, haiku])
    }

    @Test func aDaemonWithoutAutoHasNoTraceOfIt() throws {
        let models: Models = try decode(ModelEffortTests.realModels)
        #expect(models.auto == nil)
        let session: SessionSummary = try decode(ModelEffortTests.detail(id: "s1", model: opus, effort: nil))
        #expect(session.auto == nil && !session.isAuto)
        let agent: Agent = try decode(#"{"id": "gary", "name": "Gary"}"#)
        #expect(!agent.auto)
        #expect(!hasAuto(33) && !hasAuto(nil) && hasAuto(34) && hasAuto(35))
    }

    @Test func noFastModelSaysSoInsteadOfAnEmptyLine() throws {
        let none: AutoSetup = try decode(
            #"{"fast": "", "fast_effort": "low", "smart": "claude/claude-opus-5-5", "smart_effort": "", "default": false}"#)
        #expect(!none.hasFast)
        #expect(none.line == autoNeedsFast)
    }

    @Test func aSessionInAutoHasTheSmartModelAsItsModel() throws {
        let session: SessionSummary = try decode(
            #"{"id": "20261216-090149-5ef8", "model": "claude/claude-opus-5-5", "auto": true, "effort": null}"#)
        #expect(session.isAuto && session.model == opus)
    }

    @Test func theConfigHasTheSettingsAsWrittenAndWhatTheyComeTo() throws {
        let config: ConfigState = try decode(
            """
            {"model": "claude/claude-opus-5-5", "efforts": ["low", "medium"],
             "agents": [{"id": "gary", "name": "Gary", "auto": null}, {"id": "merlin", "name": "Merlin", "auto": true}],
             "auto": {"fast": "", "fast_effort": "", "smart": "", "smart_effort": "", "default": false,
                      "resolved": {"fast": "claude/claude-haiku-5-5", "fast_effort": "low",
                                   "smart": "claude/claude-opus-5-5", "smart_effort": "", "default": false}}}
            """)
        let auto = try #require(config.auto)
        #expect(auto.fast == "" && auto.smart == "" && !auto.isDefault)
        #expect(auto.resolved?.fast == haiku && auto.resolved?.fastEffort == "low")
        #expect(config.agents?[0].auto == nil && config.agents?[1].auto == true)
        let older: ConfigState = try decode(#"{"model": "claude/claude-opus-5-5"}"#)
        #expect(older.auto == nil)
    }

    @Test func theAgentsListSaysWhichStartInAuto() throws {
        let agent: Agent = try decode(#"{"id": "merlin", "name": "Merlin", "auto": true}"#)
        #expect(agent.auto)
    }

    @Test func theUsageSplitDecodesWithNullTimes() throws {
        let usage: Usage = try decode(
            """
            {"daily": [], "by_model": [], "auto": {"week": {"turns": 3, "routes": {"fast": 1, "handed": 1, "smart": 1},
              "reasons": {"auto": 2, "again": 1},
              "fast": {"input_tokens": 30, "output_tokens": 13, "cache_read_tokens": 0, "cache_write_tokens": 0, "requests": 2},
              "smart": {"input_tokens": 20, "output_tokens": 10, "cache_read_tokens": 0, "cache_write_tokens": 0, "requests": 2},
              "handover_cost": {"input_tokens": 20, "output_tokens": 8, "cache_read_tokens": 0, "cache_write_tokens": 0, "requests": 1},
              "median_ms": {"fast": 900, "handed": 4200, "smart": null}},
             "month": {"turns": 0, "routes": {"fast": 0, "handed": 0, "smart": 0}, "reasons": {},
              "fast": {}, "smart": {}, "handover_cost": {}, "median_ms": {"fast": null, "handed": null, "smart": null}}}}
            """)
        let week = try #require(usage.auto).week
        #expect(week.turns == 3 && week.keptFast == 1 && week.handedOver == 1 && week.startedSmart == 1)
        #expect(week.fast.total == 43 && week.smart.total == 30 && week.handoverCost.total == 28)
        #expect(week.medianMS == ["fast": 900, "handed": 4200])
        #expect(usage.auto?.month.turns == 0)
        let older: Usage = try decode(#"{"daily": [], "by_model": []}"#)
        #expect(older.auto == nil)
    }

    @Test func theUsageLinesAreMessagesAndTokensNeverMoney() {
        let week = AutoPeriod(
            turns: 4, routes: ["fast": 2, "handed": 1, "smart": 1], fast: AutoTokens(input: 9_000, output: 1_000),
            smart: AutoTokens(input: 40_000, output: 2_000), handoverCost: AutoTokens(input: 500, output: 100),
            medianMS: ["fast": 850, "handed": 12_400])
        let lines = autoUsageLines(week)
        #expect(lines.first?.title == "Messages" && lines.first?.value == "4")
        let byTitle = Dictionary(uniqueKeysWithValues: lines.map { ($0.title, $0.value) })
        #expect(byTitle["Answered by the fast model alone"] == "2 · 50%")
        #expect(byTitle["Handed to the smart model"] == "1")
        #expect(byTitle["Median time, fast"] == "0.9 s")
        #expect(byTitle["Median time, handed over"] == "12 s")
        #expect(byTitle["Median time, smart"] == nil)
        #expect(byTitle["Spent deciding"] != nil)
        #expect(!lines.contains { $0.value.contains("$") })
        // nothing to say before the first Auto message
        #expect(autoUsageLines(AutoPeriod()).isEmpty)
    }

    @Test func settingsPromiseNoMoreThanTheMeasurement() {
        #expect(autoSettingsText.contains("2 of 3 hard messages and none of the easy ones"))
        #expect(autoSettingsText.contains("Use /smart, or the switch, when one matters."))
        #expect(!autoSettingsText.contains("quality on every"))
        #expect(!autoSettingsText.contains("—"))
    }
}

@Suite("Auto: the overrule and the client")
struct AutoClientTests {
    @Test func slashSmartAndFastOverruleForOneMessage() {
        #expect(autoSlash("/smart prove it") == AutoSlash(route: "smart", text: "prove it"))
        #expect(autoSlash("  /fast  what is 2+2?  ") == AutoSlash(route: "fast", text: "what is 2+2?"))
        #expect(autoSlash("/smart\nwith a second line") == AutoSlash(route: "smart", text: "with a second line"))
        // alone, /smart asks the smart model about the last message again; /fast alone is the daemon's to answer
        #expect(autoSlash("/smart") == AutoSlash(route: "again", text: ""))
        #expect(autoSlash("/fast") == nil)
        // a skill or a word that only starts the same way is not a command
        #expect(autoSlash("/smarter idea") == nil)
        #expect(autoSlash("/fasting") == nil)
        #expect(autoSlash("please /smart this") == nil)
        #expect(autoSlash("hello") == nil)
    }

    @Test func theSwitchHasAutoSmartAndFastAndOnlyTheLastTwoOverrule() {
        #expect(AutoPick.allCases.map(\.label) == ["Auto", "Smart", "Fast"])
        #expect(AutoPick.auto.route == nil && AutoPick.smart.route == "smart" && AutoPick.fast.route == "fast")
        #expect(AutoPick.auto.hint == nil && AutoPick.smart.hint != nil && AutoPick.fast.hint != nil)
        #expect(autoSlashRows.map(\.name) == ["smart", "fast"])
    }

    @Test func aMessageOverruledCarriesAMark() {
        #expect(routeMark(route: "smart", smart: opus) == "to Opus 5.5")
        #expect(routeMark(route: "smart", smart: "") == "to the smart model")
        #expect(routeMark(route: "fast", smart: opus) == "kept fast")
        #expect(routeMark(route: nil, smart: opus) == nil)
    }

    @Test func aNewChatInAutoSendsTheWordAutoAndNoModel() async throws {
        let transport = FakeTransport()
        transport.answer(
            "POST /v1/sessions", status: 201,
            json: ModelEffortTests.detail(id: "s1", model: opus, effort: nil).replacingOccurrences(of: "\"title\"", with: "\"auto\": true, \"title\""))
        let created = try await makeClient(transport).startSession(ChatChoice(agent: "gary", model: haiku, auto: true))
        #expect(created.summary.isAuto)
        let body = try #require(ModelEffortTests.body(transport.requests.last))
        #expect(body["model"]?.stringValue == "auto")
    }

    @Test func aNewChatThatIsNotInAutoSendsItsModelAsBefore() async throws {
        let transport = FakeTransport()
        transport.answer("POST /v1/sessions", status: 201, json: ModelEffortTests.detail(id: "s1", model: haiku, effort: nil))
        _ = try await makeClient(transport).startSession(ChatChoice(model: haiku))
        let body = try #require(ModelEffortTests.body(transport.requests.last))
        #expect(body["model"]?.stringValue == haiku)
        #expect(body["auto"] == nil)
    }

    @Test func aTurnCarriesTheOverruleAndAskingAgainHasNoText() async throws {
        let transport = FakeTransport()
        transport.stream([.head(200), sseBytes("event: stream_end\ndata: {\"type\": \"stream_end\"}\n\n")])
        for try await _ in makeClient(transport).turn("s1", text: "prove it", auto: "smart") {}
        var body = try #require(ModelEffortTests.body(transport.requests.last))
        #expect(body["text"]?.stringValue == "prove it" && body["auto"]?.stringValue == "smart")
        transport.stream([.head(200), sseBytes("event: stream_end\ndata: {\"type\": \"stream_end\"}\n\n")])
        for try await _ in makeClient(transport).turn("s1", text: "", auto: "again") {}
        body = try #require(ModelEffortTests.body(transport.requests.last))
        #expect(body["text"]?.stringValue == "" && body["auto"]?.stringValue == "again")
        transport.stream([.head(200), sseBytes("event: stream_end\ndata: {\"type\": \"stream_end\"}\n\n")])
        for try await _ in makeClient(transport).turn("s1", text: "hi") {}
        body = try #require(ModelEffortTests.body(transport.requests.last))
        #expect(body["auto"] == nil)
    }

    @Test func pickingAutoForAStartedChatIsTheModelRoute() async throws {
        let transport = FakeTransport()
        transport.answer("POST /v1/sessions/s1/model", json: ModelEffortTests.detail(id: "s1", model: opus, effort: nil))
        _ = try await makeClient(transport).setModel("s1", model: autoModelWord)
        let body = try #require(ModelEffortTests.body(transport.requests.last))
        #expect(body["model"]?.stringValue == "auto")
    }
}

@Suite("Auto: the hand-over in a live turn")
struct AutoLiveTests {
    private func handedOver(_ ev: inout Events) -> [WireEvent] {
        [
            ev("auto", ["route": "fast", "reason": "auto", "fast": .string(haiku), "smart": .string(opus)]),
            ev("step_started", ["model": .string(haiku)]),
            ev("step_usage", ["input_tokens": 10, "output_tokens": 5, "cache_read_tokens": 0, "cache_write_tokens": 0]),
            ev("tool_started", ["id": "toolu_1", "name": "hand_over", "summary": "a proof with a catch"]),
        ]
    }

    @Test func aHandOverIsOneLineAndNeverAToolRow() {
        var ev = Events()
        var t = Transcript()
        t.startTurn(text: "prove it")
        t.apply(handedOver(&ev))
        // while it happens: "Handing over", already naming the smart model from the `auto` event
        #expect(t.kinds == ["user", "handover"])
        #expect(hands(t) == [HandOver(callID: "toolu_1", smart: opus, reason: "a proof with a catch", done: false)])
        #expect(hands(t)[0].words == "Handing over to Opus 5.5: a proof with a catch")
        t.apply([
            ev("tool_finished", ["id": "toolu_1", "name": "hand_over", "is_error": false, "seconds": 0.0,
                                 "preview": "Handed over. The smart model answers this message now."]),
            ev("handed_over", ["fast": .string(haiku), "smart": .string(opus), "reason": "a proof with a catch"]),
            ev("step_started", ["model": .string(opus)]),
            ev("text_delta", ["text": "Proven."]),
            ev("turn_done", ["stop_reason": "end_turn"]),
            ev("stream_end"),
        ])
        #expect(t.kinds == ["user", "handover", "text"])
        #expect(hands(t)[0].done && hands(t)[0].words == "Handed to Opus 5.5: a proof with a catch")
        // the answer is the smart model's, and the header says so, with no "answered by"
        let answer = Array(t.items.dropFirst())
        #expect(t.answerModels(of: answer).model == opus && t.answerModels(of: answer).by == nil)
        #expect(!t.running)
    }

    @Test func aHandOverAfterToolRoundsKeepsTheRowsTheFastModelMade() {
        var ev = Events()
        var t = Transcript()
        t.startTurn(text: "fix the bug")
        t.apply([
            ev("auto", ["route": "fast", "reason": "auto", "fast": .string(haiku), "smart": .string(opus)]),
            ev("step_started", ["model": .string(haiku)]),
            ev("tool_started", ["id": "r1", "name": "read_file", "summary": "search.py"]),
            ev("tool_finished", ["id": "r1", "name": "read_file", "is_error": false, "seconds": 0.1, "preview": "def f"]),
            ev("step_started", ["model": .string(haiku)]),
            ev("tool_started", ["id": "w1", "name": "write_file", "summary": "a.py"]),
            ev("tool_started", ["id": "h1", "name": "hand_over", "summary": "subtle bug"]),
            ev("tool_finished", ["id": "w1", "name": "write_file", "is_error": true, "seconds": 0.0,
                                 "preview": "Not run: the turn was handed to the smart model."]),
            ev("tool_finished", ["id": "h1", "name": "hand_over", "is_error": false, "seconds": 0.0,
                                 "preview": "Handed over."]),
            ev("handed_over", ["fast": .string(haiku), "smart": .string(opus), "reason": "subtle bug"]),
            ev("step_started", ["model": .string(opus)]),
            ev("text_delta", ["text": "Fixed."]),
        ])
        let names = t.items.compactMap { item -> [String]? in
            if case .tools(_, let rows) = item { return rows.map(\.name) }
            return nil
        }
        // the calls the fast model made stay (the one that was not run shows as failed), the hand-over is not a row
        #expect(names == [["read_file", "write_file"]])
        #expect(t.row(id: "w1")?.status == .error && t.row(id: "w1")?.preview?.hasPrefix("Not run") == true)
        #expect(t.kinds == ["user", "tools", "handover", "text"])
        // read by the fast model, written by the smart one: Haiku, answered by Opus
        let answer = Array(t.items.dropFirst())
        #expect(t.answerModels(of: answer).model == haiku && t.answerModels(of: answer).by == opus)
    }

    @Test func aHandOverThatHandedNothingOverIsNoLine() {
        // the owner said "stay fast": the daemon answers the call with an error and the fast model goes on
        var ev = Events()
        var t = Transcript()
        t.startTurn(text: "quick one", route: "fast")
        t.apply(handedOver(&ev))
        #expect(hands(t).count == 1)
        t.apply([
            ev("tool_finished", ["id": "toolu_1", "name": "hand_over", "is_error": true, "seconds": 0.0,
                                 "preview": "The person asked that you answer this message yourself."]),
            ev("step_started", ["model": .string(haiku)]),
            ev("text_delta", ["text": "Four."]),
        ])
        #expect(t.kinds == ["user", "text"])
        #expect(t.routes[userKeys(t)[0]] == "fast")
    }

    @Test func aTurnStoppedWhileHandingOverLeavesNoHalfLine() {
        var ev = Events()
        var t = Transcript()
        t.startTurn(text: "prove it")
        t.apply(handedOver(&ev))
        t.apply([ev("interrupted")])
        #expect(hands(t).isEmpty)
    }

    @Test func aTurnThatStartsOnTheSmartModelHasNoHandOverAndNamesItAnswering() {
        var ev = Events()
        var t = Transcript()
        t.startTurn(text: "prove it", route: "smart")
        t.apply([
            ev("auto", ["route": "smart", "reason": "owner", "fast": .string(haiku), "smart": .string(opus)]),
            ev("step_started", ["model": .string(opus)]),
            ev("text_delta", ["text": "Proven."]),
        ])
        #expect(t.kinds == ["user", "text"])
        #expect(t.routes[userKeys(t)[0]] == "smart")
        #expect(t.answerModels(of: Array(t.items.dropFirst())).model == opus)
    }

    @Test func askingTheSmartModelInsteadIsASmallRowNotHisWords() {
        var t = Transcript()
        t.startTurn(text: askSmartLabel, again: true)
        #expect(t.agains == Set(userKeys(t)))
        t.startTurn(text: "another question")
        #expect(t.agains.count == 1)
    }
}

@Suite("Auto: a stored chat")
struct AutoHistoryTests {
    private let question = StoredMessage(role: "user", text: "prove it")

    @Test func aHandOverIsDrawnFromItsToolCallAndNamesTheModelThatAnsweredAfterIt() {
        let t = Transcript.from(messages: [
            question,
            assistant([handOverCall()], model: haiku),
            result("toolu_1", "Handed over. The smart model answers this message now."),
            assistant([ContentBlock(type: "text", text: "Proven.")], model: opus),
        ])
        #expect(t.kinds == ["user", "handover", "text"])
        #expect(hands(t) == [HandOver(callID: "toolu_1", smart: opus, reason: "a proof with a catch", done: true)])
        #expect(hands(t)[0].words == "Handed to Opus 5.5: a proof with a catch")
        #expect(t.answerModels(of: Array(t.items.dropFirst())).model == opus)
    }

    @Test func theChatsModelNamesTheSmartModelWhenNothingAnsweredYet() {
        // a turn that is running: the hand-over is stored, the smart model has not written yet
        let t = Transcript.from(
            messages: [question, assistant([handOverCall()], model: haiku)], smart: opus)
        #expect(hands(t)[0].smart == opus)
        let unknown = Transcript.from(messages: [question, assistant([handOverCall()], model: haiku)])
        #expect(hands(unknown)[0].smart == "" && hands(unknown)[0].words == "Handed to the smart model: a proof with a catch")
    }

    @Test func aHandOverTheDaemonRefusedLeavesNoLine() {
        let t = Transcript.from(messages: [
            StoredMessage(role: "user", text: "quick", meta: .object(["route": "fast"])),
            assistant([handOverCall()], model: haiku),
            result("toolu_1", "The person asked that you answer this message yourself.", error: true),
            assistant([ContentBlock(type: "text", text: "Four.")], model: haiku),
        ])
        #expect(t.kinds == ["user", "text"])
        #expect(t.routes[userKeys(t)[0]] == "fast")
    }

    @Test func aHandOverInTheMiddleKeepsTheToolRowsBeforeIt() {
        let t = Transcript.from(messages: [
            question,
            assistant([ContentBlock(type: "tool_use", id: "r1", name: "read_file", summary: "a.py")], model: haiku),
            result("r1", "def f"),
            assistant([handOverCall("h1", reason: "subtle")], model: haiku),
            result("h1", "Handed over."),
            assistant([ContentBlock(type: "text", text: "Fixed.")], model: opus),
        ])
        #expect(t.kinds == ["user", "tools", "handover", "text"])
        #expect(hands(t)[0].smart == opus)
    }

    @Test func theOverruleAndAskingAgainAreMarkedOnTheMessage() {
        let t = Transcript.from(messages: [
            StoredMessage(role: "user", text: "prove it", meta: .object(["route": "smart"])),
            assistant([ContentBlock(type: "text", text: "Proven.")], model: opus),
            StoredMessage(
                role: "user", text: "Answer my last message again, yourself. The answer above came from the fast model.",
                meta: .object(["label": .string(askSmartLabel), "route": "smart", "again": true])),
            assistant([ContentBlock(type: "text", text: "Better.")], model: opus),
        ])
        let keys = userKeys(t)
        #expect(keys.count == 2)
        #expect(t.routes[keys[0]] == "smart" && t.agains == [keys[1]])
        // the label is what is shown, not the words Gary wrote for the model
        #expect(t.items.contains { if case .user(_, let text, _) = $0 { return text == askSmartLabel } else { return false } })
    }

    @Test func aChatNotInAutoIsDrawnAsItAlwaysWas() {
        let t = Transcript.from(messages: [question, assistant([ContentBlock(type: "text", text: "Done.")], model: opus)])
        #expect(t.kinds == ["user", "text"] && t.routes.isEmpty && t.agains.isEmpty)
    }
}

@Suite("Auto: ask the smart model instead")
struct AutoAskAgainTests {
    private func chat(_ messages: [StoredMessage]) -> Transcript { Transcript.from(messages: messages) }
    private let said = ContentBlock(type: "text", text: "It is 4.")

    @Test func isOfferedUnderAnAnswerTheFastModelWrote() {
        let t = chat([StoredMessage(role: "user", text: "2+2?"), assistant([said], model: haiku)])
        #expect(t.fastAnswered(chatModel: opus))
    }

    @Test func isNotOfferedUnderTheSmartModelsAnswer() {
        let t = chat([StoredMessage(role: "user", text: "2+2?"), assistant([said], model: opus)])
        #expect(!t.fastAnswered(chatModel: opus))
    }

    @Test func isNotOfferedAfterAHandOverBecauseTheSmartModelAnswered() {
        let t = chat([
            StoredMessage(role: "user", text: "prove it"),
            assistant([handOverCall()], model: haiku), result("toolu_1", "Handed over."),
            assistant([ContentBlock(type: "text", text: "Proven.")], model: opus),
        ])
        #expect(!t.fastAnswered(chatModel: opus))
    }

    @Test func isNotOfferedWhereTheDaemonDoesNotSayWhoWrote() {
        // an old chat has no meta.model: nothing is known, so nothing is offered
        let t = chat([StoredMessage(role: "user", text: "2+2?"), StoredMessage(role: "assistant", text: "4")])
        #expect(!t.fastAnswered(chatModel: opus))
    }

    @Test func isNotOfferedBeforeAnythingWasAnswered() {
        #expect(!Transcript().fastAnswered(chatModel: opus))
        let t = chat([StoredMessage(role: "user", text: "2+2?")])
        #expect(!t.fastAnswered(chatModel: opus))
    }

    @Test func goesAfterTheSmartModelAnswersAgain() {
        let t = chat([
            StoredMessage(role: "user", text: "2+2?"), assistant([said], model: haiku),
            StoredMessage(role: "user", text: askSmartLabel, meta: .object(["again": true, "label": .string(askSmartLabel)])),
            assistant([ContentBlock(type: "text", text: "4, as before.")], model: opus),
        ])
        #expect(!t.fastAnswered(chatModel: opus))
    }

    @Test func isOfferedLiveWhenAStepNamedTheFastModel() {
        var ev = Events()
        var t = Transcript()
        t.startTurn(text: "2+2?")
        t.apply([
            ev("auto", ["route": "fast", "reason": "auto", "fast": .string(haiku), "smart": .string(opus)]),
            ev("step_started", ["model": .string(haiku)]),
            ev("text_delta", ["text": "4."]),
            ev("turn_done", ["stop_reason": "end_turn"]),
            ev("stream_end"),
        ])
        #expect(t.fastAnswered(chatModel: opus))
    }
}

@Suite("Auto: its page and the agents")
struct AutoPageTests {
    @Test func theSettingsPageIsOnlyThereFromApi34() {
        #expect(SettingsPage.auto.available(api: 34))
        #expect(!SettingsPage.auto.available(api: 33))
        #expect(!SettingsPage.auto.available(api: nil))
        // every other page is in every Gary
        for page in SettingsPage.allCases where page != .auto {
            #expect(page.available(api: 33) && page.available(api: nil))
        }
    }

    @Test func theAutoPageSitsRightAfterGeneralAndNeedsTheConfig() {
        let gary = SettingsPage.groups[0].pages
        #expect(gary.first == .general && gary[1] == .auto)
        #expect(SettingsPage.auto.needsConfig)
        #expect(SettingsPage.auto.title == "Auto")
    }

    @Test func anAgentSaysWhetherItsNewChatsStartInAuto() throws {
        let json = #"""
        {"model": "m", "efforts": [], "restart": [],
         "auto": {"fast": "", "fast_effort": "", "smart": "", "smart_effort": "", "default": false,
                  "resolved": {"fast": "claude/claude-haiku-5-5", "fast_effort": "low",
                               "smart": "claude/claude-opus-5-5", "smart_effort": "", "default": false}},
         "agents": [{"id": "gary", "name": "Gary", "colour": "#f2902b", "prompt_text": "", "auto": null},
                    {"id": "merlin", "name": "Merlin", "colour": "#8f78f0", "prompt_text": "", "auto": true},
                    {"id": "old", "name": "Old", "colour": "#8f78f0", "prompt_text": ""}]}
        """#
        let config = try JSONDecoder().decode(ConfigState.self, from: Data(json.utf8))
        let agents = try #require(config.agents)
        #expect(agents.map(\.auto) == [nil, true, nil])
        #expect(config.auto?.isDefault == false)
        #expect(config.auto?.resolved?.smart == "claude/claude-opus-5-5")
    }
}
