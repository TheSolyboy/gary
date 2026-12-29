import Foundation
import GaryKit
import Testing

// Voice mode on the phone: the routes, the loop as the chat drives it (VoiceDriver, with a fake
// microphone, speaker and chat), the visualizers and the sound's maths. The JSON is a real gary
// serve's (API 26) with tests/fake_elevenlabs.py behind it.

private let realVoice = #"{"enabled": true, "ready": true, "provider": "elevenlabs", "voice": "", "tts_model": "eleven_flash_v2_5", "stt_model": "scribe_v3", "language": ""}"#
private let realVoices = #"{"voices": [{"id": "voice00", "name": "Voice 0", "labels": {"accent": "american"}, "preview_url": "https://cdn.example/voice0.mp3", "category": "premade"}, {"id": "voice01", "name": "Voice 1", "category": "premade"}, {"id": "voice02", "name": "Voice 2", "category": "premade"}], "default": "voice00"}"#
private let realUsage = #"{"used": 12345, "limit": 30000, "left": 17655, "resets_at": 1767225600, "tier": "starter", "unit": "characters"}"#

@Suite("Voice routes")
struct VoiceRouteTests {
    @Test func readsTheSettingsVoicesAndCredits() async throws {
        let transport = FakeTransport()
        transport.answer("GET /v1/voice", json: realVoice)
        transport.answer("GET /v1/voice/voices", json: realVoices)
        transport.answer("GET /v1/voice/usage", json: realUsage)
        let client = makeClient(transport)
        let settings = try await client.voice()
        #expect(settings == VoiceSettings(enabled: true, ready: true, ttsModel: "eleven_flash_v2_5", sttModel: "scribe_v3"))
        let list = try await client.voices()
        #expect(list.voices.map(\.id) == ["voice00", "voice01", "voice02"])
        #expect(list.fallback?.name == "Voice 0")
        #expect(list.inUse("") == "Voice 0")
        #expect(list.inUse("voice02") == "Voice 2")
        #expect(list.inUse("gone") == "gone")
        #expect(list.voices[0].line == "stock · american")
        #expect(list.voices[1].line == "stock")
        let usage = try await client.voiceUsage()
        #expect(usage == VoiceUsage(used: 12345, limit: 30000, left: 17655, resetsAt: 1_767_225_600, tier: "starter"))
        #expect(!usage.low)
        #expect(usage.leftLine == "17,655 of 30,000 characters left this period.")
        #expect(VoiceUsage(used: 9500, limit: 10000, left: 500).low)
        #expect(VoiceUsage(used: 0, limit: 0, left: 0).share == 1)
    }

