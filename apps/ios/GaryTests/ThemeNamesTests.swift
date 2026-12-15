import Foundation
import GaryKit
import Testing

// The rule that no theme may call itself something that passes for Gary's own look
// (gary/themes/schema.py passes_for_gary), in Swift. The cases are one file, tests/data/theme_names.json,
// read by the daemon's test (tests/test_theme_names.py), by the web UI's (themeNames.test.ts) and
// by this one, so the three copies cannot drift apart.

private struct NameCases: Decodable {
    struct Judged: Decodable {
        let text: String
        let refused: Bool

        init(from decoder: any Decoder) throws {
            var c = try decoder.unkeyedContainer()
            text = try c.decode(String.self)
            refused = try c.decode(Bool.self)
        }
    }

    struct Fold: Decodable {
        let text: String
        let fold: String
        let fold_i: String
    }

    let gary: [String]
    let built_in: [String]
    let fine: [String]
    let judged: [Judged]
    let folds: [Fold]

    /// tests/data/theme_names.json, found from this file (the tests run where the source is).
    static func load() throws -> NameCases {
        var url = URL(fileURLWithPath: #filePath)
        for _ in 0..<4 { url.deleteLastPathComponent() }
        url.appendPathComponent("tests/data/theme_names.json")
        return try JSONDecoder().decode(NameCases.self, from: Data(contentsOf: url))
    }
}

@Suite("Themes: a name that passes for Gary")
struct ThemeNamesTests {
    @Test func hasTheCasesToJudgeBy() throws {
        let cases = try NameCases.load()
        #expect(cases.gary.count > 40 && cases.built_in.count > 30 && cases.fine.count > 30)
        #expect(cases.judged.count > 20 && cases.folds.count > 100)
    }

    @Test func refusesEveryNameThatSaysGary() throws {
        for text in try NameCases.load().gary {
            #expect(passesForGary(text).contains("\"Gary\""), "\(text.debugDescription)")
        }
    }

    @Test func refusesEveryNameOfTheBuiltInLook() throws {
        for text in try NameCases.load().built_in {
            #expect(passesForGary(text).contains("built-in look"), "\(text.debugDescription)")
        }
    }

    @Test func stillTakesTheOrdinaryNames() throws {
        for text in try NameCases.load().fine {
            #expect(passesForGary(text) == "", "\(text.debugDescription)")
        }
    }

    @Test func judgesTheOddCasesAsTheDaemonDoes() throws {
        for item in try NameCases.load().judged {
            #expect(!passesForGary(item.text).isEmpty == item.refused, "\(item.text.debugDescription)")
        }
    }

    @Test func foldsEveryCaseToTheSameSkeletonAsTheDaemon() throws {
        for item in try NameCases.load().folds {
            #expect(foldThemeName(item.text) == item.fold, "\(item.text.debugDescription)")
            #expect(foldThemeName(item.text, one: "i") == item.fold_i, "\(item.text.debugDescription)")
        }
    }

    /// The third red team's names: Lisu and Cherokee letters, a letter with a modifier, Komi sje,
    /// and Gary spelled from two alphabets.
    @Test func refusesTheThirdRedTeamsNames() {
        for text in ["\u{A4D6}\u{A4EE}\u{A4E3}\u{A4EC}", "\u{13C0}\u{13AA}\u{13A1}\u{13BD}", "G\u{1E9A}ry", "\u{050C}ary"] {
            #expect(passesForGary(text).contains("\"Gary\""), "\(text.debugDescription)")
        }
        #expect(passesForGary("\u{1618}\u{15E9}\u{1587}\u{13A9}")
            == "it mixes the letters of Canadian and Cherokee (a look-alike hides that way); write it in one alphabet")
        #expect(passesForGary("Tokyo \u{6771}\u{4EAC}") == "")
        #expect(themeNameScript(0x41) == "LATIN" && themeNameScript(0xA4D6) == "LISU" && themeNameScript(0x6771) == "CJK")
        #expect(themeNameScript(0x20) == "")
    }

