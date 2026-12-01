import Foundation
import GaryKit
import Testing

/// Build 1 could not change model or effort: GET /v1/models names each provider's models
/// without the provider ("claude-opus-5-5" under "claude"), the app sent that name as it was,
/// and every session route refuses a model that is not "provider/model". These tests hold the
/// real daemon's answer and the routes the picker uses.
@Suite("Model and effort")
struct ModelEffortTests {
    /// GET /v1/models from Alex's daemon, 2026-11-26, as it came.
    static let realModels = """
        {"providers": [{"name": "claude", "access": "subscription", "models": ["claude-fable-5-2", "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"]}], "efforts": ["low", "medium", "high", "xhigh", "max"], "default_effort": "medium"}
        """

    static func detail(id: String, model: String, effort: String?) -> String {
        let effortJSON = effort.map { "\"\($0)\"" } ?? "null"
        return """
            {"id": "\(id)", "profile": "default", "agent": "gary", "title": "", "model": "\(model)", "cwd": "/home/alex", "created_at": 1, "updated_at": 2, "effort": \(effortJSON), "running": false, "message_count": 0}
            """
    }

    static func body(_ request: URLRequest?) -> JSONValue? {
        request?.httpBody.flatMap { try? JSONDecoder().decode(JSONValue.self, from: $0) }
    }

