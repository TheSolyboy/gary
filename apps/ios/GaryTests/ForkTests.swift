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

    @Test func forksStandUnderTheirOriginal() throws {
        func one(_ id: String, _ at: Double, of root: String? = nil, pinned: Bool = false) -> SessionSummary {
            var row = SessionSummary(id: id, title: id, updatedAt: at, pinned: pinned)
            row.forkOf = root
            return row
        }
        func shape(_ list: [SessionSummary]) -> [[String]] { forkFamilies(list).map { [$0.head.id] + $0.forks.map(\.id) } }
        #expect(shape([one("b", 90, of: "root"), one("other", 50), one("a", 40, of: "root"), one("root", 10)])
            == [["other"], ["root", "a", "b"]])
        #expect(shape([one("a", 2, of: "root", pinned: true), one("root", 1)]) == [["a"], ["root"]])
        #expect(shape([one("a", 2, of: "gone")]) == [["a"]])
        // the newest of the family decides where it stands
        let now = Date(timeIntervalSince1970: 1_800_000_000)
        let list = [one("new", 1_800_000_000 - 1, of: "old"), one("old", 1_800_000_000 - 9 * 86_400)]
        let groups = groupSessions(list, now: now)
        #expect(groups.map(\.title) == ["Today"] && groups[0].sessions.map(\.id) == ["old", "new"])
        // folded, what is open or new still shows
        var fresh = one("b", 3, of: "root")
        fresh.unread = true
        let family = ForkFamily(head: one("root", 1), forks: [one("a", 2, of: "root"), fresh])
        #expect(family.shown(folded: false, current: nil).count == 2)
        #expect(family.shown(folded: true, current: nil).map(\.id) == ["b"])
        #expect(family.shown(folded: true, current: "a").map(\.id) == ["a", "b"])
        let row = #"{"id": "f1", "profile": "default", "title": "x", "created_at": 1, "updated_at": 2, "fork_of": "s1"}"#
        #expect(try JSONDecoder().decode(SessionSummary.self, from: Data(row.utf8)).forkOf == "s1")
    }

    @Test func forksAreApi34() {
        #expect(hasForks(34) && hasForks(40))
        #expect(!hasForks(33) && !hasForks(nil))
    }
}
