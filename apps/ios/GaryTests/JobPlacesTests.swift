import Foundation
import GaryKit
import Testing

// Where a job sends its answer (API 44): what Gary says of it, the places to choose from, and what is
// saved.
@Suite struct JobPlacesTests {
    let app = OrchestratorRef(id: "o1", name: "App")

    func job(_ json: String) throws -> Job { try JSONDecoder().decode(Job.self, from: Data(json.utf8)) }

    @Test func aSessionAndADeletedOneInWords() throws {
        let open = try job(#"{"id": "j", "deliver": "session", "deliver_to": {"id": "s1", "name": "Build", "gone": false, "orchestrator": {"id": "o1", "name": "App"}}, "only_if": "it is down"}"#)
        #expect(open.onlyIf == "it is down" && open.deliverTo?.orchestrator == app)
        #expect(deliveryText(open.deliver, to: open.deliverTo) == "Build")
        #expect(jobPlaceValue(open.deliver, to: open.deliverTo) == "session:s1")
        let gone = JobPlace(id: "s1", name: "Build", gone: true, orchestrator: app)
        #expect(deliveryText("session", to: gone) == "App, since the session \u{201C}Build\u{201D} was deleted")
        #expect(deliveryText("session", to: JobPlace(id: "s1", name: "Build", gone: true)).hasPrefix("the Inbox, since"))
        #expect(deliveryShort("session", to: gone) == "Build (deleted)")
        #expect(deliveryShort("silent") == "nowhere" && deliveryShort(nil) == "Inbox")
    }

    @Test func anOlderGarysJobIsAsBefore() throws {
        let old = try job(#"{"id": "j", "deliver": "main", "deliver_to": {"id": "o1", "name": "App"}}"#)
        #expect(old.onlyIf.isEmpty && old.deliverTo?.gone == false)
        #expect(deliveryText(old.deliver, to: old.deliverTo) == "App")
        #expect(jobPlaceValue(try job(#"{"id": "j"}"#).deliver, to: nil) == "inbox")
    }

    @Test func thePlacesKeepWhereItDeliversNow() {
        let targets = JobTargets(
            orchestrators: [JobPlace(id: "o1", name: "App")],
            sessions: [JobPlace(id: "s1", name: "Router"), JobPlace(id: "s2", name: "Build", orchestrator: app)])
        #expect(jobPlaceChoices(targets).map(\.value) == ["inbox", "main:o1", "session:s1", "session:s2", "silent"])
        #expect(jobPlaceChoices(targets)[3].label == "Session: Build (App)")
        let gone = JobPlace(id: "s9", name: "Old", gone: true)
        let kept = jobPlaceChoices(targets, now: "session", to: gone)
        #expect(kept.count == 6 && kept[4] == JobPlaceChoice(value: "session:s9", label: "Session: Old (deleted)"))
        #expect(jobPlaceChoices(targets, now: "main", to: JobPlace(id: "o1", name: "App")).count == 5)
    }

    @Test func whatIsSaved() {
        #expect(
            jobPlaceFields("session:s:1", onlyIf: " it is down ")
                == ["deliver": .string("session"), "deliver_to": .string("s:1"), "only_if": .string("it is down")])
        #expect(jobPlaceFields("inbox", onlyIf: "") == ["deliver": .string("inbox"), "only_if": .string("")])
    }

    @Test func aRunThatWentElsewhereSaysWhy() throws {
        let run = try JSONDecoder().decode(
            JobRun.self, from: Data(#"{"id": 1, "job_id": "j", "delivered": true, "note": "for the session"}"#.utf8))
        #expect(run.delivered && run.note == "for the session")
    }
}
