import Foundation
import GaryKit
import Testing

// Orchestrators, as many as the owner wants (docs/design/orchestrator.md, API 40): the list, the
// form, where Home's message goes, the panel with Resolved and artifacts, and the lists of chats
// they and their sessions are not in. The JSON is what gary serve sends.

@Suite("Orchestrators")
struct OrchestratorsTests {
    static let json = """
        {"id": "o1", "name": "Website", "archived": false, "instructions": "Use the staging server.",
         "folder": "/srv/site", "session_model": null, "session_effort": null,
         "model": "anthropic/claude-opus-5-5", "effort": "medium",
         "counts": {"waiting": 1, "working": 2, "idle": 3, "resolved": 4},
         "unread": true, "unread_error": false, "running": false,
         "last_activity": 1797950000.0, "status": "The draft is up.", "created_at": 1797900000.0}
        """

    static func one(_ text: String = json) throws -> Orchestrator {
        try JSONDecoder().decode(Orchestrator.self, from: Data(text.utf8))
    }

    @Test func theObjectIsRead() throws {
        let made = try Self.one()
        #expect(made.name == "Website" && made.folder == "/srv/site" && made.sessionModel == nil)
        #expect(made.counts == Orchestrator.Counts(waiting: 1, working: 2, idle: 3, resolved: 4) && made.counts.all == 10)
        #expect(made.mark == .finished && made.line == "The draft is up.")
        #expect(made.label == "Website, 1 waiting on you, Finished, not seen yet")
        #expect(hasOrchestrators(40) && !hasOrchestrators(39) && !hasOrchestrators(nil))
        // what is left out or null is nothing, not a failure
        let bare = try Self.one(#"{"id": "o2", "name": "New", "folder": null, "effort": null}"#)
        #expect(bare.folder == nil && bare.counts.all == 0 && bare.mark == .quiet && bare.line == "Nothing yet")
    }

    @Test func itsMark() {
        var made = Orchestrator(id: "a", name: "A")
        made.unread = true
        made.unreadError = true
        #expect(made.mark == .failed)
        made.running = true
        #expect(made.mark == .working)
        made.waitingOn = "question"
        #expect(made.mark == .waiting)
    }

    @Test func deletingSaysHowManySessionsGoWithIt() {
        let words = { (counts: Orchestrator.Counts) in Orchestrator(id: "a", name: "A", counts: counts).deleteWords }
        #expect(words(.init()).contains("no sessions"))
        #expect(words(.init(idle: 1)).contains("its 1 session are") && words(.init(idle: 1)).contains("left alone"))
        #expect(words(.init(waiting: 1, working: 2, idle: 3, resolved: 4)).contains("its 10 sessions"))
        #expect(Orchestrator(id: "a", name: "A", counts: .init(working: 2)).archiveWords.hasPrefix("2 sessions"))
    }

    @Test func theFormSendsOnlyWhatChanged() throws {
        let made = try Self.one()
        var draft = OrchestratorDraft(made)
        #expect(draft.changes(from: made).isEmpty)
        draft.name = "  Shop "
        draft.folder = " "
        draft.sessionModel = "anthropic/claude-haiku-5-5"
        #expect(draft.changes(from: made) == ["name": "Shop", "folder": .null, "session_model": "anthropic/claude-haiku-5-5"])
        var fixed = made
        fixed.sessionModel = "a/b"
        var auto = OrchestratorDraft(fixed)
        auto.sessionModel = nil
        auto.effort = nil
        auto.model = nil
        #expect(auto.changes(from: fixed) == ["session_model": .null, "effort": .null, "model": .null])
    }

    @Test func aNewOneNeedsANameOfItsOwnAndSendsWhatIsFilledIn() throws {
        let others = [try Self.one()]
        var draft = OrchestratorDraft()
        #expect(!draft.canSave(among: others) && draft.problem(among: others) == nil)
        draft.name = " website"
        #expect(draft.problem(among: others)?.contains("already") == true && !draft.canSave(among: others))
        // its own name is not taken by itself
        #expect(draft.canSave(among: others, editing: "o1"))
        draft.name = "Inbox"
        #expect(!draft.canSave(among: others))
        draft.name = String(repeating: "n", count: 81)
        #expect(draft.problem(among: others)?.contains("80") == true)
        draft.name = "Home server "
        #expect(draft.canSave(among: others) && draft.newFields == ["name": "Home server"])
        draft.instructions = String(repeating: "a", count: instructionsLimit + 2)
        #expect(draft.problem(among: others) == "The instructions are 2 characters too long.")
        draft.instructions = "Ask before a restart."
        draft.folder = " /srv "
        draft.sessionEffort = "high"
        #expect(
            draft.newFields == [
                "name": "Home server", "instructions": "Ask before a restart.", "folder": "/srv", "session_effort": "high",
            ])
    }

