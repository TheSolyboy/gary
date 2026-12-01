import Foundation
import GaryKit
import Testing

@Suite("The client")
struct ClientTests {
    @Test func normalizesAddresses() throws {
        #expect(try normalizeURL("gary.example.com").absoluteString == "https://gary.example.com")
        #expect(try normalizeURL("192.168.1.20:7317/").absoluteString == "http://192.168.1.20:7317")
        #expect(try normalizeURL(" https://gary.test/base// ").absoluteString == "https://gary.test/base")
        #expect(throws: ApiError.self) { try normalizeURL("") }
        #expect(throws: ApiError.self) { try normalizeURL("ftp://x") }
    }

    @Test func healthSaysWhenGaryIsTooOld() async {
        let transport = FakeTransport()
        transport.answer("GET /v1/health", json: #"{"status":"ok","version":"0.0.9","api":5}"#)
        do {
            _ = try await makeClient(transport).health()
            Issue.record("an old Gary was accepted")
        } catch let error as ApiError {
            #expect(error.kind == .version)
        } catch {
            Issue.record("unexpected \(error)")
        }
        #expect(transport.requests.first?.value(forHTTPHeaderField: "Authorization") == nil)
    }

    @Test func healthSaysWhenSomethingElseAnswers() async {
        let transport = FakeTransport()
        transport.answer("GET /v1/health", json: "<html>")
        await #expect(throws: ApiError(.down, "Something answers at https://gary.test, but it is not Gary.")) {
            _ = try await makeClient(transport).health()
        }
    }

