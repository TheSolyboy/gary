import Foundation
import GaryKit
import Testing

// Artifacts (API 15) and Quiff's jump. The JSON is copied from a real gary serve at API 15 (a
// throwaway home, artifacts made by a scripted model), so a change on either side shows here.

private let realList = ##"""
{"artifacts": [{"id": "art-6ed61233", "session_id": "20261130-114544-be5c", "agent": "gary", "title": "SQLite backup", "kind": "code", "language": "python", "created_at": 1796039178.2539604, "updated_at": 1796039178.2539604, "pinned_at": null, "version": 1, "size": 473, "pinned": false, "versions": 1, "excerpt": "# backup.py: copy a SQLite database safely while it is in use. Run: python backup.py src.db out.db import sqlite3 import sys def backup(source: str, target: st\u2026", "head": "# backup.py: copy a SQLite database safely while it is in use. Run: python backup.py src.db out.db\nimport sqlite3\nimport sys", "raw": "/v1/artifacts/art-6ed61233/raw?sig=731f7e01cc7b6f49dea27dc45cbad671"},
 {"id": "art-50e0f130", "session_id": "20261130-111052-5ceb", "agent": "gary", "title": "Pomodoro timer", "kind": "html", "language": "", "created_at": 1796037063.4832392, "updated_at": 1796037063.4832392, "pinned_at": 1796037339.9941115, "version": 1, "size": 4230, "pinned": true, "versions": 1, "excerpt": "Focus 25:00 Start Reset Skip Completed focus sessions: 0", "head": "<!DOCTYPE html>", "raw": "/v1/artifacts/art-50e0f130/raw?sig=ab1ce0c316ccbc65ffc9cb2c627e38f1"}],
 "total": 11}
"""##

private let realDocument = ##"""
{"id": "art-7472f1f1", "session_id": "20261130-114544-be5c", "agent": "gary", "title": "Release plan", "kind": "markdown", "language": "", "created_at": 1796039156.7246766, "updated_at": 1796039156.7246766, "pinned_at": null, "version": 1, "size": 362, "pinned": false, "versions": 1, "excerpt": "Release plan A short plan for shipping the next version. Steps Freeze the branch on Monday. Run the full test suite and the soak for a day. Write the notes, th\u2026", "raw": "/v1/artifacts/art-7472f1f1/raw?sig=acd7bcd2479517829f01166b198545c8", "shown": 1, "content": "# Release plan\n\nA short plan for shipping the next version.\n\n## Steps\n\n1. **Freeze** the branch on Monday.\n2. Run the full test suite and the soak for a day.\n3. Write the notes, then tag.\n\n## Risks\n\n- The migration is new: back up the database first.\n- `gary serve` must restart once.\n\n| Day | What |\n| --- | --- |\n| Mon | freeze |\n| Tue | soak |\n| Wed | ship |\n", "history": [{"version": 1, "size": 362, "created_at": 1796039156.7246766}], "session_title": "draw it [S:artsvg]"}
"""##

/// GET /v1/artifacts/art-52a5a17a?version=1 of an html artifact with two versions.
private let realOldVersion = ##"""
{"id": "art-52a5a17a", "session_id": "20261130-114544-be5c", "agent": "gary", "title": "Focus timer", "kind": "html", "language": "", "created_at": 1796039173.3394053, "updated_at": 1796039174.3695102, "pinned_at": null, "version": 2, "size": 1090, "pinned": false, "versions": 2, "excerpt": "Short break 05:00 Start Reset", "raw": "/v1/artifacts/art-52a5a17a/raw?sig=275f0ef3dda4f8a3f3ef569ffbd5eef3", "shown": 1, "content": "<!doctype html>\n<html><head><meta charset=\"utf-8\"><title>Foc", "history": [{"version": 1, "size": 1086, "created_at": 1796039173.3394053}, {"version": 2, "size": 1090, "created_at": 1796039174.3695102}], "session_title": null}
"""##

/// A stored session (GET /v1/sessions/{id}?messages=1, `messages`) with an artifact made and
/// then updated, as gary serve stores them.
private let realMessages = ##"""
[{"role": "user", "content": [{"type": "text", "text": "a timer"}]},
 {"role": "assistant", "content": [{"type": "tool_use", "id": "call_1", "name": "artifact", "input": {"action": "create", "title": "Focus timer", "kind": "html", "content": "<!doctype html>\n<html><head><title>Focus timer</title><style>b{}</style></head><body><b>Focus</b> 25:00</body></html>"}, "summary": "create html: Focus timer"}]},
 {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "call_1", "content": "Created artifact art-52a5a17a v1: \"Focus timer\" (html, 1.1 KB). The owner sees it in the panel next to the chat; don't paste the content into your answer."}]},
 {"role": "assistant", "content": [{"type": "tool_use", "id": "call_2", "name": "artifact", "input": {"action": "update", "id": "art-52a5a17a", "edits": [{"old": "25", "new": "5"}]}, "summary": "update art-52a5a17a (1 edit)"},
                                   {"type": "tool_use", "id": "call_3", "name": "artifact", "input": {"action": "list"}, "summary": "list"}]},
 {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "call_2", "content": "Updated artifact art-52a5a17a v2: \"Focus timer\" (html, 1.1 KB). The panel shows the new version."},
                              {"type": "tool_result", "tool_use_id": "call_3", "content": "art-52a5a17a v2 html Focus timer"}]},
 {"role": "assistant", "content": [{"type": "text", "text": "Changed it: a 5 minute break now."}]}]
