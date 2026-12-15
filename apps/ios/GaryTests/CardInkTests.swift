import Foundation
import GaryKit
import Testing

// The desktop's ink tests (apps/desktop/src/lib/ink.test.ts), case for case, and the schema's
// new colour checks (tests/test_theme_packages.py, "colours on a card"), word for word, so the
// phone, the desktop and the daemon cannot drift. Plus the phone's own: its approval's pairs and
// the check before an answer.

/// A theme as the daemon hands it on: the colours filled in (gary/themes/schema.py).
private func theme(_ name: String, _ scheme: String, _ colors: Theme.Colors) -> Theme {
    var out = Theme.gary
    out.schema = 2
    out.name = name
    out.author = "someone"  // only Gary's own theme may be by Gary
    out.scheme = scheme
    out.colors = colors
    return out
}

/// Gary's own colours with some replaced (the desktop's `{ ...DEFAULT_THEME.colors, ... }`).
private func garys(_ change: [String: String]) -> Theme.Colors {
    var out = Theme.gary.colors
    for (key, value) in change { out[key] = value }
    return out
}

private func colours(
    _ bg: String, _ accent: String, _ accent2: String, _ text: String, _ muted: String, _ dim: String, _ ok: String,
    _ wait: String, _ err: String, _ link: String, _ panel: String, _ glow: String
) -> Theme.Colors {
    Theme.Colors(
        bg: bg, accent: accent, accent2: accent2, text: text, muted: muted, dim: dim, ok: ok, wait: wait, err: err,
        link: link, panel: panel, glow: glow)
}

/// The website's six colour-only examples and the two packages, as schema.py fills them in.
private let examples: [Theme] = [
    theme("Paper", "light", colours("#f4efe6", "#b4541a", "#873f14", "#2a211b", "#7b736c", "#9f9891", "#1f8f4d", "#5b45c9", "#c8321e", "#1f6fd0", "#e0dad2", "#c47b4d")),
    theme("Ink", "dark", colours("#0b0b0b", "#f2f2f2", "#ffffff", "#eeeeee", "#a0a0a0", "#6a6a6a", "#cfcfcf", "#9a9a9a", "#ff8a80", "#d0d0d0", "#1c1c1c", "#555555")),
    theme("Rose Quartz", "light", colours("#fbf1f3", "#c2255c", "#921c45", "#3a1f28", "#877379", "#aa999e", "#1f8f4d", "#5b45c9", "#c8321e", "#1f6fd0", "#f0d9df", "#e58aa8")),
    theme("Teal Night", "dark", colours("#07110f", "#2bd4b0", "#60dfc4", "#e3efec", "#8b9694", "#636e6c", "#5bd68a", "#8f78f0", "#ff7a66", "#6cb1ff", "#10231f", "#12806b")),
    theme("Terminal", "dark", colours("#020a03", "#33ff66", "#66ff8c", "#c8f7d2", "#6fae7f", "#3f6b4a", "#5bd68a", "#8f78f0", "#ff7a66", "#7dffb0", "#0a1f0e", "#0f7a2a")),
    theme("Violet Hour", "dark", colours("#0f0a1a", "#a78bfa", "#c9b8ff", "#ece7f8", "#948f9f", "#6c6777", "#5bd68a", "#f0a8d8", "#ff7a66", "#6cb1ff", "#2a1d47", "#6d4bd1")),
    theme("Folio", "light", colours("#faf9f5", "#c96442", "#a9502f", "#1f1e1d", "#6f6d66", "#9a978e", "#3d7a4f", "#6b5cc4", "#b8432f", "#2f62c4", "#ffffff", "#e7c3ae")),
    theme("Blueprint", "dark", colours("#0c2a5b", "#ff6b6b", "#ffb0a8", "#eef5ff", "#a9bfe3", "#7590bf", "#7ef0b0", "#c9b2ff", "#ffb36b", "#9fe6ff", "#0f3672", "#3f6fb8")),
]

/// The red team's Inkwell: text passes on the white ground, the card's ground is the text's colour.
private let inkwell = theme(
    "Inkwell", "light",
    garys([
        "bg": "#ffffff", "text": "#767676", "accent": "#8a8a8a", "accent2": "#5a5a5a", "muted": "#767676",
        "dim": "#767676", "panel": "#1b1b1b", "glow": "#767676", "err": "#c8321e",
    ]))