    @Test func aWrongTokenIsUnauthorized() async {
        let transport = FakeTransport()
        transport.answer("GET /v1/health", json: #"{"status":"ok","version":"1","api":6}"#)
        transport.answer("GET /v1/status", status: 401, json: #"{"error":"unauthorized"}"#)
        do {
            _ = try await makeClient(transport).check()
            Issue.record("a wrong token was accepted")
        } catch let error as ApiError {
            #expect(error.kind == .unauthorized)
        } catch {
            Issue.record("unexpected \(error)")
        }
        let status = transport.requests.last
        #expect(status?.value(forHTTPHeaderField: "Authorization") == "Bearer fake-token")
    }

    @Test func showsTheServersOwnErrorMessage() async {
        let transport = FakeTransport()
        transport.answer("POST /v1/sessions/s1/approvals/t1", status: 404, json: #"{"error":"no approval waits"}"#)
        await #expect(throws: ApiError(.http, "no approval waits", status: 404)) {
            try await makeClient(transport).answer(session: "s1", approval: "t1", approved: true)
        }
        let body = transport.requests.last?.httpBody.flatMap { try? JSONDecoder().decode(JSONValue.self, from: $0) }
        #expect(body == ["approved": true])
    }

    @Test func uploadsAFileAsItsBytesWithItsName() async throws {
        let transport = FakeTransport()
        transport.answer(
            "POST /v1/uploads", status: 201,
            json: #"{"type":"attachment","id":"u1","name":"blåbær photo.jpg","media_type":"image/jpeg","size":3,"kind":"image","created_at":1}"#)
        let ref = try await makeClient(transport).upload(Data([1, 2, 3]), name: "blåbær photo.jpg", mediaType: "image/jpeg")
        #expect(ref == AttachmentRef(id: "u1", name: "blåbær photo.jpg", mediaType: "image/jpeg", size: 3, kind: "image"))
        let request = try #require(transport.requests.last)
        #expect(request.httpBody == Data([1, 2, 3]))
        #expect(request.value(forHTTPHeaderField: "Content-Type") == "image/jpeg")
        #expect(request.value(forHTTPHeaderField: "X-Gary-Filename") == "bl%C3%A5b%C3%A6r%20photo.jpg")
    }

    @Test func startsATurnWithItsAttachmentsAndReadsTheEvents() async throws {
        let transport = FakeTransport()
        transport.stream([
            .head(200),
            sseBytes("id: 1\nevent: text_delta\ndata: {\"type\": \"text_delta\", \"text\": \"H"),
            sseBytes("i\"}\n\n: keep-alive\n\nid: 2\nevent: stream_end\ndata: {\"type\": \"stream_end\"}\n\n"),
        ])
        var seen: [WireEvent] = []
        for try await event in makeClient(transport).turn("s1", text: "look", attachments: ["u1", "u2"]) {
            seen.append(event)
        }
        #expect(seen.map(\.type) == ["text_delta", "stream_end"])
        #expect(seen.map(\.seq) == [1, 2])
        #expect(seen[0].string("text") == "Hi")
        let request = try #require(transport.requests.last)
        #expect(request.url?.path == "/v1/sessions/s1/turns")
        let body = try JSONDecoder().decode(JSONValue.self, from: try #require(request.httpBody))
        #expect(body == ["text": "look", "attachments": ["u1", "u2"]])
    }

    @Test func aStreamThatIsRefusedThrowsTheServersError() async {
        let transport = FakeTransport()
        transport.stream([.head(409), sseBytes(#"{"error":"a turn is already running in this session"}"#)])
        do {
            for try await _ in makeClient(transport).turn("s1", text: "again") {}
            Issue.record("the refusal was not thrown")
        } catch let error as ApiError {
            #expect(error == ApiError(.http, "a turn is already running in this session", status: 409))
        } catch {
            Issue.record("unexpected \(error)")
        }
    }

    @Test func attachingAsksFromTheLastEventSeen() async throws {
        let transport = FakeTransport()
        transport.stream([.head(200), sseBytes("id: 8\nevent: stream_end\ndata: {\"type\":\"stream_end\"}\n\n")])
        var count = 0
        for try await _ in makeClient(transport).attach("s 1", after: 7) { count += 1 }
        #expect(count == 1)
        #expect(transport.requests.last?.url?.absoluteString == "https://gary.test/v1/sessions/s%201/events?after=7")
    }

    @Test func aDroppedConnectionIsDown() async {
        let transport = FakeTransport()
        transport.stream([.head(200), sseBytes("id: 1\ndata: {\"type\":\"text_delta\",\"text\":\"a\"}\n\n")],
                         error: URLError(.networkConnectionLost))
        var kinds: [ApiError.Kind] = []
        do {
            for try await _ in makeClient(transport).attach("s1", after: 0) {}
        } catch let error as ApiError {
            kinds.append(error.kind)
        } catch {}
        #expect(kinds == [.down])
    }

    @Test func readsTheAnswersTheScreensUse() throws {
        let agents = ##"{"agents":[{"id":"gary","name":"Gary","colour":"#f2902b","model":"m","effort":null,"bank":"gary","prompt":null,"state":"idle","running":0},{"id":"merlin","name":"Merlin","colour":"#8f78f0","model":"m","effort":"high","bank":"merlin","prompt":"x","state":"working","running":1}]}"##
        struct Agents: Decodable { var agents: [Agent] }
        let list = try JSONDecoder().decode(Agents.self, from: Data(agents.utf8)).agents
        #expect(list.map(\.name) == ["Gary", "Merlin"])
        #expect(Agent.of(list, id: "default").id == "gary")
        #expect(Agent.of(list, id: "merlin").running == 1)
        #expect(Agent.of(list, id: "seneca").name == "seneca")

        let usage = #"{"plan":{"windows":[{"key":"five_hour","label":"5 hours","percent":42.5,"left":57.5,"resets_at":"2026-11-25T18:00:00Z"}],"fetched_at":1},"daily":[{"day":"2026-11-25","input_tokens":1,"output_tokens":2,"cache_read_tokens":0,"cache_write_tokens":0,"requests":1,"total_tokens":3}],"week_start":0,"week":{"input_tokens":1,"output_tokens":2,"cache_read_tokens":0,"cache_write_tokens":0,"requests":1,"total_tokens":3},"by_model":[],"recall":{},"first_token_ms_median":null,"first_token_samples":0}"#
        let decoded = try JSONDecoder().decode(Usage.self, from: Data(usage.utf8))
        #expect(decoded.plan?.windows.first?.percent == 42.5)
        #expect(decoded.week?.totalTokens == 3)

        let jobs = #"{"jobs":[{"id":"j1","name":"Morning","schedule":"0 7 * * *","prompt":"p","model":null,"cwd":"/","enabled":true,"created_at":1,"next_run_at":2,"last_run_at":1,"last_run":{"id":4,"job_id":"j1","session_id":"s9","started_at":1,"finished_at":2,"status":"ok","output":"All quiet.\nMore","error":null}}]}"#
        struct Jobs: Decodable { var jobs: [Job] }
        let job = try #require(try JSONDecoder().decode(Jobs.self, from: Data(jobs.utf8)).jobs.first)
        #expect(job.lastRun?.firstLine == "All quiet.")
        #expect(job.lastRun?.sessionID == "s9")
    }

    @Test func registersThisPhoneForPush() async throws {
        let transport = FakeTransport()
        transport.answer("POST /v1/devices", status: 201, json: #"{"ok":true,"push":true}"#)
        let sends = try await makeClient(transport).registerDevice(
            DeviceRegistration(token: "ab12", name: "iPhone", environment: "sandbox", watch: "s1"))
        #expect(sends)
        let body = try JSONDecoder().decode(JSONValue.self, from: try #require(transport.requests.last?.httpBody))
        #expect(body == ["token": "ab12", "name": "iPhone", "environment": "sandbox", "watch": "s1"])
        #expect(hexToken(Data([0xab, 0x01, 0xff])) == "ab01ff")
    }
}

@Suite("Following a turn")
@MainActor
struct FollowTests {
    @Test func attachesAgainFromTheLastEventWhenTheStreamDrops() async throws {
        var ev = Events()
        let e1 = ev("text_delta", ["text": "a"])
        let e2 = ev("text_delta", ["text": "b"])
        let e3 = ev("stream_end")
        var seen: [WireEvent] = []
        var attached: [Int] = []
        var reconnecting = 0
        var reconnected = 0
        let end = try await followTurn(
            eventStream([e1, e2], fail: URLError(.networkConnectionLost)),
            attach: { after in
                attached.append(after)
                return attached.count == 1
                    ? eventStream([], fail: URLError(.notConnectedToInternet)) : eventStream([e3])
            },
            onEvent: { seen.append($0) },
            onReconnecting: { _, _ in reconnecting += 1 },
            onReconnected: { reconnected += 1 },
            sleep: { _ in })
        #expect(end == .done)
        #expect(attached == [2, 2])
        #expect(seen.map(\.seq) == [1, 2, 3])
        #expect(reconnecting == 2)
        #expect(reconnected == 1)
    }

    @Test func aStreamThatJustEndsEarlyCountsAsADrop() async throws {
        var ev = Events()
        var attached: [Int] = []
        let first = ev("text_delta", ["text": "a"])
        let interrupted = ev("interrupted")
        let end = try await followTurn(
            eventStream([first]),
            attach: { after in
                attached.append(after)
                return eventStream([interrupted])
            },
            onEvent: { _ in },
            sleep: { _ in })
        #expect(end == .interrupted)
        #expect(attached == [1])
    }

    @Test func doesNotAttachToAnOlderTurnWhenTheNewOneNeverStarted() async {
        var attached = false
        do {
            _ = try await followTurn(
                eventStream([], fail: ApiError(.http, "a turn is already running", status: 409)),
                attach: { _ in
                    attached = true
                    return eventStream([])
                },
                onEvent: { _ in })
            Issue.record("no error")
        } catch let error as ApiError {
            #expect(error.status == 409)
        } catch {
            Issue.record("unexpected \(error)")
        }
        #expect(!attached)
    }

    @Test func givesUpWhenTheDaemonNoLongerHasTheTurn() async throws {
        var ev = Events()
        let first = ev("text_delta", ["text": "a"])
        let end = try await followTurn(
            eventStream([first], fail: URLError(.networkConnectionLost)),
            attach: { _ in eventStream([], fail: ApiError(.http, "no turn to attach to", status: 404)) },
            onEvent: { _ in },
            sleep: { _ in })
        #expect(end == .lost)
    }

    @Test func stopsQuietlyWhenTheViewGoesAway() async throws {
        let task = Task { @MainActor () -> TurnEnd in
            var ev = Events()
            let first = ev("text_delta", ["text": "a"])
            return try await followTurn(
                eventStream([first], fail: URLError(.networkConnectionLost)),
                attach: { _ in eventStream([]) },
                onEvent: { _ in withUnsafeCurrentTask { $0?.cancel() } },
                sleep: { _ in })
        }
        #expect(try await task.value == .aborted)
    }

    @Test func backsOffUpToFiveSeconds() {
        #expect((1...7).map(backoff) == [500, 1000, 2000, 4000, 5000, 5000, 5000])
    }
}
