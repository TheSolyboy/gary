import Foundation
import GaryKit
import Testing

// The desktop's lib/voiceLoop.test.ts, case by case: the phone and the desktop must not drift.

private func run(_ events: [VoiceEvent]) -> VoiceState {
    events.reduce(VoiceState.off, voiceStep)
}

private let opened: [VoiceEvent] = [.open, .micReady]
/// Open, hear him, send it: a turn is running.
private let asked: [VoiceEvent] = opened + [.speechStart, .speechEnd, .heard("What is in the backup folder?")]

@Suite("The voice loop")
struct VoiceLoopTests {
    @Test func goesRoundListeningHearingSendingThinkingSpeakingListening() {
        var s = run([.open])
        #expect(s.phase == .opening)
        s = voiceStep(s, .micReady)
        #expect(s.phase == .listening)
        #expect(voiceListens(s.phase))
        s = voiceStep(s, .speechStart)
        #expect(s.phase == .hearing)
        s = voiceStep(s, .speechEnd)
        #expect(s.phase == .sending)
        #expect(!voiceListens(s.phase))
        s = voiceStep(s, .heard("  Hello Gary  "))
        #expect(s.phase == .thinking)
        #expect(s.heard == "Hello Gary")
        #expect(s.turnDone == false)
        s = voiceStep(s, .say("Hello."))
        #expect(s.phase == .speaking)
        #expect(s.saying == "Hello.")
        s = voiceStep(s, .say("How can I help?"))
        #expect(s.saying == "How can I help?")
        // everything queued so far was said, but the turn still runs: thinking again
        s = voiceStep(s, .said)
        #expect(s.phase == .thinking)
        s = voiceStep(s, .say("More."))
        s = voiceStep(s, .turnEnded(speaking: false))
        #expect(s.phase == .speaking) // still saying the last of it
        s = voiceStep(s, .said)
        #expect(s.phase == .listening)
        #expect(s.saying == "")
        #expect(s.heard == "Hello Gary")
    }

    @Test func aTurnThatEndsWhileItsLastWordsAreStillOnTheirWaySaysThemBeforeItListens() {
        // voice, third round, cause 2: a short answer's only clip was asked for (or still being
        // fetched) when the turn ended in thinking, and the loop went straight to listening, so
        // the clip then played over an open microphone
        var s = run(asked + [.turnEnded(speaking: true)])
        #expect(s.phase == .speaking)
        #expect(s.turnDone)
        #expect(!voiceListens(s.phase))
        s = voiceStep(s, .say("Hi there."))
        #expect(s.phase == .speaking)
        s = voiceStep(s, .said)
        #expect(s.phase == .listening)
        // the clip failed instead: listening, with the note
        let failed = voiceStep(run(asked + [.turnEnded(speaking: true)]), .speechFailed(""))
        #expect(failed.phase == .listening)
        // muted (he interrupted): nothing more is said, listening at once
        let muted = run(asked + [.interrupt, .turnEnded(speaking: true)])
        #expect(muted.phase == .listening)
    }

    @Test func anAnswerWithNothingToSayGoesStraightBackToListeningWhenTheTurnEnds() {
        let s = run(asked + [.turnEnded(speaking: false)])
        #expect(s.phase == .listening)
    }

    @Test func aShortNoiseIsDroppedAndListeningGoesOn() {
        let s = run(opened + [.speechStart, .speechDropped])
        #expect(s.phase == .listening)
    }

    @Test func speechNotUnderstoodSaysSoAndListensAgain() {
        let s = run(opened + [.speechStart, .speechEnd, .heard("  ")])
        #expect(s.phase == .listening)
        #expect(s.note == VoiceNote(kind: .notUnderstood, message: VoiceWords.notUnderstood))
        // the next words clear the note
        #expect(voiceStep(voiceStep(voiceStep(s, .speechStart), .speechEnd), .heard("Hi")).note == nil)
    }