    @Test func homeRemembersItsChoiceAndStartsAsANewChat() throws {
        let name = "orchestrators-tests"
        let defaults = try #require(UserDefaults(suiteName: name))
        defaults.removePersistentDomain(forName: name)
        defer { defaults.removePersistentDomain(forName: name) }
        let kept = HomeTarget(defaults: defaults)
        #expect(kept.id == nil)
        kept.save("o1")
        #expect(HomeTarget(defaults: defaults).id == "o1")
        let here = Orchestrator(id: "o1", name: "A")
        #expect(homeTarget(kept.id, among: [here]) == here)
        // archived, deleted, or another Gary's: a new chat
        #expect(homeTarget(kept.id, among: [Orchestrator(id: "o1", name: "A", archived: true)]) == nil)
        #expect(homeTarget(kept.id, among: []) == nil && homeTarget(nil, among: [here]) == nil)
        kept.save(nil)
        #expect(kept.id == nil)
    }

    @Test func theyAndTheirSessionsAreInNoListOfChats() throws {
        let json = """
            [{"id": "o1", "title": "Website", "orchestrator": true},
             {"id": "s1", "title": "Fix it", "made_by": "orchestrator", "orchestrator": false, "pinned": true,
              "orchestrator_ref": {"id": "o1", "name": "Website"}},
             {"id": "c1", "title": "Mine", "made_by": "owner", "orchestrator_ref": null}]
            """
        let rows = try JSONDecoder().decode([SessionSummary].self, from: Data(json.utf8))
        #expect(rows[1].orchestratorRef == OrchestratorRef(id: "o1", name: "Website") && rows[2].orchestratorRef == nil)
        let bar = sideBarChats(rows, api: 40)
        #expect(bar.main == nil && bar.made.isEmpty)
        #expect(bar.groups.flatMap(\.sessions).map(\.id) == ["c1"])
        #expect(ownChats(rows, api: 40).map(\.id) == ["c1"] && ownChats(rows, api: 39).count == 3)
        // a search finds them
        let found = sideBarChats(rows, searching: true, api: 40).groups.flatMap(\.sessions).map(\.id)
        #expect(Set(found) == ["o1", "s1", "c1"])
        // an older Gary's stay where they were
        #expect(sideBarChats(rows, api: 39).main?.id == "o1")
    }

    @Test func thePanelHasResolvedLastAndArtifacts() throws {
        let entry = { (id: String, more: [String: JSONValue]) -> JSONValue in
            .object(["id": .string(id), "title": .string(id)].merging(more) { $1 })
        }
        let fields: [String: JSONValue] = [
            "waiting": .array([entry("f", ["unread": true, "unread_error": true])]), "working": .array([]),
            "idle": .array([]),
            "resolved": .array([entry("r", ["resolved_by": "owner", "model": "claude/claude-haiku-5-5"]), entry("t", ["resolved_by": "time"])]),
            "artifacts": .array([["id": "a1", "title": "Plan", "kind": "markdown", "session": "r", "updated_at": 9], ["title": "no id"]]),
        ]
        let panel = try #require(CrewPanel(event: WireEvent("orchestrator_sessions", fields)))
        #expect(panel.groups().map(\.title) == ["Waiting on you", "Resolved"])
        #expect(panel.groups().map(\.resolved) == [false, true])
        #expect(panel.artifacts.map(\.id) == ["a1"] && panel.artifacts[0].kind == "markdown")
        // one that failed waits on him until he has seen it
        #expect(panel.waiting[0].mark(in: .waiting) == .failed && panel.waiting[0].canResolve(in: .waiting))
        #expect(panel.resolved[0].canResolve(in: .quiet) && !panel.resolved[0].canResolve(in: .working))
        #expect(panel.resolved[0].resolvedWords(by: "Website") == "Resolved by you" && panel.resolved[0].model != nil)
        #expect(panel.resolved[1].resolvedWords(by: "Website")?.contains("7") == true)
        #expect(CrewPanel(resolved: panel.resolved).words == ("2 sessions", "resolved"))
        #expect(!CrewPanel(artifacts: panel.artifacts).isEmpty && CrewPanel(artifacts: panel.artifacts).words.lead == "1 artifact")
    }

    @Test func theCountInTheSideBarAndAJobsDelivery() throws {
        let status = try JSONDecoder().decode(Status.self, from: Data(#"{"version": "1", "orchestrators_waiting": 3}"#.utf8))
        #expect(status.orchestratorsWaiting == 3)
        let job = try JSONDecoder().decode(
            Job.self, from: Data(#"{"id": "j", "deliver": "main", "deliver_to": {"id": "o1", "name": "Website"}}"#.utf8))
        #expect(deliveryText(job.deliver, to: job.deliverTo) == "Website")
        #expect(deliveryText("inbox", to: nil) == "the Inbox")
    }
}
