import Foundation
import GaryKit
import Testing

// The same cases as the desktop's voiceSpeech.test.ts: the iPhone and the desktop must not drift.

/// The first `count` UTF-16 units of `text` (JavaScript's `slice(0, count)`).
private func prefix(_ text: String, _ count: Int) -> String {
    let ns = text as NSString
    return ns.substring(to: min(count, ns.length))
}

/// Everything spoken for `text` when it arrives `size` characters at a time, as it streams.
private func streamed(_ text: String, size: Int = 3) -> [String] {
    let sentences = Sentences()
    var out: [String] = []
    let length = text.utf16.count
    var i = size
    while i < length + size {
        out += sentences.push(prefix(text, i))
        i += size
    }
    out += sentences.end(text)
    return out
}

/// Everything spoken when the whole answer is there at once.
private func whole(_ text: String) -> [String] {
    let sentences = Sentences()
    return sentences.push(text) + sentences.end(text)
}

/// Runs of white space as one space.
private func squashed(_ text: String) -> String {
    text.replacingOccurrences(of: "\\s+", with: " ", options: .regularExpression)
}

@Suite("Splitting an answer into sentences as it streams")
struct VoiceSentencesTests {
    @Test func handsOutEachSentenceAsSoonAsItIsComplete() {
        let s = Sentences()
        #expect(s.push("Hello there") == [])
        #expect(s.push("Hello there. How") == ["Hello there."])
        #expect(s.push("Hello there. How are you? I am") == ["How are you?"])
        #expect(s.end("Hello there. How are you? I am fine") == ["I am fine"])
    }

    @Test func givesTheSameSentencesWhateverSizeThePiecesComeIn() {
        let text =
            "The folder holds three things! Most of it is photos, about 4.1 GB. Then there is version 3.5 of the app, e.g. the old build. Mr. Smith said so... Right?"
        let expected = [
            "The folder holds three things!",
            "Most of it is photos, about 4.1 GB.",
            "Then there is version 3.5 of the app, e.g. the old build.",
            "Mr. Smith said so...",
            "Right?",
        ]
        for size in [1, 2, 3, 7, 50, 1000] {
            #expect(streamed(text, size: size) == expected)
        }
    }

    @Test func doesNotSplitNumbersAbbreviationsOrInitials() {
        #expect(whole("It costs 3.50 kr. now") == ["It costs 3.50 kr. now"])
        #expect(whole("Use i.e. this one. Done.") == ["Use i.e. this one.", "Done."])
        #expect(whole("Ask J. R. Tolkien about it. Then go.") == ["Ask J. R. Tolkien about it.", "Then go."])
        #expect(whole("Apples, pears etc. Then more.") == ["Apples, pears etc.", "Then more."])
        #expect(whole("Version 2.0.1 is out. Good.") == ["Version 2.0.1 is out.", "Good."])
        #expect(whole("Det er bl.a. sant. Ja.") == ["Det er bl.a. sant.", "Ja."])
    }

    @Test func waitsForTheCharacterAfterAFullStopBeforeDeciding() {
        let s = Sentences()
        #expect(s.push("Version 3.") == [])
        #expect(s.push("Version 3.5 is here. ") == ["Version 3.5 is here."])
    }