    @Test func pushToTalkHoldRecordsReleaseSendsOrDropsWhenNothingWasSaid() {
        var s = run(opened + [.hold])
        #expect(s.phase == .hearing)
        #expect(s.holding == true)
        // end of speech does not end a held recording
        #expect(voiceStep(s, .speechEnd).phase == .hearing)
        #expect(voiceStep(s, .speechDropped).phase == .hearing)
        s = voiceStep(s, .release(enough: true))
        #expect(s.phase == .sending)
        #expect(s.holding == false)
        #expect(run(opened + [.hold, .release(enough: false)]).phase == .listening)
        // a release without a hold changes nothing
        #expect(run(opened + [.release(enough: true)]).phase == .listening)
        // holding is only possible with the microphone open
        #expect(run(asked + [.hold]).phase == .thinking)
    }

    @Test func interruptingStopsGaryAtOnceAndListensAndTheRestOfThatAnswerIsNotSpoken() {
        var s = run(asked + [.say("A long answer.")])
        s = voiceStep(s, .interrupt)
        #expect(s.phase == .listening)
        #expect(s.saying == "")
        #expect(s.muted == true)
        #expect(voiceStep(s, .say("More of it.")).phase == .listening)
        // interrupting while thinking also listens
        #expect(run(asked + [.interrupt]).phase == .listening)
        // and does nothing while listening
        #expect(run(opened + [.interrupt]).phase == .listening)
        // the next message is spoken again
        s = voiceStep(voiceStep(voiceStep(s, .speechStart), .speechEnd), .heard("Go on"))
        let spoken = voiceStep(s, .say("Sure."))
        #expect(spoken.phase == .speaking)
        #expect(spoken.muted == false)
    }

    @Test func pausesForAnApprovalSaysOneLineAndGoesOnWhenItIsAnswered() {
        var s = run(asked + [.say("Deleting it now."), .approval])
        #expect(s.phase == .waiting)
        #expect(s.note?.kind == .approval)
        #expect(!voiceListens(s.phase))
        s = voiceStep(s, .say(VoiceWords.approvalLine))
        #expect(s.phase == .waiting)
        #expect(s.saying == VoiceWords.approvalLine)
        // nothing he says is heard while waiting
        #expect(voiceStep(s, .speechStart).phase == .waiting)
        #expect(voiceStep(s, .hold).phase == .waiting)
        s = voiceStep(s, .said)
        #expect(s.phase == .waiting)
        #expect(s.saying == "")
        s = voiceStep(s, .approved)
        #expect(s.phase == .thinking)
        #expect(s.note == nil)
        s = voiceStep(s, .say("Done."))
        #expect(s.phase == .speaking)
    }

    @Test func anApprovalAnsweredAfterTheTurnAlreadyEndedGoesBackToListening() {
        let s = run(asked + [.approval, .turnEnded(speaking: false)])
        #expect(s.phase == .listening)
        #expect(run(asked + [.approval, .say("x"), .turnEnded(speaking: false), .approved]).phase == .listening)
    }

    @Test func aQuestionIsReadOutAndHisNextWordsAnswerIt() {
        var s = run(asked + [.question("q1"), .say("Tea or coffee?")])
        #expect(s.phase == .speaking)
        #expect(s.question == "q1")
        // the turn waits for the answer, so it has not ended, but listening starts
        s = voiceStep(s, .said)
        #expect(s.phase == .listening)
        #expect(voicePhaseLabel(s) == "Listening for your answer")
        s = voiceStep(voiceStep(voiceStep(s, .speechStart), .speechEnd), .heard("Coffee"))
        #expect(s.phase == .thinking)
        #expect(s.question == nil)
        #expect(s.heard == "Coffee")
    }

    @Test func eachFailureIsAStateHeCanRead() {
        // the phone's own: no "insecure" or "unsupported", but "paused"
        for kind in [VoiceFailureKind.micRefused, .noMic, .paused] {
            let s = run([.open, .micFailed(kind, "words")])
            #expect(s.phase == .failed)
            #expect(s.failure == VoiceFailure(kind: kind, message: "words"))
            #expect(voicePhaseLabel(s) == "Voice stopped")
        }
        // the key refused, no credits, voice off: the daemon's 409 words
        let key = run(opened + [
            .speechStart, .speechEnd,
            .hearingFailed(status: 409, message: "ElevenLabs did not accept the API key."),
        ])
        #expect(key.failure == VoiceFailure(kind: .voice, message: "ElevenLabs did not accept the API key."))
        // the daemon could not be reached
        let down = run(opened + [.speechStart, .speechEnd, .hearingFailed(status: nil, message: "Gary does not answer.")])
        #expect(down.failure?.kind == .connection)
        // a provider hiccup: say so and listen again
        let busy = run(opened + [.speechStart, .speechEnd, .hearingFailed(status: 429, message: "Busy.")])
        #expect(busy.phase == .listening)
        #expect(busy.note == VoiceNote(kind: .hearingFailed, message: "Busy."))
        // the connection lost at any point
        let lost = run(asked + [.say("x"), .lost(VoiceWords.lost)])
        #expect(lost.phase == .failed)
        #expect(lost.failure?.kind == .connection)
        #expect(lost.saying == "")
    }

