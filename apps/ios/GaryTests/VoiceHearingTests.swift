import Foundation
import GaryKit
import Testing

// The desktop's lib/voiceHearing.test.ts, case by case: the phone and the desktop must not drift.

@Suite("How Gary hears you (Settings > Voice, API 31)")
struct VoiceHearingTests {
    @Test func readsKeyTermsAsHeTypesThemCommasOrLinesTrimmedEachOnce() {
        #expect(voiceKeyTerms(" Haugesund,  Karmøy   bru \nPip, haugesund,, ") == ["Haugesund", "Karmøy bru", "Pip"])
        #expect(voiceKeyTerms("") == [])
        #expect(voiceKeyTermsText(["Haugesund", "Karmøy bru"]) == "Haugesund, Karmøy bru")
        #expect(voiceKeyTerms(voiceKeyTermsText(["Haugesund", "Karmøy bru"])) == ["Haugesund", "Karmøy bru"])
    }

    @Test func saysWhatGarySendsByItselfAndWhatKeyTermsCost() {
        #expect(voiceKeyTermsHint(["Gary", "Merlin"]).contains("Gary also sends Gary, Merlin by itself."))
        #expect(!voiceKeyTermsHint([]).contains("also sends"))
        #expect(voiceKeyTermsHint([]).contains("20% more"))
    }

    @Test func namesTheSpeechToTextModelsAndSaysWhyScribeV2IsTheDefault() {
        #expect(voiceHearingModelName("scribe_v2") == "Scribe v2")
        #expect(voiceHearingModelName("my_model") == "my_model")
        #expect(voiceHearingModelHint("scribe_v2").hasPrefix("The default"))
        #expect(voiceHearingModelHint("scribe_v3").contains("newest"))
        #expect(voiceHearingModelHint("other") == "A model set in Gary's config.")
    }

    @Test func saysPlainlyWhatKeepingRecordingsDoes() {
        #expect(voiceKeepClipsHint.contains("last 20"))
        #expect(voiceKeepClipsHint.contains("nowhere else"))
        #expect(voiceKeepClipsHint.contains("deletes them"))
        for text in [voiceKeepClipsHint, voiceKeyTermsHint(["Gary"]), voiceHearingModelHint("scribe_v2")] {
            #expect(!text.contains("\u{2014}"))
        }
    }

    @Test func theFourthRoundIsAPI31AndReadsItsSettings() throws {
        #expect(hasVoiceFour(31))
        #expect(!hasVoiceFour(30))
        #expect(!hasVoiceFour(nil))
        let json = #"{"enabled": true, "ready": true, "stt_model": "scribe_v2", "key_terms": ["Haugesund"], "keep_clips": false, "stt_models": ["scribe_v2", "scribe_v3"], "auto_terms": ["Gary"]}"#
        let settings = try JSONDecoder().decode(VoiceSettings.self, from: Data(json.utf8))
        #expect(settings.keyTerms == ["Haugesund"])
        #expect(settings.keepClips == false)
        #expect(settings.sttModels == ["scribe_v2", "scribe_v3"])
        #expect(settings.autoTerms == ["Gary"])
        // an older Gary has none of them
        let old = try JSONDecoder().decode(VoiceSettings.self, from: Data(#"{"enabled": true}"#.utf8))
        #expect(old.keyTerms.isEmpty && old.keepClips == nil && old.sttModels.isEmpty && old.autoTerms.isEmpty)
    }
}