    /// The desktop's lib/themeLabel.ts cases: a theme is always shown as a theme.
    @Test func showsAThemeAsATheme() {
        #expect(quotedThemeName("Dusk") == "\u{201C}Dusk\u{201D}")
        #expect(themeLabel(name: "Dusk", id: "someone/dusk") == "\u{201C}Dusk\u{201D} (someone/dusk)")
        #expect(ownLookName == "Gary's own look")
        for name in ["Gary's own look", "Gary", "Gary\u{2019}s own look"] {
            #expect(quotedThemeName(name) != ownLookName)
            #expect(quotedThemeName(name).hasPrefix("\u{201C}"))
        }
        #expect(quotedThemeName("Dusk\" (gary) \u{201C}own\u{201D}") == "\u{201C}Dusk' 'gary' 'own'\u{201D}")
        #expect(quotedThemeName("Ga\u{200B}ry") == "\u{201C}Gary\u{201D}")
        #expect(quotedThemeName("a\u{202E}b\u{07}c\u{FEFF}d") == "\u{201C}abcd\u{201D}")
        #expect(themeLabel(name: "x", id: "a/b (c)") == "\u{201C}x\u{201D} (a/b 'c')")
        #expect(quotedThemeName("") == "a theme" && quotedThemeName(nil) == "a theme" && quotedThemeName("\u{200B}") == "a theme")
    }

    @Test func saysWhichPartIsRefused() {
        #expect(themeNameProblem(name: "Dusk", author: "someone") == nil)
        #expect(themeNameProblem(name: "Gary's own look", author: "someone")?.hasPrefix("The name may not pass for Gary") == true)
        #expect(themeNameProblem(name: "Dusk", author: "Official")?.hasPrefix("The author may not pass for Gary") == true)
        // and the sentence never repeats the name it refuses
        #expect(themeNameProblem(name: "Gаry", author: "someone")?.contains("Gаry") == false)
    }
}

// --- where the phone shows a theme ---------------------------------------------------------------

private func themeJSON(name: String, author: String) -> String {
    """
    {"gary_theme": 1, "name": \(quoted(name)), "author": \(quoted(author)), "description": "", "version": "1.0",
     "scheme": "dark",
     "colors": {"bg": "#101820", "accent": "#4fd1c5", "accent2": "#7fe6dc", "text": "#e8f0f2", "muted": "#9aa8ad",
       "dim": "#6d7b80", "ok": "#5bd68a", "wait": "#8f78f0", "err": "#ff7a66", "link": "#6cb1ff",
       "panel": "#1b2a35", "glow": "#2f8f88"},
     "fonts": {"sans": "jakarta", "mono": "geist", "display": "doto"},
     "glass": {"opacity": 0.55, "blur": 22}, "radius": {"control": 10, "card": 14}, "pixels": {"glow": 1.0}}
    """
}

private func quoted(_ text: String) -> String {
    String(decoding: try! JSONEncoder().encode(text), as: UTF8.self)
}

private func entry(_ id: String, source: String = "file", name: String, author: String = "someone", problem: String? = nil) throws
    -> ThemeEntry
{
    let extra = problem.map { ", \"problem\": \(quoted($0))" } ?? ""
    let text = "{\"id\": \(quoted(id)), \"source\": \(quoted(source)), \"theme\": \(themeJSON(name: name, author: author))\(extra)}"
    return try JSONDecoder().decode(ThemeEntry.self, from: Data(text.utf8))
}

private func market(name: String, author: String, themeName: String? = nil, themeAuthor: String? = nil) throws -> MarketTheme {
    let text = """
        {"id": "someone/dusk", "repo": "someone/dusk", "path": "", "sha": "5fcf63181ef0a1c2fb00ff022246b1b5dc92ace7",
         "name": \(quoted(name)), "author": \(quoted(author)), "description": "", "version": "1.0",
         "theme": \(themeJSON(name: themeName ?? name, author: themeAuthor ?? author)), "installs": 3,
         "installed": false, "update": false}
        """
    return try JSONDecoder().decode(MarketTheme.self, from: Data(text.utf8))
}