    @Test func anOlderListWithoutDefaultsStillReads() throws {
        let list = try JSONDecoder().decode(VoiceList.self, from: Data(#"{"voices": [{"id": "a", "name": "A"}]}"#.utf8))
        #expect(list.defaultID == nil)
        #expect(list.inUse("") == "")
    }

    @Test func sendsARecordingAndReadsTheText() async throws {
        let transport = FakeTransport()
        transport.answer("POST /v1/voice/transcribe?language=nb", json: #"{"text": "hei", "language": "nor", "ms": 5}"#)
        let heard = try await makeClient(transport).transcribe(
            VoiceRecording(data: Data([1, 2, 3]), type: "audio/mp4"), language: "nb")
        #expect(heard.text == "hei")
        let request = try #require(transport.requests.last)
        #expect(request.value(forHTTPHeaderField: "Content-Type") == "audio/mp4")
        #expect(request.httpBody == Data([1, 2, 3]))
    }

    @Test func voiceOffOrNoKeyIsAPlainRefusal() async {
        let transport = FakeTransport()
        transport.answer(
            "POST /v1/voice/speak", status: 409,
            json: #"{"error": "Voice needs an API key. Add your ElevenLabs key in Settings > Voice."}"#)
        do {
            _ = try await makeClient(transport).speak("Hi.")
            Issue.record("the refusal was not thrown")
        } catch let error as ApiError {
            #expect(error.status == 409)
            #expect(error.message == "Voice needs an API key. Add your ElevenLabs key in Settings > Voice.")
        } catch {
            Issue.record("unexpected \(error)")
        }
    }

    @Test func speaksWithAnotherVoiceForAPreview() async throws {
        let transport = FakeTransport()
        transport.answer("POST /v1/voice/speak", json: "ID3")
        let audio = try await makeClient(transport).speak("Hello.", voice: "voice01")
        #expect(audio == Data("ID3".utf8))
        let body = try JSONDecoder().decode(JSONValue.self, from: try #require(transport.requests.last?.httpBody))
        #expect(body == ["text": "Hello.", "voice": "voice01"])
    }

    @Test func aSpokenTurnSaysSo() async throws {
        let transport = FakeTransport()
        transport.stream([.head(200), sseBytes("id: 1\nevent: stream_end\ndata: {\"type\": \"stream_end\"}\n\n")])
        for try await _ in makeClient(transport).turn("s1", text: "hello", voice: true) {}
        let body = try JSONDecoder().decode(JSONValue.self, from: try #require(transport.requests.last?.httpBody))
        #expect(body == ["text": "hello", "voice": true])
    }

    @Test func readsAndSendsTheThirdRoundsShapes() async throws {
        // as a real gary serve answered at API 29 (logs/capture2.txt in the scratch dir)
        let transport = FakeTransport()
        transport.answer(
            "GET /v1/voice/models",
            json: #"{"models": [{"id": "eleven_flash_v2_5", "name": "Eleven Flash v2.5", "languages": ["en", "no"], "description": "Ultra-fast model optimized for real-time use", "most_chars": 40000}, {"id": "eleven_multilingual_v2", "name": "Eleven Multilingual v2", "languages": ["en"]}], "chosen": "eleven_flash_v2_5"}"#)
        transport.answer("GET /v1/voice/voices?language=no", json: realVoices)
        transport.answer("POST /v1/voice/trace", json: #"{"kept": 1, "dropped": 0}"#)
        transport.answer("POST /v1/voice/transcribe", json: #"{"text": "hei", "language": "no", "ms": 5}"#)
        transport.answer("POST /v1/voice/speak", json: "ID3")
        let client = makeClient(transport)
        let models = try await client.voiceModels()
        #expect(models.chosen == "eleven_flash_v2_5")
        #expect(models.models[0] == SpeechModel(id: "eleven_flash_v2_5", name: "Eleven Flash v2.5", languages: ["en", "no"], description: "Ultra-fast model optimized for real-time use", mostChars: 40000))
        #expect(models.models[1].description == nil && models.models[1].mostChars == nil)
        #expect(try await client.voices(language: "no").defaultID == "voice00")
        let answer = try await client.voiceTrace(id: "abc123", client: "ios", events: [["t": 1, "kind": "open"]])
        #expect(answer.kept == 1 && !answer.off)
        let sent = try JSONDecoder().decode(JSONValue.self, from: try #require(transport.requests.last?.httpBody))
        #expect(sent == ["id": "abc123", "client": "ios", "events": [["t": 1, "kind": "open"]]])
        let off = try JSONDecoder().decode(VoiceTraceAnswer.self, from: Data(#"{"kept": 0, "dropped": 0, "off": true}"#.utf8))
        #expect(off.off)
        #expect(try await client.transcribe(VoiceRecording(data: Data([1]), type: "audio/mp4")).language == "no")
        _ = try await client.speak("Hei der.", language: "no")
        let spoken = try JSONDecoder().decode(JSONValue.self, from: try #require(transport.requests.last?.httpBody))
        #expect(spoken == ["text": "Hei der.", "language": "no"])
        // a voice from a list with languages (API 29)
        let checked = try JSONDecoder().decode(VoiceInfo.self, from: Data(#"{"id": "v", "name": "V", "languages": ["no", "en"]}"#.utf8))
        #expect(checked.languages == ["no", "en"])
    }

    @Test func aSpokenTurnCarriesTheLanguageItWasHeardIn() async throws {
        let transport = FakeTransport()
        transport.stream([.head(200), sseBytes("id: 1\nevent: stream_end\ndata: {\"type\": \"stream_end\"}\n\n")])
        for try await _ in makeClient(transport).turn("s1", text: "Hallo?", voice: true, language: "no") {}
        let body = try JSONDecoder().decode(JSONValue.self, from: try #require(transport.requests.last?.httpBody))
        #expect(body == ["text": "Hallo?", "voice": true, "language": "no"])
        // a typed turn never carries one
        transport.stream([.head(200), sseBytes("id: 1\nevent: stream_end\ndata: {\"type\": \"stream_end\"}\n\n")])
        for try await _ in makeClient(transport).turn("s1", text: "Hallo?", language: "no") {}
        let typed = try JSONDecoder().decode(JSONValue.self, from: try #require(transport.requests.last?.httpBody))
        #expect(typed == ["text": "Hallo?"])
    }

    @Test func theConfigCarriesVoiceAndTheFeatureRow() throws {
        let config = try JSONDecoder().decode(
            ConfigState.self, from: Data(#"{"model": "x", "voice": \#(realVoice), "secrets": {"ELEVENLABS_API_KEY": true}}"#.utf8))
        #expect(config.voice?.ready == true)
        #expect(config.secrets[voiceKeyName] == true)
        let row = try #require(features.first { $0.id == "voice" })
        #expect(row.read(config) == true)
        #expect(row.patch(false) == ["voice": ["enabled": false]])
        #expect(row.section == .voice)
        // an older Gary has no voice: no row
        let old = try JSONDecoder().decode(ConfigState.self, from: Data(#"{"model": "x"}"#.utf8))
        #expect(row.read(old) == nil)
    }

    @Test func saysWhyVoiceModeCannotOpen() {
        #expect(voiceBlocked(VoiceSettings(enabled: true, ready: true), api: 23) != nil)
        #expect(voiceBlocked(nil, api: 26) == "Gary has not said yet whether voice is on. Try again in a moment.")
        #expect(voiceBlocked(VoiceSettings(enabled: false, ready: false), api: 26) == "Voice is off. Turn it on in Settings > Voice.")
        #expect(voiceBlocked(VoiceSettings(enabled: true, ready: false), api: 25) == "Voice needs an ElevenLabs key. Add it in Settings > Voice.")
        #expect(voiceBlocked(VoiceSettings(enabled: true, ready: true), api: 25) == nil)
        #expect(hasVoiceMode(25) && !hasVoiceMode(24) && !hasVoiceMode(nil))
        #expect(voiceLanguageName("") == "Automatic")
        #expect(voiceLanguageName("no") == "Norwegian")
        #expect(voiceLanguageName("xx") == "xx")
        #expect(groupedNumber(1_234_567) == "1,234,567")
        #expect(groupedNumber(999) == "999")
        // Settings' list says what Voice holds on this Gary
        #expect(SettingsPage.voice.line(api: 23) == "Speech language for the mic")
        #expect(SettingsPage.voice.line(api: 25) == "Voice mode, and the mic's speech language")
        #expect(SettingsPage.memory.line(api: 26) == SettingsPage.memory.line)
    }
}

// --- the loop, driven like the chat drives it ----------------------------------------------------

/// A microphone that hears what the test says, frame by frame.
@MainActor
final class FakeMic: VoiceMicrophone {
    var level = -70.0
    private(set) var recording = false
    var records = 0
    var drops = 0
    var closed = false
    /// What finish() hands over (nil: nothing was recorded).
    var recorded: VoiceRecording? = VoiceRecording(data: Data([1]), type: "audio/mp4")

    /// How many times the level was read (the loop hears the microphone).
    var reads = 0
    func db() -> Double {
        reads += 1
        return level
    }
    func read() -> VoiceSound { VoiceSound(level: voiceLevelOf(level), instant: voiceLevelOf(level)) }
    func record() {
        records += 1
        recording = true
    }
    func finish() -> VoiceRecording? {
        // nothing was recording: nothing to hand over, as the phone's recorder
        let was = recording
        recording = false
        return was ? recorded : nil
    }
    func drop() {
        drops += 1
        recording = false
    }
    func close() { closed = true }

    /// How sure it is that what it hears is speech (nil: a microphone that has only levels).
    var sure: Double? = nil
    var afreshes = 0
    func pieces() -> [VoicePiece]? {
        guard let sure else { return nil }
        reads += 1
        return [VoicePiece(db: level, ms: 30, speech: sure)]
    }
    func afresh() { afreshes += 1 }
}

/// A speaker that plays when the test says so.
@MainActor
final class FakeSpeaker: VoiceSpeaker {
    let events: VoiceSpeakerEvents
    var said: [String] = []
    var queued: [String] = []
    /// What each clip given would fetch, in order.
    var fetches: [@Sendable () async throws -> Data] = []
    var hushes = 0
    var level = -100.0
    /// A clip started playing and has not been played to its end.
    var playing = false

    init(_ events: VoiceSpeakerEvents) {
        self.events = events
    }

    func say(_ text: String, fetch: @escaping @Sendable () async throws -> Data) {
        said.append(text)
        queued.append(text)
        fetches.append(fetch)
    }
    var pending: Int { queued.count }
    var active: Bool { !queued.isEmpty || playing }
    func hush() {
        hushes += 1
        queued = []
        playing = false
    }
    func close() {
        queued = []
        playing = false
    }
    func sound() -> VoiceSound { VoiceSound(level: 0.5, instant: 0.5) }
    func db() -> Double { level }
    func tick() {}

    /// The next clip starts playing.
    func play() {
        guard !queued.isEmpty else { return }
        playing = true
        events.onClip(queued.removeFirst())
    }

    /// Everything given has been played.
    func done() {
        playing = false
        events.onIdle()
    }
}

/// The chat: what was sent, answered and stopped.
@MainActor
final class FakeChat: VoiceHost {
    var sent: [String] = []
    /// The language each message went with.
    var sentIn: [String] = []
    var answers: [(String, String)] = []
    var interrupts = 0
    var heard = "What is in the backup folder?"
    /// The language the recording is heard in.
    var heardIn = ""
    var hearingError: (any Error)? = nil
    var accept = true
    /// The language each clip was asked in.
    var spokenIn: [String] = []
    /// Where the trace goes (nil: this Gary keeps none).
    var traces: TraceBox? = nil

    func send(_ text: String, language: String) async -> Bool {
        sent.append(text)
        sentIn.append(language)
        return accept
    }
    func answer(question: String, text: String) async { answers.append((question, text)) }
    func interruptTurn() async { interrupts += 1 }
    func transcribe(_ recording: VoiceRecording, trace: String) async throws -> Transcription {
        transcribed.append(recording)
        if !gated {
            if let hearingError { throw hearingError }
            if !heards.isEmpty { return Transcription(text: heards.removeFirst(), language: heardIn, ms: 5) }
            return Transcription(text: heard, language: heardIn, ms: 5)
        }
        // the test says when each clip comes back (`back`): he talks on meanwhile
        return await withCheckedContinuation { waiting.append($0) }
    }

    /// The clips turned into text so far, in order.
    var transcribed: [VoiceRecording] = []
    /// What the next clips are heard as, in order (then `heard`).
    var heards: [String] = []
    /// Each clip waits for `back` (a slow speech to text).
    var gated = false
    private var waiting: [CheckedContinuation<Transcription, Never>] = []

    /// The oldest clip on its way comes back as `text`.
    func back(_ text: String) async {
        guard !waiting.isEmpty else { return }
        waiting.removeFirst().resume(returning: Transcription(text: text, language: heardIn, ms: 700))
        for _ in 0..<20 { await Task.yield() }
    }

    /// Clips waiting for `back`.
    var onTheirWay: Int { waiting.count }
    func speech(for text: String, language: String) -> @Sendable () async throws -> Data {
        spokenIn.append(language)
        return { Data() }
    }
    func traceSender() -> VoiceTraceSend? {
        guard let traces else { return nil }
        return { id, events in
            await traces.add(id, events)
            return false
        }
    }
}

/// What a trace sent: each batch with its session's id.
@MainActor
final class TraceBox {
    var batches: [(id: String, events: [JSONValue])] = []
    var events: [JSONValue] { batches.flatMap(\.events) }

    func add(_ id: String, _ events: [JSONValue]) {
        batches.append((id, events))
    }

    /// The events of one kind, as objects.
    func kind(_ kind: String) -> [[String: JSONValue]] {
        events.compactMap(\.objectValue).filter { $0["kind"] == .string(kind) }
    }
}

/// A clock the test moves.
@MainActor
final class Clock {
    var ms = 0.0
}

@MainActor
struct Rig {
    let driver: VoiceDriver
    let mic: FakeMic
    let chat: FakeChat
    let clock: Clock
    let speakers: SpeakerBox

    var speaker: FakeSpeaker { speakers.last! }

    /// Frames of `ms` at `db`, 30 ms apart.
    func hear(_ db: Double, for ms: Double) {
        mic.level = db
        var spent = 0.0
        while spent < ms {
            clock.ms += 30
            spent += 30
            driver.tick()
        }
    }

    /// Him talking at `db` for `ms`: syllables with short dips, 30 ms frames (speech is never one
    /// steady level, which end of speech takes for a hum).
    func talk(_ db: Double, for ms: Double) {
        var spent = 0.0
        var frame = 0
        while spent < ms {
            mic.level = frame % 8 < 6 ? db : db - 16
            clock.ms += 30
            spent += 30
            frame += 1
            driver.tick()
        }
        mic.level = db
    }

    /// Let what the loop started run (a clip going on its way).
    func yields() async {
        for _ in 0..<20 { await Task.yield() }
    }

    /// Whether the loop hears the microphone now (it reads its level, frame by frame).
    func hears() -> Bool {
        let before = mic.reads
        hear(mic.level, for: 60)
        return mic.reads > before
    }

    /// Talk, stop, and wait for his words to be sent.
    func say() async {
        hear(-70, for: 400)
        talk(-20, for: 1500)
        hear(-70, for: 1300)
        await driver.settled()
    }
}

@MainActor
final class SpeakerBox {
    var all: [FakeSpeaker] = []
    var last: FakeSpeaker? { all.last }
}

@MainActor
func rig(micError: VoiceMicError? = nil, bargeIn: Bool = false, traces: TraceBox? = nil) async -> Rig {
    let mic = FakeMic()
    let clock = Clock()
    let box = SpeakerBox()
    let driver = VoiceDriver(
        openMic: {
            if let micError { throw micError }
            return mic
        },
        makeSpeaker: { events in
            let speaker = FakeSpeaker(events)
            box.all.append(speaker)
            return speaker
        },
        now: { clock.ms })
    driver.bargeIn = { bargeIn }
    let chat = FakeChat()
    chat.traces = traces
    driver.open(chat)
    await driver.settled()
    return Rig(driver: driver, mic: mic, chat: chat, clock: clock, speakers: box)
}

/// A transcript of one turn: his message, then the answer so far.
func answer(_ text: String, running: Bool = true, extra: [WireEvent] = []) -> Transcript {
    var t = Transcript()
    t.startTurn(text: "What is in the backup folder?")
    var seq = 0
    if !text.isEmpty {
        seq += 1
        t.apply(WireEvent("text_delta", seq: seq, ["text": .string(text)]))
    }
    for event in extra { t.apply(event) }
    t.running = running
    return t
}

@Suite("Voice mode, driven")
@MainActor
struct VoiceDriverTests {
    @Test func oneWholeSpokenExchange() async {
        let r = await rig()
        #expect(r.driver.state.phase == .listening)
        // the microphone is heard; a recording starts when he talks
        #expect(r.hears())
        #expect(!r.mic.recording)
        await r.say()
        #expect(r.mic.records == 1)
        // his words went out as his message
        #expect(r.chat.sent == ["What is in the backup folder?"])
        #expect(r.driver.state.phase == .thinking)
        #expect(r.driver.state.heard == "What is in the backup folder?")
        // the answer streams: the first sentence is asked for before the answer is complete
        r.driver.follow(answer("Three things are in it. Most"))
        #expect(r.speaker.said == ["Three things are in it."])
        r.speaker.play()
        #expect(r.driver.state.phase == .speaking)
        #expect(r.driver.state.saying == "Three things are in it.")
        // more arrives while the first plays: one request is kept ahead of what plays, so what
        // piled up goes out at once, in one request
        r.driver.follow(answer("Three things are in it. Most of it is photos. The rest is old builds. And"))
        #expect(r.speaker.said == ["Three things are in it.", "Most of it is photos. The rest is old builds."])
        r.driver.follow(answer("Three things are in it. Most of it is photos. The rest is old builds. And notes."))
        // the speaker has one waiting: the next waits too
        #expect(r.speaker.said.count == 2)
        r.speaker.play()
        #expect(r.driver.state.saying == "Most of it is photos. The rest is old builds.")
        r.driver.follow(answer("Three things are in it. Most of it is photos. The rest is old builds. And notes.", running: false))
        #expect(r.speaker.said.last == "And notes.")
        #expect(r.driver.state.phase == .speaking)
        r.speaker.play()
        r.speaker.done()
        // all said and the turn over: listening again
        #expect(r.driver.state.phase == .listening)
        #expect(r.hears())
    }

    @Test func silenceAndACoughAreNeverSent() async {
        let r = await rig()
        r.hear(-70, for: 4000)
        r.hear(-15, for: 200)
        r.hear(-70, for: 2000)
        await r.driver.settled()
        #expect(r.chat.sent.isEmpty)
        #expect(r.driver.state.phase == .listening)
    }

    // Voice round four, from the phone's trace: what he says while a
    // clip is on its way is heard, and a room that stays louder after him does not keep it hearing.

    @Test func theTraceAFaintSoundIsSentAndHisSentenceThatStartsMeanwhileIsKept() async {
        let r = await rig()
        r.chat.gated = true
        r.hear(-61, for: 900)
        // 12116: a faint sound, 16 dB over the room, is a message of its own
        r.hear(-44.5, for: 400)
        r.hear(-61, for: 1300)
        await r.yields()
        #expect(r.driver.state.phase == .sending)
        #expect(r.chat.onTheirWay == 1)
        // 14497: he starts his sentence before it is back (the old loop was deaf here)
        r.talk(-25, for: 300)
        #expect(r.driver.state.phase == .hearing)
        #expect(r.mic.records == 2)
        // the faint sound had no words: nothing is said about it, and he is still heard
        await r.chat.back("")
        #expect(r.driver.state.phase == .hearing)
        #expect(r.driver.state.note == nil)
        r.talk(-20, for: 1500)
        r.hear(-61, for: 1300)
        await r.yields()
        #expect(r.driver.state.phase == .sending)
        await r.chat.back("What is the weather in Haugesund right now?")
        await r.driver.settled()
        #expect(r.chat.sent == ["What is the weather in Haugesund right now?"])
        #expect(r.chat.transcribed.count == 2)
        #expect(r.driver.state.phase == .thinking)
    }

    @Test func theTraceAWordsSaidWhileTheClipBeforeIsOnItsWayGoWithItAsOneMessage() async {
        let r = await rig()
        r.chat.gated = true
        r.hear(-61, for: 900)
        r.talk(-20, for: 1200)
        r.hear(-61, for: 1200)
        await r.yields()
        #expect(r.driver.state.phase == .sending)
        r.talk(-20, for: 800)
        await r.chat.back("Wake me at half past six")
        #expect(r.driver.state.phase == .hearing)
        #expect(r.chat.sent.isEmpty)
        r.hear(-61, for: 1300)
        await r.yields()
        await r.chat.back("tomorrow.")
        await r.driver.settled()
        #expect(r.chat.sent == ["Wake me at half past six tomorrow."])
    }

    @Test func theTraceALoudMessageEndsThoughTheRoomStaysOverTheFloorItLearnt() async {
        let r = await rig()
        r.hear(-62, for: 900)
        // 34719: loud speech, then a hum 14 dB over the floor the microphone learnt
        r.talk(-14, for: 2000)
        r.hear(-48, for: 1500)
        await r.driver.settled()
        #expect(r.chat.sent == ["What is in the backup folder?"])
    }

    // From a drive: the fan had to be off before he was understood to be done, faint sounds went
    // as messages, and a pause to think cut his sentence.

    /// A fan as a car's microphone hears it: up and down 14 dB from one moment to the next.
    private func fan(_ r: Rig, for ms: Double) {
        var spent = 0.0
        while spent < ms {
            r.hear([-50, -41, -46, -37, -44, -51][Int(spent / 30) % 6], for: 30)
            spent += 30
        }
    }

    @Test func aFanNeverStartsAMessageNorHoldsOneOpen() async {
        let r = await rig()
        r.mic.sure = 0.05
        fan(r, for: 4000)
        #expect(r.driver.state.phase == .listening)
        // his voice is hardly louder than the fan
        r.mic.sure = 0.9
        fan(r, for: 1500)
        #expect(r.driver.state.phase == .hearing)
        r.mic.sure = 0.05
        fan(r, for: 1300)
        await r.yields()
        await r.driver.settled()
        #expect(r.chat.sent == ["What is in the backup folder?"])
    }

    @Test func aSoundThatIsNotSpeechIsNeverSent() async {
        let r = await rig()
        r.mic.sure = 0.1
        r.hear(-61, for: 900)
        // a door, a plate: 16 dB and more over the room
        r.talk(-30, for: 800)
        r.hear(-61, for: 1500)
        await r.driver.settled()
        #expect(r.chat.transcribed.isEmpty)
        #expect(r.driver.state.phase == .listening)
    }

    @Test func whatWasHeardWhileGarySpokeIsForgotten() async {
        let r = await rig()
        #expect(r.mic.afreshes == 1)
        await r.say()
        r.driver.follow(answer("Two folders."))
        r.driver.follow(answer("Two folders.", running: false))
        r.speaker.play()
        r.speaker.done()
        #expect(r.driver.state.phase == .listening)
        #expect(r.mic.afreshes == 2)
    }

    @Test func halfASentenceWaitsForTheRest() async {
        let r = await rig()
        r.chat.gated = true
        r.hear(-61, for: 900)
        r.talk(-20, for: 1500)
        r.hear(-61, for: 1200)
        await r.yields()
        await r.chat.back("So for example can you just check")
        // he thinks: nothing goes yet
        r.hear(-61, for: 600)
        await r.yields()
        #expect(r.chat.sent.isEmpty)
        #expect(r.driver.state.phase == .sending)
        r.talk(-20, for: 900)
        await r.yields()
        #expect(r.driver.state.phase == .hearing)
        r.hear(-61, for: 1200)
        await r.yields()
        await r.chat.back("the load on the server?")
        await r.driver.settled()
        #expect(r.chat.sent == ["So for example can you just check the load on the server?"])
    }

    @Test func halfASentenceGoesWhenNothingMoreIsSaid() async {
        let r = await rig()
        r.chat.gated = true
        r.hear(-61, for: 900)
        r.talk(-20, for: 1500)
        r.hear(-61, for: 1200)
        await r.yields()
        await r.chat.back("So for example can you just check")
        r.hear(-61, for: VoicePause.standard.graceMs - 100)
        await r.yields()
        #expect(r.chat.sent.isEmpty)
        r.hear(-61, for: 200)
        await r.yields()
        #expect(r.chat.sent == ["So for example can you just check"])
        #expect(r.driver.state.phase == .thinking)
    }

    @Test func aWholeSentenceAndATapDoNotWait() async {
        let r = await rig()
        r.chat.gated = true
        r.hear(-61, for: 900)
        r.talk(-20, for: 1500)
        r.hear(-61, for: 1200)
        await r.yields()
        await r.chat.back("Is the light in my room on?")
        #expect(r.chat.sent == ["Is the light in my room on?"])
        let tapped = await rig()
        tapped.chat.gated = true
        tapped.hear(-61, for: 900)
        tapped.talk(-20, for: 1500)
        tapped.driver.sendNow()
        await tapped.yields()
        await tapped.chat.back("So for example can you just check")
        #expect(tapped.chat.sent == ["So for example can you just check"])
    }

    @Test func closingWhileHalfASentenceWaitsSendsNothing() async {
        let r = await rig()
        r.chat.gated = true
        r.hear(-61, for: 900)
        r.talk(-20, for: 1500)
        r.hear(-61, for: 1200)
        await r.yields()
        await r.chat.back("So for example can you just check")
        r.driver.close()
        await r.yields()
        #expect(r.chat.sent.isEmpty)
        #expect(r.driver.state.phase == .off)
    }

    @Test func aCoughAfterHisWordsDoesNotKeepThemBack() async {
        let r = await rig()
        r.chat.gated = true
        r.hear(-61, for: 900)
        r.talk(-20, for: 1500)
        r.hear(-61, for: 1200)
        await r.yields()
        // a cough while they are on their way: they wait for it, and it was nothing
        r.hear(-20, for: 150)
        #expect(r.driver.state.phase == .hearing)
        await r.chat.back("Is the light in my room on?")
        #expect(r.chat.sent.isEmpty)
        r.hear(-61, for: 1300)
        await r.yields()
        #expect(r.chat.sent == ["Is the light in my room on?"])
        #expect(r.chat.transcribed.count == 1)
    }

    @Test func knowsHalfASentence() {
        for half in [
            "Så for eksempel kan du bare sjekke", "Si til Quiff at", "Jeg lurer på om...", "Vent, og",
            "Først det ene,", "Can you check the",
        ] { #expect(voiceUnfinished(half), "\(half)") }
        for whole in ["Er lyset på rommet mitt på?", "Ja", "Okei nice", "Hallo?", "Slå det av.", "Stopp!", "", "Coffee"] {
            #expect(!voiceUnfinished(whole), "\(whole)")
        }
    }

    @Test func aTapWhileHeIsHeardSendsWhatWasHeardNow() async {
        let r = await rig()
        r.hear(-62, for: 900)
        r.talk(-20, for: 1500)
        #expect(r.driver.state.phase == .hearing)
        r.driver.sendNow()
        #expect(r.driver.state.phase == .sending)
        await r.driver.settled()
        #expect(r.chat.sent == ["What is in the backup folder?"])
        // nothing to send while listening
        let listening = await rig()
        listening.driver.sendNow()
        #expect(listening.driver.state.phase == .listening)
    }

    @Test func theTraceSaysWhatTheMicrophoneDidAndTheDetectorsSettings() async {
        let box = TraceBox()
        let r = await rig(traces: box)
        r.hear(-62, for: 900)
        r.talk(-20, for: 2500)
        r.hear(-62, for: 1300)
        await r.driver.settled()
        r.driver.close()
        for _ in 0..<20 { await Task.yield() }
        let ending = box.kind("ending").first ?? [:]
        let more = box.kind("ending_more").first ?? [:]
        #expect(ending["over_floor_db"] == .number(13))
        #expect(more["lead_ms"] == .number(Ending.standard.leadMs))
        #expect(ending.count + more.count == Ending.standard.named.count + 4)
        // about once a second while he talks: the level, the floor, his voice, speech and quiet
        let levels = box.kind("level").filter { $0["speaking"] == .bool(true) }
        #expect(levels.count >= 2)
        let line = levels.first ?? [:]
        for key in ["db", "floor", "voice", "speech_ms", "quiet_ms", "phase"] { #expect(line[key] != nil, "\(key)") }
        // the end says how loud his voice was in the message, not the reset detector's -100
        #expect(box.kind("speech_end").first?["voice"] == .number(-20))
    }

    @Test func interruptingStopsGaryAndTheTurnAndListens() async {
        let r = await rig()
        await r.say()
        r.driver.follow(answer("A long answer. With more"))
        r.speaker.play()
        #expect(r.driver.state.phase == .speaking)
        let hushes = r.speaker.hushes
        r.driver.interrupt()
        await Task.yield()
        #expect(r.speaker.hushes > hushes)
        #expect(r.chat.interrupts == 1)
        #expect(r.driver.state.phase == .listening)
        #expect(r.driver.state.muted)
        // the rest of that answer is not spoken
        let before = r.speaker.said.count
        r.driver.follow(answer("A long answer. With more to say. And more."))
        #expect(r.speaker.said.count == before)
    }

    @Test func anApprovalPausesListeningAndIsNeverAnsweredByVoice() async {
        let r = await rig()
        await r.say()
        r.driver.follow(answer("Deleting it now."))
        r.speaker.play()
        let approval = [
            WireEvent("tool_started", seq: 2, ["id": "t1", "name": "terminal", "summary": "rm -rf build-old"]),
            WireEvent("approval_needed", seq: 3, ["id": "t1", "reason": "deletes files"]),
        ]
        r.driver.follow(answer("Deleting it now.", extra: approval))
        #expect(r.driver.state.phase == .waiting)
        #expect(r.driver.state.note?.kind == .approval)
        // what came before the call is said first (phase 12 on the desktop), then the one line
        #expect(r.speaker.said == ["Deleting it now."])
        r.speaker.play()
        #expect(r.speaker.said.last == VoiceWords.approvalLine)
        // he talks: nothing is heard or sent
        r.hear(-20, for: 1500)
        r.hear(-70, for: 1300)
        await r.driver.settled()
        #expect(r.chat.sent.count == 1)
        #expect(r.driver.state.phase == .waiting)
        // answered on screen: the turn goes on
        var answered = answer("Deleting it now.", extra: approval)
        answered.answerApproval(id: "t1", approved: true)
        r.driver.follow(answered)
        #expect(r.driver.state.phase == .thinking)
    }

    @Test func aTurnThatEndsWhileItsLastWordsAreOnTheirWaySaysThemBeforeItListens() async {
        // voice, third round, cause 2: an approval answered while its one line was still being
        // fetched, and the turn then ended with nothing more to say. The old loop went from
        // thinking straight to listening, which hushed the line (or, on a slower speaker, let it
        // play over an open microphone)
        let r = await rig()
        await r.say()
        r.driver.follow(answer("Deleting it now. "))
        #expect(r.speaker.said == ["Deleting it now."])
        r.speaker.play()
        r.speaker.done()
        #expect(r.driver.state.phase == .thinking)
        let approval = [
            WireEvent("tool_started", seq: 2, ["id": "t1", "name": "terminal", "summary": "rm -rf build-old"]),
            WireEvent("approval_needed", seq: 3, ["id": "t1", "reason": "deletes files"]),
        ]
        r.driver.follow(answer("Deleting it now. ", extra: approval))
        #expect(r.speaker.said.last == VoiceWords.approvalLine)
        var answered = answer("Deleting it now. ", extra: approval)
        answered.answerApproval(id: "t1", approved: true)
        r.driver.follow(answered)
        #expect(r.driver.state.phase == .thinking)
        let hushes = r.speaker.hushes
        answered.running = false
        r.driver.follow(answered)
        #expect(r.driver.state.phase == .speaking)
        #expect(r.driver.state.turnDone)
        #expect(r.speaker.hushes == hushes)
        #expect(r.speaker.said.last == VoiceWords.approvalLine)
        #expect(!r.mic.recording)
        r.speaker.play()
        #expect(r.driver.state.phase == .speaking)
        r.speaker.done()
        #expect(r.driver.state.phase == .listening)
        #expect(r.hears())
    }

    @Test func whatIsSaidBeforeAHandOverIsSpokenAtOnceAndNotTwice() async {
        // the desktop's speakSoFar (phase 12): text followed by a tool call is complete, its last
        // sentence included, and is said while the subagent works, not when the turn is over
        let r = await rig()
        await r.say()
        let handOver = [
            WireEvent("tool_started", seq: 2, ["id": "d1", "name": "delegate", "summary": "1 task: Tidy the folder"])
        ]
        r.driver.follow(answer("I will hand that to a helper.", extra: handOver))
        #expect(r.speaker.said == ["I will hand that to a helper."])
        #expect(r.driver.state.phase == .speaking)
        r.speaker.play()
        r.speaker.done()
        #expect(r.driver.state.phase == .thinking)
        let outcome = handOver + [
            WireEvent("tool_finished", seq: 3, ["id": "d1", "ok": true, "summary": "done"]),
            WireEvent("text_delta", seq: 4, ["text": "The helper is done. The folder is gone."]),
        ]
        r.driver.follow(answer("I will hand that to a helper.", running: false, extra: outcome))
        #expect(r.speaker.said == ["I will hand that to a helper.", "The helper is done. The folder is gone."])
        r.speaker.play()
        r.speaker.done()
        #expect(r.driver.state.phase == .listening)
    }

    @Test func anApprovalLetsWhatWasSaidBeforeItPlayOutThenSaysItsLine() async {
        // phase 12's change on the desktop: the words before the call are not cut off
        let r = await rig()
        await r.say()
        let approval = [
            WireEvent("tool_started", seq: 2, ["id": "t1", "name": "terminal", "summary": "rm -rf build-old"]),
            WireEvent("approval_needed", seq: 3, ["id": "t1", "reason": "deletes files"]),
        ]
        r.driver.follow(answer("I will delete the old builds.", extra: approval))
        #expect(r.driver.state.phase == .waiting)
        #expect(r.speaker.said == ["I will delete the old builds."])
        r.speaker.play()
        r.speaker.done()
        #expect(r.speaker.said == ["I will delete the old builds.", VoiceWords.approvalLine])
        #expect(!r.mic.recording)
    }

    @Test func aShortAnswerIsNeverListenedOverHoweverItsClipComes() async {
        // the desktop's e2e "a short answer": the clip asked for while the answer streams, all at
        // once with the end, or after the end; never listening before the last word is played
        for way in ["streamed", "all at once", "late"] {
            let r = await rig()
            await r.say()
            if way == "streamed" {
                r.driver.follow(answer("Hi there."))
                r.driver.follow(answer("Hi there.", running: false))
            } else {
                r.driver.follow(answer(""))
                r.driver.follow(answer("Hi there.", running: false))
            }
            #expect(r.speaker.said == ["Hi there."], "\(way)")
            #expect(r.driver.state.phase == .speaking, "\(way)")
            #expect(!r.mic.recording, "\(way)")
            if way == "late" { r.hear(-70, for: 700) }
            r.speaker.play()
            #expect(r.driver.state.phase == .speaking, "\(way)")
            r.speaker.done()
            #expect(r.driver.state.phase == .listening, "\(way)")
        }
    }

    @Test func aQuestionIsReadOutAndAnsweredByVoice() async {
        let r = await rig()
        await r.say()
        let asked = [
            WireEvent("clarify_needed", seq: 2, ["id": "q1", "question": "Tea or coffee?", "choices": ["Tea", "Coffee"]])
        ]
        r.driver.follow(answer("", extra: asked))
        #expect(r.speaker.said.last == "Tea or coffee? Tea, or Coffee.")
        r.speaker.play()
        r.speaker.done()
        #expect(r.driver.state.phase == .listening)
        r.chat.heard = "Coffee"
        await r.say()
        #expect(r.chat.answers.count == 1)
        #expect(r.chat.answers.first?.0 == "q1")
        #expect(r.chat.answers.first?.1 == "Coffee")
        #expect(r.chat.sent.count == 1)
    }

    @Test func pushToTalkSendsOnReleaseAndDropsWhenNothingWasSaid() async {
        let r = await rig()
        r.driver.hold()
        #expect(r.driver.state.holding)
        r.hear(-70, for: 600)
        r.driver.release()
        #expect(r.driver.state.phase == .listening)
        #expect(r.chat.sent.isEmpty)
        r.driver.hold()
        r.hear(-20, for: 1200)
        // a long pause does not end a held recording
        r.hear(-70, for: 2000)
        #expect(r.driver.state.phase == .hearing)
        r.driver.release()
        await r.driver.settled()
        #expect(r.chat.sent.count == 1)
    }

    @Test func whatHeMarksByHandGoesAlsoWhenTheNoiseHidesHisVoice() async {
        let r = await rig()
        r.mic.sure = 0.1
        r.driver.hold()
        r.hear(-40, for: 1500)
        #expect(r.driver.state.phase == .hearing)
        r.driver.release()
        await r.driver.settled()
        #expect(r.chat.sent == ["What is in the backup folder?"])
        // a slip of the finger does not
        let slip = await rig()
        slip.mic.sure = 0.1
        slip.driver.hold()
        slip.hear(-40, for: 400)
        slip.driver.release()
        await slip.driver.settled()
        #expect(slip.chat.transcribed.isEmpty)
        #expect(slip.driver.state.phase == .listening)
    }

    @Test func eachFailureIsAStateHeCanRead() async {
        let refused = await rig(micError: VoiceMicError(.micRefused))
        #expect(refused.driver.state.failure == VoiceFailure(kind: .micRefused, message: VoiceWords.micRefused))

        let r = await rig()
        r.chat.hearingError = ApiError(.http, "ElevenLabs did not accept the API key.", status: 409)
        await r.say()
        #expect(r.driver.state.failure == VoiceFailure(kind: .voice, message: "ElevenLabs did not accept the API key."))

        let down = await rig()
        down.chat.hearingError = ApiError(.down, "Gary does not answer at https://gary.test.")
        await down.say()
        #expect(down.driver.state.failure?.kind == .connection)

        let busy = await rig()
        busy.chat.hearingError = ApiError(.http, "Busy.", status: 429)
        await busy.say()
        #expect(busy.driver.state.phase == .listening)
        #expect(busy.driver.state.note == VoiceNote(kind: .hearingFailed, message: "Busy."))

        let blank = await rig()
        blank.chat.heard = "  "
        await blank.say()
        #expect(blank.driver.state.note?.kind == .notUnderstood)
        #expect(blank.chat.sent.isEmpty)

        let refusedSend = await rig()
        refusedSend.chat.accept = false
        await refusedSend.say()
        #expect(refusedSend.driver.state.phase == .listening)
    }

    @Test func theProviderDownMidSentenceKeepsTheTextOnScreenAndListens() async {
        let r = await rig()
        await r.say()
        r.driver.follow(answer("First. Second"))
        r.speaker.play()
        r.speaker.events.onFailed("down")
        #expect(r.driver.state.muted)
        #expect(r.driver.state.note?.kind == .speechFailed)
        r.driver.follow(answer("First. Second. Third.", running: false))
        #expect(r.driver.state.phase == .listening)
    }

    @Test func aPauseLetsTheMicrophoneGoAndGoingOnOpensItAgain() async {
        let r = await rig()
        await r.say()
        r.driver.pause(VoiceWords.background)
        #expect(r.mic.closed)
        #expect(r.driver.state.failure == VoiceFailure(kind: .paused, message: VoiceWords.background))
        r.mic.closed = false
        r.driver.retry()
        await r.driver.settled()
        #expect(r.driver.state.phase == .listening)
        r.driver.close()
        #expect(r.driver.state == .off)
        #expect(r.mic.closed)
    }

    @Test func talkingOverGaryStopsHimWhenSwitchedOn() async {
        let r = await rig(bargeIn: true)
        await r.say()
        r.driver.follow(answer("A long answer. With more"))
        r.speaker.play()
        #expect(r.driver.state.phase == .speaking)
        // his echo: quieter than Gary, for the learning moment and after
        r.speaker.level = -24
        r.hear(-44, for: 1500)
        #expect(r.driver.state.phase == .speaking)
        // he talks over: well above the echo
        r.hear(-12, for: 600)
        #expect(r.driver.state.phase == .hearing)
        #expect(r.driver.state.muted)
        // what he says over Gary is recorded from the moment before it stopped Gary, and sent
        #expect(r.mic.recording)
        r.chat.heard = "Stop, I meant the other folder."
        r.talk(-14, for: 900)
        r.hear(-70, for: 1400)
        await r.driver.settled()
        #expect(r.chat.sent.last == "Stop, I meant the other folder.")
    }

    @Test func talkingOverGaryIsOffByDefault() async {
        let r = await rig()
        await r.say()
        r.driver.follow(answer("A long answer. With more"))
        r.speaker.play()
        r.speaker.level = -24
        r.hear(-12, for: 2000)
        #expect(r.driver.state.phase == .speaking)
    }

    @Test func theSoundDrawnFollowsWhoTalks() async {
        let r = await rig()
        r.mic.level = -20
        #expect(r.driver.sample().level > 0.8)
        await r.say()
        // thinking: the sound dies away
        let fading = r.driver.sample().level
        #expect(r.driver.sample().level < fading)
        r.driver.follow(answer("Hi there. "))
        r.speaker.play()
        #expect(r.driver.sample().level == 0.5)
    }
}

// --- the visualizers -----------------------------------------------------------------------------

@Suite("The voice visualizers")
struct VisualizerTests {
    let ramps = voiceToneRamps(palette(.gary))

    /// Share of cells that changed between two frames.
    func changed(_ a: [UInt8], _ b: [UInt8]) -> Double {
        guard a.count == b.count, !a.isEmpty else { return 1 }
        var n = 0
        for i in stride(from: 0, to: a.count, by: 4) where a[i + 3] != b[i + 3] || a[i] != b[i] { n += 1 }
        return Double(n) / Double(a.count / 4)
    }

    func voice(_ level: Double) -> VoiceSound {
        var bands = [Double](repeating: 0, count: voiceBands)
        for i in 0..<voiceBands { bands[i] = level * max(0, 1 - Double(i) / 30) }
        return VoiceSound(level: level, instant: level, bands: bands)
    }

    func frames(_ kind: VisualizerKind, phase: VoicePhase, moving: Bool, sounds: [VoiceSound]) -> [[UInt8]] {
        var f = VisualizerFrames(kind: kind)
        var out: [[UInt8]] = []
        for sound in sounds {
            f.frame(w: 90, h: 50, dt: 0.1, sound: sound, phase: phase, moving: moving, ramps: ramps, strength: 1)
            out.append(f.pixels)
        }
        return out
    }

    @Test func aQuietRoomIsCalmAndAVoiceMovesIt() {
        for kind in VisualizerKind.allCases {
            let quiet = frames(kind, phase: .listening, moving: true, sounds: Array(repeating: .silence, count: 12))
            let calm = changed(quiet[10], quiet[11])
            let talking = frames(
                kind, phase: .listening, moving: true, sounds: (0..<12).map { voice($0 % 2 == 0 ? 0.9 : 0.3) })
            let moved = changed(talking[10], talking[11])
            #expect(calm < 0.03, "\(kind) quiet changed \(calm)")
            #expect(moved > calm * 3 + 0.01, "\(kind) talking changed \(moved), quiet \(calm)")
        }
    }

    @Test func reducedMotionStandsStillButShowsTheLevel() {
        for kind in VisualizerKind.allCases {
            let still = frames(kind, phase: .speaking, moving: false, sounds: Array(repeating: voice(0.4), count: 4))
            #expect(changed(still[2], still[3]) == 0, "\(kind) moved with motion reduced")
            let loud = frames(kind, phase: .speaking, moving: false, sounds: [voice(0.9)])[0]
            let soft = frames(kind, phase: .speaking, moving: false, sounds: [voice(0.1)])[0]
            #expect(changed(loud, soft) > 0.01, "\(kind) shows no level with motion reduced")
        }
    }

    @Test func listeningThinkingAndSpeakingAreDifferentPictures() {
        for kind in VisualizerKind.allCases {
            let his = frames(kind, phase: .hearing, moving: false, sounds: [voice(0.6)])[0]
            let gary = frames(kind, phase: .speaking, moving: false, sounds: [voice(0.6)])[0]
            let thinking = frames(kind, phase: .thinking, moving: false, sounds: [voice(0.6)])[0]
            #expect(changed(his, gary) > 0.02, "\(kind) his and Gary's look alike")
            #expect(changed(gary, thinking) > 0.02, "\(kind) Gary's and thinking look alike")
        }
    }

    @Test func theToneSaysWhoTalks() {
        var field = VoiceField(w: 60, h: 30)
        var memory = VisualizerMemory()
        drawEmber(&field, VoiceMoment(t: 2, dt: 0, sound: voice(0.7), phase: .speaking, still: true), &memory)
        #expect(field.tone.contains(VoiceTone.accent))
        drawColumns(&field, VoiceMoment(t: 2, dt: 0, sound: voice(0.7), phase: .listening, still: true), &memory)
        let lit = zip(field.value, field.tone).filter { $0.0 > 0 }
        #expect(!lit.isEmpty && lit.allSatisfy { $0.1 == VoiceTone.ink })
        drawEmber(&field, VoiceMoment(t: 2, dt: 0, sound: voice(0.7), phase: .thinking, still: true), &memory)
        #expect(zip(field.value, field.tone).filter { $0.0 > 0 }.allSatisfy { $0.1 == VoiceTone.ember })
    }

    @Test func aFullCellIsAlwaysLitAndADarkOneNever() {
        var field = VoiceField(w: 8, h: 8)
        for i in field.value.indices { field.value[i] = 1 }
        var pixels: [UInt8] = []
        paintVoiceField(field, into: &pixels, ramps: ramps)
        #expect(stride(from: 3, to: pixels.count, by: 4).allSatisfy { pixels[$0] == 255 })
        // the brightest of his tone is the text colour
        let txt = palette(.gary)["txt"]!
        #expect(Int(pixels[0]) == txt.r && Int(pixels[1]) == txt.g && Int(pixels[2]) == txt.b)
        for i in field.value.indices { field.value[i] = 0 }
        paintVoiceField(field, into: &pixels, ramps: ramps)
        #expect(pixels.allSatisfy { $0 == 0 })
        // half lit: some cells of the Bayer matrix, not all
        for i in field.value.indices { field.value[i] = 0.5 }
        paintVoiceField(field, into: &pixels, ramps: ramps)
        let on = stride(from: 3, to: pixels.count, by: 4).filter { pixels[$0] > 0 }.count
        #expect(on > 8 && on < 56)
    }

    @Test func aChangeOfStateCrossfadesAndMotionReducedJumps() {
        var f = VisualizerFrames(kind: .ember)
        f.frame(w: 60, h: 30, dt: 0.03, sound: voice(0.5), phase: .listening, moving: true, ramps: ramps, strength: 1)
        let his = f.pixels
        f.frame(w: 60, h: 30, dt: 0.03, sound: voice(0.5), phase: .speaking, moving: true, ramps: ramps, strength: 1)
        let between = f.pixels
        for _ in 0..<12 {
            f.frame(w: 60, h: 30, dt: 0.03, sound: voice(0.5), phase: .speaking, moving: true, ramps: ramps, strength: 1)
        }
        let gary = f.pixels
        #expect(changed(between, his) > 0 && changed(between, gary) > 0)
        var g = VisualizerFrames(kind: .ember)
        g.frame(w: 60, h: 30, dt: 0, sound: voice(0.5), phase: .listening, moving: false, ramps: ramps, strength: 1)
        g.frame(w: 60, h: 30, dt: 0, sound: voice(0.5), phase: .speaking, moving: false, ramps: ramps, strength: 1)
        var h = VisualizerFrames(kind: .ember)
        h.frame(w: 60, h: 30, dt: 0, sound: voice(0.5), phase: .speaking, moving: false, ramps: ramps, strength: 1)
        #expect(g.pixels == h.pixels)
    }

    @Test func itFitsAnySizeAndTheChoiceIsKept() {
        var f = VisualizerFrames(kind: .trace)
        f.frame(w: 3, h: 2, dt: 0.03, sound: voice(0.5), phase: .listening, moving: true, ramps: ramps, strength: 1)
        #expect(f.field.w == 8 && f.field.h == 8)
        #expect(f.pixels.count == 8 * 8 * 4)
        f.frame(w: 100, h: 40, dt: 0.03, sound: voice(0.5), phase: .listening, moving: true, ramps: ramps, strength: 1)
        #expect(f.pixels.count == 100 * 40 * 4)
        #expect(VisualizerKind.of("columns") == .columns)
        #expect(VisualizerKind.of("nope") == .ember)
        #expect(VisualizerKind.of(nil) == .ember)
        #expect(VisualizerKind.allCases.map(\.label) == ["Ember", "Columns", "Trace"])
        #expect(voiceStrength(glow: 0) == 0.75 && voiceStrength(glow: 1) == 1)
    }

    @Test func aPretendVoiceForPicturesIsAVoice() {
        for time in stride(from: 0.0, to: 6, by: 0.37) {
            let sound = voiceDemoSound(at: time)
            #expect(sound.level == voiceDemoLevel(at: time))
            #expect(sound.bands.count == voiceBands)
            #expect(sound.bands.allSatisfy { $0 >= 0 && $0 <= 1 })
            // the low notes are the loudest
            #expect(sound.bands[0] >= sound.bands[30])
        }
    }

    @Test func theNoiseIsTheDesktopsOwn() {
        // values from apps/desktop/src/lib/visualizers.ts `noise` (Node 24)
        #expect(abs(voiceNoise(1.3, 2.7) - 0.5536946258470785) < 1e-12)
        #expect(abs(voiceNoise(-3.2, 7.9) - 0.39444962368003683) < 1e-12)
        #expect(voiceNoise(0, 0) == 0)
    }
}

// --- the sound's maths ---------------------------------------------------------------------------

@Suite("Voice mode's sound")
struct VoiceSoundTests {
    func tone(_ hz: Double, amplitude: Double, count: Int = 1024, rate: Double = 48000) -> [Float] {
        (0..<count).map { Float(amplitude * sin(2 * Double.pi * hz * Double($0) / rate)) }
    }

    @Test func aLevelInDecibelsBecomesZeroToOne() {
        #expect(voiceLevelOf(-60) == 0)
        #expect(voiceLevelOf(-54) == 0)
        #expect(voiceLevelOf(-34) == 0.5)
        #expect(voiceLevelOf(-14) == 1)
        #expect(voiceLevelOf(0) == 1)
        #expect(abs(SoundReader.db(tone(440, amplitude: 1)) - -3.01) < 0.05)
        #expect(SoundReader.db([]) == -100)
    }

    @Test func theAnalyserFindsATone() {
        var analyser = SpectrumAnalyser()
        let bytes = analyser.byteFrequencies(tone(1500, amplitude: 0.5))
        let loudest = bytes.indices.max { bytes[$0] < bytes[$1] }!
        // 1500 Hz at 48 kHz with 1024 samples: bin 32
        #expect(abs(loudest - 32) <= 1)
        #expect(bytes[loudest] > 200)
        #expect(bytes[300] < 40)
        // silence is the floor
        var quiet = SpectrumAnalyser()
        #expect(quiet.byteFrequencies([Float](repeating: 0, count: 1024)).allSatisfy { $0 == 0 })
    }

    @Test func aVoiceLightsItsBandsAndAQuietRoomNone() {
        var reader = SoundReader(sampleRate: 48000)
        var sound = VoiceSound()
        for _ in 0..<5 { sound = reader.read(tone(300, amplitude: 0.3)) }
        #expect(sound.level > 0.8)
        let loud = sound.bands.indices.max { sound.bands[$0] < sound.bands[$1] }!
        // 300 Hz is about a third of the way up 90 Hz to 7 kHz (log)
        #expect(loud > 8 && loud < 16)
        var room = SoundReader(sampleRate: 48000)
        var hush = VoiceSound()
        for _ in 0..<5 { hush = room.read(tone(300, amplitude: 0.0005)) }
        #expect(hush.level == 0)
        #expect(hush.bands.allSatisfy { $0 == 0 })
        // after the voice, it dies away
        let before = reader.sound.level
        #expect(reader.fade().level < before)
    }

    @Test func theRingKeepsTheNewestSamples() {
        let ring = SampleRing(capacity: 8)
        ring.write([1, 2, 3])
        #expect(ring.newest(5) == [1, 2, 3])
        ring.write([4, 5, 6, 7, 8, 9, 10])
        #expect(ring.newest(4) == [7, 8, 9, 10])
        #expect(ring.newest(100).count == 8)
        #expect(ring.total == 10)
        ring.clear()
        #expect(ring.newest(4).isEmpty)
    }

    @Test func clipsPlayOneAfterAnother() {
        var line = ClipTimeline(rate: 100)
        #expect(line.add(text: "One.", samples: [Float](repeating: 0.5, count: 100), now: 10) == 10)
        // the next starts when the one before ends, not now
        #expect(line.add(text: "Two.", samples: [Float](repeating: -0.5, count: 50), now: 20) == 110)
        #expect(line.begun(now: 5) == ["One."])
        #expect(line.begun(now: 50).isEmpty)
        #expect(line.begun(now: 106) == ["Two."])
        #expect(line.sounding(now: 150))
        #expect(!line.sounding(now: 160))
        let around = line.window(now: 112, count: 4)
        #expect(around == [0.5, 0.5, -0.5, -0.5])
        // after a gap, a new clip starts now
        #expect(line.add(text: "Three.", samples: [0.1], now: 500) == 500)
        line.clear()
        #expect(!line.sounding(now: 0))
    }

    @Test func aClipIsHeardAsLateAsTheOutputLags() {
        // Bluetooth plays a fifth of a second behind the player: the caption, the sound drawn and
        // the end come when it is heard, so listening never starts over its last word
        var line = ClipTimeline(rate: 100)
        line.lag = 20
        line.add(text: "One.", samples: [Float](repeating: 0.5, count: 100), now: 0)
        #expect(line.begun(now: 10).isEmpty)
        #expect(line.begun(now: 16) == ["One."])
        #expect(line.sounding(now: 110))
        #expect(!line.sounding(now: 120))
        #expect(line.window(now: 22, count: 4) == [0, 0, 0.5, 0.5])
    }
}

@Suite("What came just before a message")
struct VoiceLeadTests {
    @Test func keepsAtLeastTheLeadAndNoMoreThanItNeeds() {
        // 600 ms at 48 kHz, from buffers of 1024 frames
        var lead = VoiceLead<Int>(capacity: 28_800)
        for n in 0..<100 { lead.add(n, frames: 1024) }
        #expect(lead.frames >= 28_800)
        #expect(lead.frames - 1024 < 28_800)
        #expect(lead.pieces.last == 99)
        #expect(lead.pieces == Array((100 - lead.pieces.count)..<100))
    }

    @Test func beforeTheLeadIsFullAllOfItIsKept() {
        var lead = VoiceLead<String>(capacity: 1000)
        lead.add("a", frames: 300)
        lead.add("b", frames: 300)
        #expect(lead.pieces == ["a", "b"])
        #expect(lead.frames == 600)
        lead.clear()
        #expect(lead.pieces.isEmpty)
        #expect(lead.frames == 0)
    }

    @Test func noLeadKeepsNothing() {
        var lead = VoiceLead<Int>(capacity: 0)
        lead.add(1, frames: 10)
        lead.add(2, frames: 10)
        #expect(lead.pieces.isEmpty)
        #expect(lead.frames == 0)
    }
}