    @Test func keepsClosingQuotesAndBracketsWithTheirSentence() {
        #expect(
            whole("He said \"stop.\" Then left. (Really.) Yes.")
                == ["He said \"stop.\"", "Then left.", "(Really.)", "Yes."])
    }

    @Test func saysACodeBlockIsOnScreenInsteadOfReadingItOnceAndOnlyWhenItHasEnded() {
        let text =
            "Run this:\n\n```bash\ndu -sh /srv/backup/*\necho done.\n```\n\nThat prints the sizes. Also:\n```\nls\n```\nDone."
        #expect(streamed(text, size: 4) == ["Run this:", OnScreen.code, "That prints the sizes.", "Also:", "Done."])
        let s = Sentences()
        #expect(s.push("Look:\n\n```py\nprint('a. b. c. ')") == ["Look:"])
        #expect(s.push("Look:\n\n```py\nprint('a. b. c. ')\n```\n") == [OnScreen.code])
    }

    @Test func aCodeBlockThatNeverClosesIsSaidAtTheEnd() {
        #expect(whole("Here:\n```\nrm -rf x. y. z.") == ["Here:", OnScreen.code])
    }

    @Test func saysATableIsOnScreenOnce() {
        let text =
            "Sizes:\n\n| Folder | Size |\n|---|---|\n| photos | 4.1 GB |\n| notes | 96 MB |\n\nThe photos are most of it."
        #expect(streamed(text, size: 5) == ["Sizes:", OnScreen.table, "The photos are most of it."])
        #expect(whole("| a |\n|---|\n| 1 |") == [OnScreen.table])
    }

    @Test func readsListItemsOneByOneWithoutTheirMarkersWithAPauseAfterEach() {
        let text =
            "Three things:\n\n- photos, 4.1 GB\n- build-old, 812 MB\n1. **notes**, 96 MB\n2) [x] done\n\nShall I delete it?"
        #expect(
            streamed(text, size: 2) == [
                "Three things:",
                "photos, 4.1 GB.",
                "build-old, 812 MB.",
                "notes, 96 MB.",
                "done.",
                "Shall I delete it?",
            ])
    }

    @Test func readsAHeadingAsWords() {
        #expect(whole("## The plan\nWe go at nine.") == ["The plan.", "We go at nine."])
    }

    @Test func endsASentenceAtABlankLineEvenWithoutAFullStop() {
        #expect(whole("First part\n\nSecond part") == ["First part", "Second part"])
    }

    @Test func cutsASentenceThatNeverEndsSoSpeechCanStart() {
        let long = String(repeating: "word, ", count: 80) + "and so on"
        let s = Sentences()
        let first = s.push(long)
        #expect(first.count > 0)
        #expect((first.first?.utf16.count ?? .max) <= longestSentence)
        let all = (first + s.end(long)).joined(separator: " ")
        #expect(squashed(all) == squashed(long).trimmingCharacters(in: .whitespaces))
        // without commas it cuts at a space
        let words = String(repeating: "a", count: 10) + String(repeating: " bb", count: 150)
        let cut = sentenceEnd(words)
        #expect(cut != nil)
        if let cut {
            #expect(cut <= longestSentence)
            #expect(Array(words.utf16)[cut - 1] == UInt16(UInt8(ascii: " ")))
        }
    }

    @Test func aCutThroughAnEmojiKeepsJavaScriptsOffsets() {
        // no comma and no space: cut at the longest, between an emoji's two UTF-16 halves.
        // JavaScript keeps the lone half; here it is U+FFFD, the same length (Swift only)
        let text = String(repeating: "x", count: 279) + "🎉🎉"
        #expect(sentenceEnd(text) == longestSentence)
        let s = Sentences()
        #expect(s.push(text) == [String(repeating: "x", count: 279) + "\u{FFFD}"])
        #expect(s.end(text) == [])
    }

    @Test func startsOverWhenTheAnswerIsReplacedByAShorterOne() {
        let s = Sentences()
        #expect(s.push("One. Two. ") == ["One.", "Two."])
        #expect(s.push("Three. ") == ["Three."])
    }

    @Test func speaksNothingForAnAnswerThatIsOnlyCode() {
        #expect(whole("```\nls\n```") == [OnScreen.code])
        #expect(whole("") == [])
        #expect(whole("   \n\n ") == [])
    }
}

@Suite("What is left out of speech")
struct VoiceSpeakableTests {
    @Test func dropsMarkdownSymbolsButKeepsTheWords() {
        #expect(
            speakable("**Bold** and *italic* and __this__ and `build-old` and ~~gone~~")
                == "Bold and italic and this and build-old and gone")
        #expect(speakable("> a quote") == "a quote")
        #expect(speakable("snake_case_name stays") == "snake_case_name stays")
        #expect(speakable("2 * 3 = 6") == "2 3 = 6")
    }

    @Test func keepsALinksWordsAndDropsItsAddress() {
        #expect(speakable("See [the docs](https://example.com/a_(b)) now.") == "See the docs now.")
        #expect(speakable("Read https://example.com/x?y=1 today.") == "Read today.")
        #expect(speakable("Go to <https://example.com>.") == "Go to .")
        #expect(speakable("https://example.com") == "")
        #expect(speakable("![a picture](https://x/y.png)") == "")
    }

    @Test func dropsEmojiAndHTML() {
        #expect(speakable("Done 🎉✅ <b>now</b>") == "Done now")
        #expect(speakable("👍") == "")
    }

    @Test func speaksOnlyTheTextOfTheAnswerAfterTheNewestMessage() {
        let items: [Item] = [
            .user(key: "a", text: "old", attachments: []),
            .text(key: "b", text: "Old answer."),
            .user(key: "c", text: "new", attachments: []),
            .text(key: "d", text: "Looking."),
            .tools(key: "t", rows: []),
            .text(key: "e", text: "Found it."),
        ]
        #expect(answerSoFar(items) == "Looking.\n\nFound it.")
        #expect(answerSoFar([.user(key: "x", text: "x", attachments: [])]) == "")
    }
}