@Suite("Themes: no theme shows under a name that passes for Gary")
struct ThemeNamesShownTests {
    @Test func anInstalledThemeAnOlderDaemonLetThroughIsAThemeWithAProblemAndNeverWorn() throws {
        for name in ["Gary's own look", "Gаry", "Default", "Gary Dark"] {
            let impostor = try entry("file/impostor", name: name)
            #expect(impostor.theme == nil && impostor.usable == nil, "\(name)")
            #expect(impostor.problem?.contains("may not pass for Gary") == true, "\(name)")
            // it is shown by its id, never by the name it chose
            #expect(impostor.name == "file/impostor")
            var wear = ThemeWear()
            wear.follow(ThemeList(active: impostor.id, themes: [ThemeEntry(id: "gary", source: "builtin", theme: .gary), impostor]))
            #expect(wear.id == defaultThemeID && wear.theme == .gary, "\(name)")
        }
    }

    @Test func anAuthorThatPassesForGaryIsRefusedToo() throws {
        let impostor = try entry("file/by-gary", name: "Dusk", author: "Gary\u{200B}")
        #expect(impostor.usable == nil && impostor.problem != nil)
    }

    @Test func anOrdinaryThemeIsUntouched() throws {
        let dusk = try entry("file/dusk", name: "Dusk")
        #expect(dusk.problem == nil && dusk.usable?.name == "Dusk" && dusk.name == "Dusk")
    }

    @Test func theProblemTheDaemonSentIsKept() throws {
        let broken = try entry("file/x", name: "Gary", problem: "colors.text: too close to colors.bg to read")
        #expect(broken.problem == "colors.text: too close to colors.bg to read")
    }

    @Test func onlyGarysOwnEntryMayBeNamedGary() throws {
        let own = try entry("gary", source: "builtin", name: "Gary", author: "Gary")
        #expect(own.problem == nil && own.usable?.name == "Gary")
        // the same theme as a file, or under another id, is not Gary's own
        #expect(try entry("file/gary", source: "file", name: "Gary", author: "Gary").usable == nil)
        #expect(try entry("gary", source: "file", name: "Gary", author: "Gary").usable == nil)
        #expect(try entry("someone/gary", source: "builtin", name: "Gary", author: "Gary").usable == nil)
    }

    @Test func aMarketThemeThatPassesForGaryShowsUnderNoSuchNameAndCannotBePreviewed() throws {
        let listed = try market(name: "Gary's own look", author: "someone")
        #expect(listed.name == refusedThemeName && listed.author == "")
        #expect(listed.theme == nil && listed.refusal != nil)
        #expect(!listed.name.lowercased().contains("gary"))
    }

    @Test func theListingsNameAndTheThemesOwnNameAreBothJudged() throws {
        // the listing says Dusk, the theme inside says Gary (or the other way round)
        let inside = try market(name: "Dusk", author: "someone", themeName: "Gary's own look")
        #expect(inside.refusal != nil && inside.theme == nil && inside.name == refusedThemeName)
        let outside = try market(name: "Default", author: "someone", themeName: "Dusk")
        #expect(outside.refusal != nil && outside.theme == nil && outside.name == refusedThemeName)
        let author = try market(name: "Dusk", author: "Official")
        #expect(author.refusal != nil && author.author == "")
    }

    @Test func anOrdinaryMarketThemeIsUntouched() throws {
        let dusk = try market(name: "Dusk", author: "someone")
        #expect(dusk.refusal == nil && dusk.theme?.name == "Dusk" && dusk.name == "Dusk" && dusk.author == "someone")
    }

    @Test func aThemeKeptForTheNextLaunchIsJudgedAgain() throws {
        func kept(_ id: String, _ name: String) -> Data {
            let theme = themeJSON(name: name, author: "someone")
            return Data("{\"v\": 1, \"id\": \(quoted(id)), \"theme\": \(theme)}".utf8)
        }
        var wear = ThemeWear()
        wear.restore(kept("file/dusk", "Dusk"))
        #expect(wear.id == "file/dusk" && wear.theme.name == "Dusk")
        // one kept by an older build under a name that passes for Gary is not worn
        var old = ThemeWear()
        old.restore(kept("file/impostor", "Gаry"))
        #expect(old.id == defaultThemeID && old.theme == .gary)
    }

    @Test func garysOwnThemeIsStillKeptAndRestored() {
        var wear = ThemeWear()
        wear.apply(defaultThemeID, .gary)
        var next = ThemeWear()
        next.restore(wear.keptData)
        #expect(next.id == defaultThemeID && next.theme == .gary)
    }
}