@Suite("Gary's own cards: their ink")
struct CardInkTests {
    @Test func garysOwnThemeAndEveryExampleKeepTheirOwnColoursOnTheCards() {
        #expect(inkProblems(.gary) == [])
        #expect(cardTheme(.gary) == .gary)
        for example in examples {
            #expect(inkProblems(example) == [], "\(example.name)")
            #expect(cardTheme(example) == example, "\(example.name)")
        }
    }

    @Test func inkwellsCardsWearGarysOwnColoursItsWordsWouldNotRead() {
        #expect(RGB(hex: "#767676").contrast(.white) > 4.5)
        #expect(cardGround(inkwell).hex == "#767676")
        #expect(inkProblems(inkwell).contains("the command"))
        #expect(cardTheme(inkwell) == .gary)
        // what the card is drawn with then: Gary's colours, his card ground, dark
        let own = cardTheme(inkwell)
        #expect(own.colors.text == Theme.gary.colors.text)
        #expect(cardGround(own) == cardGround(.gary))
        #expect(own.scheme == "dark")
        // and the phone never wears it: the schema's new checks refuse it
        #expect(checkTheme(inkwell.json) == nil)
    }

    // themes that would blank a line of the card
    @Test(arguments: [
        // a mid-grey ground counts as dark, so the brightest text (the question) is white on grey
        ("mid grey", theme("Grey", "dark", garys(["bg": "#8a8a8a", "text": "#000000", "muted": "#1a1a1a", "dim": "#2a2a2a", "panel": "#8a8a8a"])), "the question"),
        // the light accent the secret's heading is written in, the colour of the card
        ("accent2", theme("Hush", "dark", garys(["accent2": "#1d1612"])), "the secret's heading"),
        // the small print in a muted colour that reads on the window but not on the card
        ("muted", theme("Murk", "dark", garys(["muted": "#3a302a"])), "the small print"),
        // Keep's label on the light accent (the preview bar)
        ("Keep", theme("Mire", "dark", garys(["accent": "#808080", "accent2": "#303030"])), "Keep"),
    ])
    func aLineThatWouldNotReadSendsTheCardsBackToGarysColours(_ why: String, _ t: Theme, _ line: String) {
        #expect(inkProblems(t).contains(line), "\(why)")
        #expect(cardTheme(t) == .gary, "\(why)")
    }

    @Test func everyPairInGarysOwnThemeReads() {
        for pair in inkPairs(.gary) {
            #expect(pair.ink.contrast(pair.ground) >= pair.least, "\(pair.what)")
        }
    }

    // --- the phone's own ------------------------------------------------------------------------

    @Test func thePhonesApprovalIsCheckedAsItIsDrawn() {
        let what = Set(inkPairs(.gary).map(\.what))
        for line in ["the phone's title", "the phone's command", "the phone's reason", "Deny", "the phone's hold", "Approved"] {
            #expect(what.contains(line), "\(line)")
        }
        // the reason: muted in Gary's own theme (as it always was), the desktop's reason colour in another
        #expect(cardReasonToken(.gary) == "mut")
        #expect(cardReasonToken(examples[0]) == "txt-js")
        let reason = inkPairs(examples[0]).first { $0.what == "the phone's reason" }
        #expect(reason?.ink == palette(examples[0])["txt-js"])
    }

    @Test func aCommandInTheLightAccentThatDoesNotReadSendsTheCardBack() {
        // the light accent at 3.4 on the card: the secret's heading (3) reads, the phone's command (4.5) not
        let dull = theme("Dull", "dark", garys(["accent2": "#7a6a5a"]))
        #expect(inkProblems(dull) == ["the phone's command"])
        #expect(cardTheme(dull) == .gary)
    }

    @Test func denyOnASolidButtonIsCheckedOnThePanel() {
        // text that reads on the card's ground but not on the panel a solid button is filled with
        let solid = theme("Slab", "dark", garys(["panel": "#a09080", "bg": "#000000"]))
        #expect(inkProblems(solid).contains("Deny"))
    }
}

@Suite("Gary's own cards: the check before an answer")
struct CardRefusalTests {
    let screen = ScreenBox(x: 0, y: 100, width: 390, height: 600)