    @Test func theProviderDownMidSentenceSaysNothingMoreTheTextIsOnScreenKeepsListening() {
        var s = run(asked + [.say("First."), .speechFailed("")])
        #expect(s.phase == .thinking)
        #expect(s.muted == true)
        #expect(s.note == VoiceNote(kind: .speechFailed, message: VoiceWords.speechFailed))
        #expect(voiceStep(s, .say("Second.")).phase == .thinking)
        s = voiceStep(s, .turnEnded(speaking: false))
        #expect(s.phase == .listening)
        // after the turn already ended
        #expect(run(asked + [.say("x"), .turnEnded(speaking: false), .speechFailed("down")]).phase == .listening)
    }

    @Test func openingAgainAfterAFailureStartsAfreshAndClosingIsOffFromAnywhere() {
        let failed = run([.open, .micFailed(.noMic, "x")])
        let reopened = voiceStep(failed, .open)
        #expect(reopened.phase == .opening)
        #expect(reopened.failure == nil)
        for events in [opened, asked, asked + [.approval]] {
            #expect(voiceStep(run(events), .close) == VoiceState.off)
        }
        // nothing moves while off
        #expect(run([.micReady, .say("x"), .approval]) == VoiceState.off)
    }

    @Test func eventsThatDoNotBelongToAPhaseChangeNothing() {
        let listening = run(opened)
        for event in [VoiceEvent.speechEnd, .said, .approved, .heard("x")] {
            #expect(voiceStep(listening, event).phase == .listening)
        }
        #expect(voiceStep(run([.open]), .approval).phase == .opening)
        #expect(voiceStep(run(opened), .micReady).phase == .listening)
    }

    @Test func everyEventHasTheDesktopsName() {
        // the trace's `reason` is the event's name as lib/voiceLoop.ts has it
        #expect(VoiceEvent.turnEnded(speaking: true).name == "turn-ended")
        #expect(VoiceEvent.speechStart.name == "speech-start")
        #expect(VoiceEvent.hearingFailed(status: nil, message: "").name == "hearing-failed")
        #expect(VoiceEvent.micReady.name == "mic-ready")
        #expect(VoiceEvent.release(enough: true).name == "release")
    }

    @Test func hasAShortLabelForEveryPhase() {
        #expect(voicePhaseLabel(run(opened + [.hold])) == "Recording while you hold")
        #expect(voicePhaseLabel(run(asked)) == "Thinking")
        #expect(voicePhaseLabel(run(asked + [.say("x")])) == "Speaking")
        #expect(voicePhaseLabel(run(asked + [.approval])) == "Waiting for your approval")
        #expect(voicePhaseLabel(VoiceState.off) == "")
    }
}

/// Voice round four, from the phone's trace: the microphone stays open while a clip is turned into
/// text. The desktop's lib/voiceLoop.test.ts has the same cases.
@Suite("Hearing him while a clip is on its way")
struct VoiceLoopHearingOnTests {
    @Test func theTraceAFaintSoundIsSentHeStartsMeanwhileItsEmptyTextCostsNothing() {
        var s = run(opened + [.speechStart, .speechEnd])
        #expect(s.phase == .sending)
        #expect(s.clips == 1)
        // 14497: he is talking while the faint sound is on its way
        s = voiceStep(s, .speechStart)
        #expect(s.phase == .hearing)
        // the faint sound had no words: nothing is said about it, he is still heard
        s = voiceStep(s, .heard(""))
        #expect(s.phase == .hearing)
        #expect(s.clips == 0)
        #expect(s.held == "")
        #expect(s.note == nil)
        s = voiceStep(s, .speechEnd)
        #expect(s.phase == .sending)
        #expect(s.clips == 1)
        s = voiceStep(s, .heard("What is the weather in Haugesund right now?"))
        #expect(s.phase == .thinking)
        #expect(s.heard == "What is the weather in Haugesund right now?")
        #expect(s.clips == 0)
        #expect(s.held == "")
    }