    @Test func decodesTheRealDaemonsModels() throws {
        let models = try JSONDecoder().decode(Models.self, from: Data(Self.realModels.utf8))
        #expect(models.providers.count == 1)
        #expect(models.providers[0].name == "claude")
        #expect(models.providers[0].access == "subscription")
        #expect(models.efforts == ["low", "medium", "high", "xhigh", "max"])
        #expect(models.defaultEffort == "medium")
        // what the picker offers is what the session routes take
        #expect(
            models.all == [
                "claude/claude-fable-5-2", "claude/claude-opus-5-5", "claude/claude-sonnet-5-5",
                "claude/claude-haiku-5-5",
            ])
        #expect(models.all.allSatisfy { $0.split(separator: "/").count >= 2 })
        #expect(models.all.map(modelLabel) == ["Fable 5.2", "Opus 5.5", "Sonnet 5.5", "Haiku 5.5"])
    }

    @Test func aSessionsOwnModelIsFoundInThePickersList() throws {
        // a session stores "claude/claude-opus-5-5": the picker must tick it
        let models = try JSONDecoder().decode(Models.self, from: Data(Self.realModels.utf8))
        #expect(models.all.contains("claude/claude-opus-5-5"))
    }

    @Test func keepsANameThatAlreadyHasItsProvider() {
        let group = ModelGroup(name: "openrouter", models: ["openrouter/google/gemini-3-pro", "google/gemma-4"])
        #expect(group.specs == ["openrouter/google/gemini-3-pro", "openrouter/google/gemma-4"])
    }

    @Test func aNewChatSendsItsChoiceWithTheFirstSession() async throws {
        let transport = FakeTransport()
        transport.answer(
            "POST /v1/sessions", status: 201,
            json: Self.detail(id: "s-new", model: "claude/claude-haiku-5-5", effort: "high"))
        let choice = ChatChoice(agent: "gary", model: "claude/claude-haiku-5-5", effort: "high")
        let created = try await makeClient(transport).startSession(choice)
        #expect(created.summary.model == "claude/claude-haiku-5-5")
        #expect(created.summary.effort == "high")
        let body = Self.body(transport.requests.last)
        #expect(body == ["model": "claude/claude-haiku-5-5", "effort": "high"])
    }

    @Test func aNewChatOnAnotherAgentNamesIt() async throws {
        let transport = FakeTransport()
        transport.answer(
            "POST /v1/sessions", status: 201,
            json: Self.detail(id: "s-new", model: "claude/claude-sonnet-5-5", effort: nil))
        _ = try await makeClient(transport).startSession(ChatChoice(agent: "merlin"))
        #expect(Self.body(transport.requests.last) == ["agent": "merlin"])
    }

    @Test func anExistingChatChangesModelAndEffort() async throws {
        let transport = FakeTransport()
        transport.answer(
            "POST /v1/sessions/s1/model", json: Self.detail(id: "s1", model: "claude/claude-sonnet-5-5", effort: nil))
        transport.answer(
            "POST /v1/sessions/s1/effort", json: Self.detail(id: "s1", model: "claude/claude-sonnet-5-5", effort: "max"))
        let client = makeClient(transport)
        let afterModel = try await client.setModel("s1", model: "claude/claude-sonnet-5-5")
        #expect(afterModel.summary.model == "claude/claude-sonnet-5-5")
        #expect(Self.body(transport.requests.last) == ["model": "claude/claude-sonnet-5-5"])
        let afterEffort = try await client.setEffort("s1", effort: "max")
        #expect(afterEffort.summary.effort == "max")
        #expect(Self.body(transport.requests.last) == ["effort": "max"])
        _ = try? await client.setEffort("s1", effort: nil)
        #expect(Self.body(transport.requests.last) == ["effort": .null])
    }

    @Test func aRefusedModelSaysWhy() async {
        let transport = FakeTransport()
        transport.answer(
            "POST /v1/sessions/s1/model", status: 400,
            json: #"{"error": "model must be written provider/model, got 'claude-opus-5-5'"}"#)
        await #expect(
            throws: ApiError(.http, "model must be written provider/model, got 'claude-opus-5-5'", status: 400)
        ) {
            _ = try await makeClient(transport).setModel("s1", model: "claude-opus-5-5")
        }
    }

    @Test func groupsTheSideBarsChats() {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "UTC")!
        let now = Date(timeIntervalSince1970: 1_795_780_800)  // 2026-11-27 12:00 UTC
        let hour = 3600.0
        let sessions = [
            SessionSummary(id: "old", title: "a", updatedAt: now.timeIntervalSince1970 - 80 * hour),
            SessionSummary(id: "today", title: "b", updatedAt: now.timeIntervalSince1970 - 1 * hour),
            SessionSummary(id: "pin", title: "c", updatedAt: now.timeIntervalSince1970 - 90 * hour, pinned: true),
            SessionSummary(id: "yday", title: "d", updatedAt: now.timeIntervalSince1970 - 20 * hour),
        ]
        let groups = groupSessions(sessions, now: now, calendar: calendar)
        #expect(groups.map(\.title) == ["Pinned", "Today", "Yesterday", "Earlier"])
        #expect(groups.map { $0.sessions.map(\.id) } == [["pin"], ["today"], ["yday"], ["old"]])
        #expect(groupSessions([], now: now, calendar: calendar).isEmpty)
    }

    @Test func readsTheMemoryGraphAndKeepsItWhole() throws {
        let json = #"{"bank":"gary","total":346,"nodes":[{"id":"a","text":"x","fact_type":"world"},{"id":"b","text":"y","fact_type":"observation"},{"id":"c","text":"z","fact_type":"world"}],"edges":[[0,1,0.8,1]]}"#
        let graph = try MemoryGraph(raw: Data(json.utf8))
        #expect(graph.total == 346)
        #expect(graph.ids == ["a", "b", "c"])
        #expect(graph.kinds == ["world": 2, "observation": 1])
        #expect(graph.raw == Data(json.utf8))
    }

    @Test func asksForAnotherBanksGraph() async throws {
        let transport = FakeTransport()
        transport.answer(
            "GET /v1/memory/graph?limit=150&bank=merlin", json: #"{"bank":"merlin","total":0,"nodes":[],"edges":[]}"#)
        let graph = try await makeClient(transport).memoryGraph(limit: 150, bank: "merlin")
        #expect(graph.bank == "merlin")
        #expect(transport.requests.last?.value(forHTTPHeaderField: "Authorization") == "Bearer fake-token")
    }
}