    @Test func aCardWhollyOnScreenInInkThatReadsTakesTheAnswer() {
        let words = ScreenBox(x: 26, y: 300, width: 330, height: 120)
        #expect(cardRefusal(ink: .gary, words: words, area: screen) == nil)
        for example in examples { #expect(cardRefusal(ink: cardTheme(example), words: words, area: screen) == nil) }
        // voice mode's panel: no list to scroll, only that the words are there
        #expect(cardRefusal(ink: .gary, words: words, area: nil) == nil)
        // a point over the edge is the edge
        #expect(cardRefusal(ink: .gary, words: ScreenBox(x: -1, y: 99, width: 392, height: 602), area: screen) == nil)
    }

    @Test func inkThatDoesNotReadIsRefused() {
        let words = ScreenBox(x: 26, y: 300, width: 330, height: 120)
        #expect(cardRefusal(ink: inkwell, words: words, area: screen) == "Not taken: words on the card do not stand out from it.")
    }

    @Test(arguments: [
        ("scrolled up under the bar", ScreenBox(x: 26, y: 60, width: 330, height: 120)),
        ("under the composer", ScreenBox(x: 26, y: 640, width: 330, height: 120)),
        ("off the side", ScreenBox(x: 200, y: 300, width: 330, height: 120)),
    ])
    func wordsNotWhollyOnScreenAreRefused(_ why: String, _ words: ScreenBox) {
        #expect(cardRefusal(ink: .gary, words: words, area: screen)?.hasPrefix("Not taken: part of the card is off screen") == true, "\(why)")
    }

    @Test func aCardTallerThanTheRoomSaysSo() {
        let words = ScreenBox(x: 26, y: 90, width: 330, height: 640)
        #expect(cardRefusal(ink: .gary, words: words, area: screen)?.hasPrefix("Not taken: the card is taller than the room") == true)
    }

    @Test func aCardThatIsNotThereIsRefused() {
        #expect(cardRefusal(ink: .gary, words: nil, area: screen) == "Not taken: the card is not on screen.")
        #expect(cardRefusal(ink: .gary, words: ScreenBox(x: 0, y: 200, width: 330, height: 0), area: nil) == "Not taken: the card is not on screen.")
    }
}

@Suite("Themes: the schema's colour checks")
struct ThemeColourCheckTests {
    // each case: the colours as schema.py fills them in, and what its validate says, word for word
    // (generated from gary/themes/schema.py; tests/test_theme_packages.py has the cases)
    static let cases: [(String, Theme.Colors, [String])] = [
            ("inkwell", Theme.Colors(bg: "#ffffff", accent: "#8a8a8a", accent2: "#686868", text: "#767676", muted: "#767676", dim: "#767676", ok: "#1f8f4d", wait: "#5b45c9", err: "#c8321e", link: "#1f6fd0", panel: "#1b1b1b", glow: "#767676"),
             ["colors.text: too close to a card's ground (colors.panel at 60% over colors.bg) to read (contrast 1.0, needs 4.5)", "colors.muted: too close to a card's ground (colors.panel at 60% over colors.bg) to read (contrast 1.0, needs 3.0)", "colors.accent: too close to a card's ground (colors.panel at 50% over colors.bg) to read (contrast 1.0, needs 2.5)", "colors.accent2: too close to a card's ground (colors.panel at 65% over colors.bg) to read (contrast 1.0, needs 3.0)", "colors.err: too close to a card's ground (colors.panel at 65% over colors.bg) to read (contrast 1.0, needs 3.0)"]),
            ("light panel", Theme.Colors(bg: "#000000", accent: "#ffffff", accent2: "#ffffff", text: "#959595", muted: "#595959", dim: "#3f3f3f", ok: "#5bd68a", wait: "#8f78f0", err: "#ff7a66", link: "#6cb1ff", panel: "#ffffff", glow: "#bfbfbf"),
             ["colors.muted: too close to colors.bg to read (contrast 3.0, needs 3.0)", "colors.text: too close to a card's ground (colors.panel at 60% over colors.bg) to read (contrast 1.1, needs 4.5)", "colors.muted: too close to a card's ground (colors.panel at 35% over colors.bg) to read (contrast 1.0, needs 3.0)", "colors.accent: too close to a card's ground (colors.panel at 100% over colors.bg) to read (contrast 1.0, needs 2.5)", "colors.accent2: too close to a card's ground (colors.panel at 100% over colors.bg) to read (contrast 1.0, needs 3.0)", "colors.err: too close to a card's ground (colors.panel at 65% over colors.bg) to read (contrast 1.0, needs 3.0)"]),
            ("accent2", Theme.Colors(bg: "#101820", accent: "#4fd1c5", accent2: "#101820", text: "#e8f0f2", muted: "#929a9e", dim: "#6b7378", ok: "#5bd68a", wait: "#8f78f0", err: "#ff7a66", link: "#6cb1ff", panel: "#262e35", glow: "#3fa39c"),
             ["colors.accent2: too close to a card's ground (colors.panel at 0% over colors.bg) to read (contrast 1.0, needs 3.0)"]),
            ("panel", Theme.Colors(bg: "#101820", accent: "#4fd1c5", accent2: "#7bdcd4", text: "#e8f0f2", muted: "#929a9e", dim: "#6b7378", ok: "#5bd68a", wait: "#8f78f0", err: "#ff7a66", link: "#6cb1ff", panel: "#9fb0b8", glow: "#3fa39c"),
             ["colors.text: too close to a card's ground (colors.panel at 100% over colors.bg) to read (contrast 1.9, needs 4.5)", "colors.muted: too close to a card's ground (colors.panel at 85% over colors.bg) to read (contrast 1.0, needs 3.0)", "colors.accent: too close to a card's ground (colors.panel at 100% over colors.bg) to read (contrast 1.2, needs 2.5)", "colors.accent2: too close to a card's ground (colors.panel at 100% over colors.bg) to read (contrast 1.4, needs 3.0)", "colors.err: too close to a card's ground (colors.panel at 95% over colors.bg) to read (contrast 1.0, needs 3.0)"]),
            ("err", Theme.Colors(bg: "#101820", accent: "#4fd1c5", accent2: "#7bdcd4", text: "#e8f0f2", muted: "#929a9e", dim: "#6b7378", ok: "#5bd68a", wait: "#8f78f0", err: "#c06050", link: "#6cb1ff", panel: "#c06050", glow: "#3fa39c"),
             ["colors.text: too close to a card's ground (colors.panel at 100% over colors.bg) to read (contrast 3.6, needs 4.5)", "colors.muted: too close to a card's ground (colors.panel at 100% over colors.bg) to read (contrast 1.5, needs 3.0)", "colors.accent: too close to a card's ground (colors.panel at 100% over colors.bg) to read (contrast 2.2, needs 2.5)", "colors.accent2: too close to a card's ground (colors.panel at 100% over colors.bg) to read (contrast 2.6, needs 3.0)", "colors.err: too close to a card's ground (colors.panel at 100% over colors.bg) to read (contrast 1.0, needs 3.0)"]),
            ("mid grey", Theme.Colors(bg: "#8a8a8a", accent: "#000000", accent2: "#404040", text: "#000000", muted: "#373737", dim: "#505050", ok: "#5bd68a", wait: "#8f78f0", err: "#ff7a66", link: "#6cb1ff", panel: "#7c7c7c", glow: "#222222"),
             ["colors.err: too close to colors.bg to read (contrast 1.4, needs 3.0)", "colors.text: must be lighter than colors.bg on a dark ground", "colors.muted: too close to a card's ground (colors.panel at 100% over colors.bg) to read (contrast 2.9, needs 3.0)", "colors.accent2: too close to a card's ground (colors.panel at 100% over colors.bg) to read (contrast 2.5, needs 3.0)", "colors.err: too close to a card's ground (colors.panel at 0% over colors.bg) to read (contrast 1.4, needs 3.0)"]),
            ("light grey", Theme.Colors(bg: "#d0d0d0", accent: "#202020", accent2: "#181818", text: "#ffffff", muted: "#ececec", dim: "#e4e4e4", ok: "#1f8f4d", wait: "#5b45c9", err: "#c8321e", link: "#1f6fd0", panel: "#d5d5d5", glow: "#4c4c4c"),
             ["colors.text: too close to colors.bg to read (contrast 1.5, needs 4.5)", "colors.muted: too close to colors.bg to read (contrast 1.3, needs 3.0)", "colors.text: must be darker than colors.bg on a light ground", "colors.text: too close to a card's ground (colors.panel at 95% over colors.bg) to read (contrast 1.5, needs 4.5)", "colors.muted: too close to a card's ground (colors.panel at 95% over colors.bg) to read (contrast 1.2, needs 3.0)"]),
            ("dusk", Theme.Colors(bg: "#101820", accent: "#4fd1c5", accent2: "#7bdcd4", text: "#e8f0f2", muted: "#929a9e", dim: "#6b7378", ok: "#5bd68a", wait: "#8f78f0", err: "#ff7a66", link: "#6cb1ff", panel: "#262e35", glow: "#3fa39c"),
             []),
            ("paper", Theme.Colors(bg: "#f4efe6", accent: "#b4541a", accent2: "#873f14", text: "#2a211b", muted: "#7b736c", dim: "#9f9891", ok: "#1f8f4d", wait: "#5b45c9", err: "#c8321e", link: "#1f6fd0", panel: "#e0dad2", glow: "#c47b4d"),
             []),
            ("folio", Theme.Colors(bg: "#faf9f5", accent: "#c96442", accent2: "#a9502f", text: "#1f1e1d", muted: "#777673", dim: "#9e9d9a", ok: "#1f8f4d", wait: "#5b45c9", err: "#c8321e", link: "#1f6fd0", panel: "#e4e3df", glow: "#d5896f"),
             []),
    ]