    @Test func aSentenceThatStartsWhileTheOneBeforeIsBeingSentGoesWithItAsOneMessage() {
        var s = run(opened + [.speechStart, .speechEnd, .speechStart])
        s = voiceStep(s, .heard("Wake me at half past six"))
        // he is still talking: the first part waits for the rest
        #expect(s.phase == .hearing)
        #expect(s.held == "Wake me at half past six")
        s = voiceStep(s, .speechEnd)
        s = voiceStep(s, .heard("tomorrow."))
        #expect(s.phase == .thinking)
        #expect(s.heard == "Wake me at half past six tomorrow.")
    }

    @Test func twoClipsOnTheirWayAtOnceTheMessageGoesWhenTheLastIsBack() {
        var s = run(opened + [.speechStart, .speechEnd, .speechStart, .speechEnd])
        #expect(s.phase == .sending)
        #expect(s.clips == 2)
        s = voiceStep(s, .heard("Turn the light"))
        #expect(s.phase == .sending)
        #expect(s.clips == 1)
        #expect(s.held == "Turn the light")
        s = voiceStep(s, .heard("up."))
        #expect(s.phase == .thinking)
        #expect(s.heard == "Turn the light up.")
    }

    @Test func aClipWithNoWordsAndNothingAfterItSaysSoAndListens() {
        let s = run(opened + [.speechStart, .speechEnd, .heard("")])
        #expect(s.phase == .listening)
        #expect(s.note?.kind == .notUnderstood)
    }

    @Test func aCoughWhileAClipIsOnItsWayIsDroppedAndTheClipStillGoes() {
        var s = run(opened + [.speechStart, .speechEnd, .speechStart, .speechDropped])
        #expect(s.phase == .sending)
        #expect(s.clips == 1)
        s = voiceStep(s, .heard("Hello?"))
        #expect(s.phase == .thinking)
        #expect(s.heard == "Hello?")
    }

    @Test func aTapWhileHearingSendsWhatWasHeardSoFar() {
        let s = run(opened + [.speechStart, .sendNow])
        #expect(s.phase == .sending)
        #expect(s.clips == 1)
        // not while holding (letting go sends), and not when nobody talks
        #expect(run(opened + [.sendNow]).phase == .listening)
        let held = run(opened + [.hold, .sendNow])
        #expect(held.phase == .hearing)
        #expect(held.holding)
    }

    @Test func pushToTalkWorksWhileAClipIsOnItsWay() {
        var s = run(opened + [.speechStart, .speechEnd, .hold])
        #expect(s.phase == .hearing)
        #expect(s.holding)
        #expect(s.clips == 1)
        s = voiceStep(s, .release(enough: false))
        #expect(s.phase == .sending)
        #expect(s.clips == 1)
    }

    @Test func aClipThatCouldNotBeHeardWhileHeTalksOnANoteAndWhatHeSaysOnIsHeard() {
        var s = run(opened + [.speechStart, .speechEnd, .speechStart])
        s = voiceStep(s, .hearingFailed(status: 502, message: "ElevenLabs is down."))
        #expect(s.phase == .hearing)
        #expect(s.clips == 0)
        #expect(s.note?.kind == .hearingFailed)
        // voice switched off meanwhile stops voice mode whatever
        s = run(opened + [.speechStart, .speechEnd, .speechStart])
        s = voiceStep(s, .hearingFailed(status: 409, message: "Voice is off."))
        #expect(s.phase == .failed)
        #expect(s.clips == 0)
    }

    @Test func theMicrophoneIsHeardInSendingTooAndNowhereElseButListeningAndHearing() {
        for phase: VoicePhase in [.listening, .hearing, .sending] { #expect(voiceHears(phase)) }
        for phase: VoicePhase in [.off, .opening, .thinking, .speaking, .waiting, .failed] { #expect(!voiceHears(phase)) }
    }
}
