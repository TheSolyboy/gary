import Foundation
import GaryKit
import Testing

// Forks on the phone (docs/design/fork.md): Fork in a chat's menu in the side bar, from what the
// list says of the chat (API 35 `answered`), and what the daemon says of a fork. The JSON is what
// gary serve (gary/server/app.py) sends.

@Suite("Forks: Fork in a chat's menu, and where a fork came from")
struct ForkTests {
    /// A chat as GET /v1/sessions lists it.
    static func row(answered: String = "true") -> SessionSummary {
        let json = #"{"id": "s1", "profile": "default", "agent": "gary", "title": "Backups", "model": "fake/fake-1", "cwd": "", "created_at": 1, "updated_at": 2, "effort": null, "running": false, "pinned": false, "parent_id": null, "kind": null, "answered": "# + answered + "}"
        return try! JSONDecoder().decode(SessionSummary.self, from: Data(json.utf8))
    }

    @Test func theListSaysWhetherGaryHasAnswered() throws {
        #expect(Self.row().answered == true)
        #expect(Self.row(answered: "false").answered == false)
        let older = #"{"id": "s1", "profile": "default", "title": "x", "model": "m", "cwd": "", "created_at": 1, "updated_at": 2, "effort": null}"#
        let summary = try JSONDecoder().decode(SessionSummary.self, from: Data(older.utf8))
        #expect(summary.answered == nil && summary.parentID == nil && summary.kind == nil)
    }

    @Test func forkIsOfferedForAnAnsweredChatAndAJobsChat() {
        #expect(forkOffer(Self.row(), api: 35) == ForkOffer(why: nil))
        var job = Self.row()
        job.kind = "job"
        #expect(forkOffer(job, api: 35) == ForkOffer(why: nil))
    }

    @Test func forkIsDisabledWithItsReasonWhileATurnRunsAndBeforeAnyAnswer() {
        var running = Self.row()
        running.running = true
        #expect(forkOffer(running, api: 35) == ForkOffer(why: forkRunning))
        var unanswered = Self.row()
        unanswered.answered = false
        #expect(forkOffer(unanswered, api: 35) == ForkOffer(why: forkUnanswered))
        unanswered.running = true
        #expect(forkOffer(unanswered, api: 35)?.why == forkRunning)
        #expect(forkRunning == "A turn is running. Fork when it ends.")
        #expect(forkUnanswered == "No answer to fork from yet.")
    }

    @Test func forkIsNotThereForASessionTheDaemonWillNotForkNorOnAnOlderDaemon() {
        var child = Self.row()
        child.parentID = "s0"
        #expect(forkOffer(child, api: 35) == nil)
        var dream = Self.row()
        dream.kind = "dream"
        #expect(forkOffer(dream, api: 35) == nil)
        #expect(forkOffer(Self.row(), api: 33) == nil)
        #expect(forkOffer(Self.row(), api: nil) == nil)
    }

    @Test func aDaemonThatDoesNotSayAnsweredStillOffersFork() {
        var older = Self.row()
        older.answered = nil
        #expect(forkOffer(older, api: 34) == ForkOffer(why: nil))
    }

    @Test func aForkSaysWhereItCameFrom() throws {
        let json = #"{"id": "f1", "profile": "default", "agent": "gary", "title": "Backups (fork)", "model": "fake/fake-1", "cwd": "", "created_at": 1, "updated_at": 2, "effort": null, "running": false, "message_count": 2, "forked_from": {"id": "s1", "title": "Backups", "message": 1}}"#
        let fork = try JSONDecoder().decode(SessionDetail.self, from: Data(json.utf8))
        #expect(fork.forkedFrom == ForkOrigin(id: "s1", title: "Backups", message: 1))
        let gone = #"{"id": "f1", "profile": "default", "agent": "gary", "title": "x (fork)", "model": "fake/fake-1", "cwd": "", "created_at": 1, "updated_at": 2, "effort": null, "running": false, "forked_from": {"id": "s1", "title": null, "message": null}}"#
        let orphan = try JSONDecoder().decode(SessionDetail.self, from: Data(gone.utf8))
        #expect(orphan.forkedFrom?.title == nil && orphan.forkedFrom?.message == nil)
        let plain = #"{"id": "s1", "profile": "default", "agent": "gary", "title": "x", "model": "fake/fake-1", "cwd": "", "created_at": 1, "updated_at": 2, "effort": null, "running": false}"#
        #expect(try JSONDecoder().decode(SessionDetail.self, from: Data(plain.utf8)).forkedFrom == nil)
    }

    @Test func forksAreApi34() {
        #expect(hasForks(34) && hasForks(40))
        #expect(!hasForks(33) && !hasForks(nil))
    }
}