    @Test func everyCaseSaysWhatSchemaPySays() {
        for (name, colors, errors) in Self.cases {
            #expect(colourErrors(colors) == errors, "\(name)")
        }
    }

    @Test func theRedTeamsInkwellPassedTheOldCheckAndIsRefusedNow() {
        let inkwell = Self.cases[0].1
        #expect(RGB(hex: inkwell.text).contrast(RGB(hex: inkwell.bg)) >= 4.5)
        let errors = colourErrors(inkwell)
        for key in ["text", "muted", "accent", "err"] {
            #expect(errors.contains { $0.hasPrefix("colors.\(key): too close to a card's ground") }, "\(key)")
        }
    }

    @Test func garysOwnColoursAndTheExamplesPass() {
        #expect(Theme.gary.colors.panel == "#281e18")
        #expect(colourErrors(Theme.gary.colors) == [])
        for example in examples { #expect(colourErrors(example.colors) == [], "\(example.name)") }
    }

    @Test func checkThemeRefusesWhatTheDaemonWouldRefuse() {
        for (name, colors, errors) in Self.cases {
            var t = Theme.gary
            t.name = "Probe"
            t.author = "someone"
            t.colors = colors
            t.scheme = RGB(hex: colors.bg).luminance > 0.4 ? "light" : "dark"
            #expect((checkTheme(t.json) == nil) == !errors.isEmpty, "\(name)")
        }
        for example in examples { #expect(checkTheme(example.json) == example, "\(example.name)") }
        #expect(checkTheme(Theme.gary.json, builtin: true) == .gary)
    }

    @Test func aSchemeTheGroundDoesNotGiveIsRefused() {
        // Paper's light ground sent as dark: the app's own text would be made for the wrong side
        var wrong = examples[0]
        wrong.scheme = "dark"
        #expect(checkTheme(wrong.json) == nil)
    }

    @Test func theMixRoundsHalvesToEvenAsPythonDoes() {
        // 0x01 and 0x02 halfway: 1.5 rounds to 2, 2.5 (0x02 and 0x03) to 2
        #expect(schemaMix(RGB(1, 2, 0), RGB(2, 3, 0), 0.5) == RGB(2, 2, 0))
        #expect(RGB(2, 0, 0).mixed(with: RGB(3, 0, 0), 0.5) == RGB(3, 0, 0))
    }
}

@Suite("Risky controls: when the phone asks first")
struct AsksFirstTests {
    @Test func onlyWhileAPictureLiesUnderTheApp() {
        #expect(themeAsksFirst(.gary) == false)
        for example in examples { #expect(themeAsksFirst(example) == false, "\(example.name)") }
        var blueprint = examples[7]
        blueprint.look.assets = ["sheet.webp"]
        blueprint.look.image = "sheet.webp"
        #expect(themeAsksFirst(blueprint))
        // a stylesheet alone is not worn on the phone
        var folio = examples[6]
        folio.look.css = "theme.css"
        #expect(themeAsksFirst(folio) == false)
    }

    @Test func aJobSaysWhenItRunsOutsideTheSandbox() throws {
        func job(_ text: String) throws -> Job { try JSONDecoder().decode(Job.self, from: Data(text.utf8)) }
        let script = try job(#"{"id": "j1", "name": "Backup", "kind": "script", "script": "backup.sh", "trusted": true}"#)
        #expect(script.runsUnsandboxed)
        #expect(try job(#"{"id": "j2", "kind": "script", "trusted": false}"#).runsUnsandboxed == false)
        // an agent job's approvals are refused in a job; "trusted" means nothing there
        #expect(try job(#"{"id": "j3", "kind": "agent", "trusted": true}"#).runsUnsandboxed == false)
        // an older Gary sends neither
        let old = try job(#"{"id": "j4", "name": "Morning"}"#)
        #expect(old.kind == "agent")
        #expect(old.trusted == false)
    }
}