"""##

private func decode<T: Decodable>(_ text: String) throws -> T {
    try JSONDecoder().decode(T.self, from: Data(text.utf8))
}

extension Transcript {
    fileprivate func card(at index: Int) -> ArtifactCard? {
        if case .artifact(_, let card) = items[index] { return card }
        return nil
    }
}

@Suite("Artifacts")
struct ArtifactTests {
    @Test func theListDecodesAsGarySendsIt() throws {
        let list: ArtifactList = try decode(realList)
        #expect(list.total == 11)
        let code = list.artifacts[0]
        #expect(code.id == "art-6ed61233")
        #expect(code.kindValue == .code && code.kindChip == "python")
        #expect(code.sessionID == "20261130-114544-be5c")
        #expect(code.head?.hasPrefix("# backup.py") == true)
        #expect(code.raw == "/v1/artifacts/art-6ed61233/raw?sig=731f7e01cc7b6f49dea27dc45cbad671")
        #expect(!code.pinned && list.artifacts[1].pinned)
        #expect(sortArtifacts(list.artifacts).map(\.id) == ["art-50e0f130", "art-6ed61233"])
    }

    @Test func oneArtifactWithItsVersions() throws {
        let doc: ArtifactDetail = try decode(realDocument)
        #expect(doc.id == "art-7472f1f1" && doc.shown == 1 && doc.versionNumbers == [1])
        #expect(doc.content.hasPrefix("# Release plan"))
        #expect(!doc.chatDeleted && doc.sessionTitle == "draw it [S:artsvg]")
        #expect(doc.fileName == "Release-plan.md")

        let old: ArtifactDetail = try decode(realOldVersion)
        #expect(old.summary.version == 2 && old.shown == 1)
        #expect(old.versionNumbers == [1, 2])
        #expect(old.previousVersion == nil && old.nextVersion == 2)
        // session_title null with a session id: the chat was deleted, the artifact stays
        #expect(old.chatDeleted)
    }

    @Test func excerptsAndFileNamesFollowTheServer() throws {
        let doc: ArtifactDetail = try decode(realDocument)
        // gary/artifacts.py `excerpt` made doc.summary.excerpt from the same content
        #expect(artifactExcerpt(kind: "markdown", content: doc.content) == doc.summary.excerpt)
        #expect(
            artifactExcerpt(kind: "html", content: "<html><head><title>x</title></head><body><p>Hi&nbsp;there</p></body></html>")
                == "Hi there")
        // the names gary serve puts in Content-Disposition
        #expect(artifactFileName(title: "Turns per day", kind: "svg") == "Turns-per-day.svg")
        #expect(artifactFileName(title: "SQLite backup", kind: "code", language: "python") == "SQLite-backup.py")
        #expect(artifactFileName(title: "  ..!", kind: "code", language: "cobol") == "artifact.txt")
    }

    @Test func theSignedLinkOpensAVersionOnThisGary() throws {
        let client = makeClient(FakeTransport(), url: "http://192.168.1.20:7317")
        let raw = "/v1/artifacts/art-4b42b441/raw?sig=9e6f7688beed0ce1a65e1dae5c54f636"
        #expect(
            client.artifactURL(raw: raw)?.absoluteString
                == "http://192.168.1.20:7317/v1/artifacts/art-4b42b441/raw?sig=9e6f7688beed0ce1a65e1dae5c54f636")
        #expect(
            client.artifactURL(raw: raw, version: 2, frame: true)?.absoluteString
                == "http://192.168.1.20:7317/v1/artifacts/art-4b42b441/raw?sig=9e6f7688beed0ce1a65e1dae5c54f636&version=2&frame=1")
        #expect(client.artifactURL(raw: "") == nil)
    }

    @Test func theRoutesAskWhatTheDesktopAsks() async throws {
        let transport = FakeTransport()
        transport.answer("GET /v1/artifacts?limit=200&q=turns&kind=svg", json: realList)
        transport.answer("GET /v1/artifacts/art-52a5a17a?version=1", json: realOldVersion)
        transport.answer("PATCH /v1/artifacts/art-6ed61233", json: ##"{"id": "art-6ed61233", "title": "Backup", "kind": "code", "pinned": true, "raw": "/v1/x"}"##)
        transport.answer("DELETE /v1/artifacts/art-6ed61233", json: #"{"deleted": "art-6ed61233"}"#)
        let client = makeClient(transport)
        #expect(try await client.artifacts(query: " turns ", kind: "svg").artifacts.count == 2)
        #expect(try await client.artifact("art-52a5a17a", version: 1).shown == 1)
        let pinned = try await client.pinArtifact("art-6ed61233", pinned: true)
        #expect(pinned.pinned)
        try await client.deleteArtifact("art-6ed61233")
        let bodies = transport.requests.compactMap { $0.httpBody }.map { String(decoding: $0, as: UTF8.self) }
        #expect(bodies == [#"{"pinned":true}"#])
    }

    @Test func aLiveTurnDrawsACardThatSaysWritingThenOpens() {
        var ev = Events()
        var t = Transcript()
        t.startTurn(text: "draw it")
        t.apply([ev("tool_writing", ["id": "call_9", "name": "artifact"])])
        #expect(t.kinds == ["user", "artifact"])
        #expect(t.card(at: 1)?.status == .writing)
        #expect(t.quiffState() == .writing)
        t.apply([ev("tool_started", ["id": "call_9", "name": "artifact", "summary": "create svg: Turns per day"])])
        #expect(t.card(at: 1)?.status == .running)
        #expect(t.card(at: 1)?.kind == "svg" && t.card(at: 1)?.title == "Turns per day")
        t.apply([
            ev(
                "tool_finished",
                [
                    "id": "call_9", "name": "artifact", "is_error": false, "seconds": 0.003,
                    "preview": "Created artifact art-4b42b441 v1: \"Turns per day\" (svg, 544 B).",
                    "artifact": [
                        "excerpt": "Turns per day", "id": "art-4b42b441", "version": 1, "title": "Turns per day",
                        "kind": "svg", "language": "", "action": "create",
                    ],
                ]),
            ev("text_delta", ["text": "Made it."]),
            ev("turn_done", ["stop_reason": "end_turn"]),
            ev("stream_end"),
        ])
        #expect(t.kinds == ["user", "artifact", "text"])
        let card = t.card(at: 1)
        #expect(card?.status == .ok && card?.canOpen == true)
        #expect(card?.id == "art-4b42b441" && card?.version == 1 && card?.excerpt == "Turns per day")
        #expect(t.toolCounts.isEmpty)
    }

    @Test func aCodeCardTakesItsLanguageFromTheSummary() {
        var ev = Events()
        var t = Transcript()
        t.startTurn(text: "q")
        t.apply([ev("tool_started", ["id": "c", "name": "artifact", "summary": "create python: SQLite backup"])])
        #expect(t.card(at: 1)?.kind == "code" && t.card(at: 1)?.kindChip == "python")
    }

    @Test func anUpdateWithoutTheEventFieldReadsThePreview() {
        var ev = Events()
        var t = Transcript()
        t.startTurn(text: "shorter")
        t.apply([
            ev("tool_started", ["id": "u1", "name": "artifact", "summary": "update art-52a5a17a (4 edits)"]),
            ev(
                "tool_finished",
                [
                    "id": "u1", "name": "artifact", "is_error": false, "seconds": 0.01,
                    "preview": "Updated artifact art-52a5a17a v2: \"Focus timer\" (html, 1.1 KB). The panel shows the new version.",
                ]),
        ])
        let card = t.card(at: 1)
        #expect(card?.action == "update" && card?.id == "art-52a5a17a" && card?.version == 2)
        #expect(card?.kind == "html" && card?.title == "Focus timer")
    }

    @Test func listAndReadStayToolRowsAndAFailedCallSaysWhy() {
        var ev = Events()
        var t = Transcript()
        t.startTurn(text: "q")
        t.apply([
            ev("tool_writing", ["id": "l1", "name": "artifact"]),
            ev("tool_started", ["id": "l1", "name": "artifact", "summary": "list"]),
            ev("tool_finished", ["id": "l1", "name": "artifact", "is_error": false, "seconds": 0.1, "preview": "2 artifacts"]),
            ev("tool_writing", ["id": "e1", "name": "artifact"]),
            ev("tool_started", ["id": "e1", "name": "artifact", "summary": "create html: Big"]),
            ev(
                "tool_finished",
                ["id": "e1", "name": "artifact", "is_error": true, "seconds": 0.1, "preview": "That is over 2 MB."]),
        ])
        #expect(t.kinds == ["user", "tools", "artifact"])
        #expect(t.tools(at: 1).map(\.status) == [.ok])
        #expect(t.card(at: 2)?.status == .error && t.card(at: 2)?.error == "That is over 2 MB.")
        #expect(t.card(at: 2)?.canOpen == false)
    }

    @Test func anApprovalOnAnArtifactCallGetsARow() {
        var ev = Events()
        var t = Transcript()
        t.startTurn(text: "q")
        t.apply([
            ev("tool_started", ["id": "a1", "name": "artifact", "summary": "create html: Page"]),
            ev("approval_needed", ["id": "a1", "name": "artifact", "summary": "create html: Page", "reason": "Trust check"]),
        ])
        #expect(t.kinds == ["user", "artifact", "tools"])
        #expect(t.pendingApprovals.map(\.id) == ["a1"])
        #expect(t.quiffState() == .waiting)
    }

    @Test func anInterruptStopsAWritingCard() {
        var ev = Events()
        var t = Transcript()
        t.startTurn(text: "q")
        t.apply([ev("tool_writing", ["id": "w", "name": "artifact"]), ev("interrupted")])
        #expect(t.card(at: 1)?.status == .error)
    }

    @Test func aStoredSessionDrawsItsCards() throws {
        let messages: [StoredMessage] = try decode(realMessages)
        let t = Transcript.from(messages: messages)
        #expect(t.kinds == ["user", "artifact", "artifact", "tools", "text"])
        let made = t.card(at: 1)
        #expect(made?.id == "art-52a5a17a" && made?.version == 1 && made?.status == .ok)
        #expect(made?.excerpt == "Focus 25:00")
        let changed = t.card(at: 2)
        #expect(changed?.action == "update" && changed?.version == 2)
        #expect(t.tools(at: 3).map(\.name) == ["artifact"])
    }

    @Test func theArtifactToolPutsQuiffToWriting() {
        #expect(quiffToolState("artifact") == .writing)
    }

    @Test func theCountIsInTheStatusAndTheSwitchInTheConfig() throws {
        let status: Status = try decode(#"{"version": "0.1.0", "model": "m", "running_turns": [], "artifacts": 11}"#)
        #expect(status.artifacts == 11)
        let old: Status = try decode(#"{"version": "0.1.0", "model": "m", "running_turns": []}"#)
        #expect(old.artifacts == nil)
        let config: ConfigState = try decode(#"{"model": "m", "efforts": [], "restart": [], "artifacts": {"enabled": false}}"#)
        #expect(config.artifacts?.enabled == false)
    }
}

/// A sheet with an idle body of 16 x 13 and the jump's moves, as quiff-sprites.json has them.
private func jumpSheet() -> QuiffSheet {
    func anim(_ ms: Int, _ anchor: [Int], _ size: [Int], frames: Int, loop: Bool = false) -> QuiffAnim {
        QuiffAnim(ms: ms, loop: loop, anchor: anchor, size: size, frames: Array(repeating: [0, 0], count: frames))
    }
    let full = QuiffSizeSheet(
        box: [-6, -6, 31, 19],
        states: [
            "idle": anim(450, [0, 0], [16, 13], frames: 3, loop: true),
            "crouch": anim(75, [1, 1], [18, 14], frames: 2),
            "air": anim(225, [1, 2], [18, 17], frames: 2),
            "land": anim(75, [1, 1], [18, 14], frames: 2),
        ])
    return QuiffSheet(palette: [:], full: full, compact: full)
}

@Suite("Quiff's jump")
struct QuiffJumpTests {
    let from = QuiffPoint(x: 40, y: 780)
    let to = QuiffPoint(x: 28, y: 300)

    @Test func theArcStartsAndEndsWhereItShouldAndTopsOutOverTheHigherEnd() {
        for (y0, y1) in [(780.0, 300.0), (300.0, 420.0), (500.0, 500.0)] {
            let h = 70.0
            #expect(abs(QuiffJump.arcY(0, from: y0, to: y1, height: h) - y0) < 1e-9)
            #expect(abs(QuiffJump.arcY(1, from: y0, to: y1, height: h) - y1) < 1e-9)
            let top = stride(from: 0.0, through: 1.0, by: 0.001).map { QuiffJump.arcY($0, from: y0, to: y1, height: h) }.min()!
            // screen y grows down: the top is `h` above the higher (smaller) end
            #expect(abs(top - (min(y0, y1) - h)) < 0.5)
        }
    }

    @Test func aJumpCrouchesFliesAndLands() {
        let sheet = jumpSheet()
        #expect(QuiffJump.totalMs(.jump) == 750 && QuiffJump.totalMs(.fade) == 300)
        let start = quiffFlightFrame(.jump, t: 0, from: from, to: to, sheet: sheet)
        #expect(start.pose == "crouch" && start.index == 0 && start.at == from && !start.done)
        #expect(quiffFlightFrame(.jump, t: 80, from: from, to: to, sheet: sheet).index == 1)
        let mid = quiffFlightFrame(.jump, t: 150 + 225, from: from, to: to, sheet: sheet)
        #expect(mid.pose == "air" && mid.index == 1)
        #expect(mid.at.x == 34)
        // going up to a message far above, the body is above the straight line half way
        #expect(mid.at.y < (from.y + to.y) / 2)
        let landing = quiffFlightFrame(.jump, t: 700, from: from, to: to, sheet: sheet)
        #expect(landing.pose == "land" && landing.at == to && !landing.done)
        #expect(quiffFlightFrame(.jump, t: 750, from: from, to: to, sheet: sheet).done)
    }

    @Test func aHopIsLowerThanAJump() {
        let a = QuiffPoint(x: 28, y: 300)
        let b = QuiffPoint(x: 28, y: 420)
        #expect(QuiffJump.arcHeight(.hop, from: a, to: b) == 36)
        #expect(QuiffJump.arcHeight(.jump, from: a, to: b) == 66)
        #expect(QuiffJump.arcHeight(.hop, from: a, to: QuiffPoint(x: 28, y: 1200)) == 48)
    }

    @Test func reducedMotionFadesOutThenIn() {
        let sheet = jumpSheet()
        let out = quiffFlightFrame(.fade, t: 75, from: from, to: to, sheet: sheet, rest: .thinking)
        #expect(out.at == from && abs(out.opacity - 0.5) < 1e-9 && out.pose == "idle")
        let back = quiffFlightFrame(.fade, t: 225, from: from, to: to, sheet: sheet, rest: .thinking)
        #expect(back.at == to && abs(back.opacity - 0.5) < 1e-9 && back.pose == "thinking")
        #expect(quiffFlightFrame(.fade, t: 300, from: from, to: to, sheet: sheet).done)
    }

    @Test func theFeetAndThePosesLineUpWithTheIdleBody() throws {
        let sheet = jumpSheet()
        // a Quiff view at (100, 200), scale 2: the body's corner is 6 px into the box
        let feet = sheet.feet(left: 100, top: 200, size: .full, scale: 2)
        #expect(feet == QuiffPoint(x: 100 + (6 + 8) * 2, y: 200 + (6 + 13) * 2))
        // idle drawn from those feet lands back on the body's corner
        let idle = try #require(sheet.poseRect("idle", at: feet, size: .full, scale: 2))
        #expect(idle.x == 112 && idle.y == 212 && idle.width == 32 && idle.height == 26)
        // the crouch frame is one pixel left and up of the body corner (its anchor)
        let crouch = try #require(sheet.poseRect("crouch", at: feet, size: .full, scale: 2))
        #expect(crouch.x == 110 && crouch.y == 210 && crouch.width == 36)
        #expect(sheet.poseRect("nope", at: feet, size: .full, scale: 2) == nil)
    }
}