@Suite("The text before a tool call is complete")
struct VoiceTextClosedTests {
    let text = Item.text(key: "t", text: "I will hand that to a helper.")
    let tools = Item.tools(key: "k", rows: [])
    let user = Item.user(key: "u", text: "x", attachments: [])

    @Test func isClosedWhenAToolCallAQuestionOrTheLikeCameAfterTheText() {
        #expect(textClosed([user, text, tools]))
        #expect(textClosed([user, text, .notice(key: "n", tone: .muted, text: "x")]))
        #expect(textClosed([user, .recall(key: "r", ms: 1, results: 1, outcome: "ok"), text, tools, tools]))
    }

    @Test func isOpenWhileTheTextIsTheLastThingOrThereIsNone() {
        #expect(!textClosed([user, text]))
        #expect(!textClosed([user, text, tools, text]))
        #expect(!textClosed([user, tools]))
        #expect(!textClosed([user]))
        #expect(!textClosed([]))
    }

    @Test func onlyLooksAtTheNewestMessagesTurn() {
        #expect(!textClosed([text, tools, user, text]))
        #expect(!textClosed([text, user, tools]))
    }

    @Test func letsTheLastSentenceOutPushedWhileOpenItWaitsEndedItIsSaid() {
        let sentences = Sentences()
        #expect(sentences.push("I will hand that to a helper.") == [])
        let ended = Sentences()
        #expect(ended.end("I will hand that to a helper.") == ["I will hand that to a helper."])
        // and what follows later (the outcome) is new text, not said twice
        let again = Sentences()
        #expect(again.end("I will hand that to a helper.") == ["I will hand that to a helper."])
        #expect(
            again.push("I will hand that to a helper.\n\nThe helper is done. The folder is gone.")
                == ["The helper is done."])
    }
}

@Suite("Pieces per request, and a question said aloud")
struct VoiceChunkTests {
    @Test func sendsTheFirstPieceAloneThenWhatHasPiledUpTogether() {
        #expect(nextChunk([], first: true) == nil)
        let one = nextChunk(["One.", "Two."], first: true)
        #expect(one?.text == "One.")
        #expect(one?.used == 1)
        let three = nextChunk(["One.", "Two.", "Three."], first: false)
        #expect(three?.text == "One. Two. Three.")
        #expect(three?.used == 3)
        let big = nextChunk([String(repeating: "a", count: 300), String(repeating: "b", count: 150)], first: false)
        #expect(big?.text == String(repeating: "a", count: 300))
        #expect(big?.used == 1)
    }

    @Test func aQuestionIsSaidWithItsChoices() {
        #expect(questionLine("Tea or coffee?", choices: ["Tea", "Coffee"]) == "Tea or coffee? Tea, or Coffee.")
        #expect(
            questionLine("Which **size**?", choices: ["Small", "`medium`", "Large"])
                == "Which size? Small, medium, or Large.")
        // one choice is said after the question, with no "or"
        #expect(questionLine("Delete it?", choices: ["Yes"]) == "Delete it? Yes")
        // no choices: only the question; a choice with nothing to say is left out
        #expect(questionLine("What *now*?", choices: []) == "What now?")
        #expect(questionLine("Go on?", choices: ["👍", "Stop"]) == "Go on? Stop")
        #expect(questionLine("", choices: ["Yes"]) == "Yes")
    }
}
