import Foundation
import GaryKit
import Testing

// The desktop's theme tests (apps/desktop/src/lib/theme.test.ts, themeApply.test.ts and
// screens/Themes.test.ts), case for case where the phone has the same logic, so the two cannot
// drift. Plus the phone's own: its old literal colours are what Gary's theme gives, and the
// theme routes.

private func json(_ text: String) -> JSONValue {
    try! JSONDecoder().decode(JSONValue.self, from: Data(text.utf8))
}

/// Paper, as themeApply.test.ts has it: a light theme (with the ok, wait, err and link colours
/// schema.py gives a light theme, so it passes the daemon's colour checks the phone runs too).
private let paperJSON = """
    {"gary_theme": 1, "name": "Paper", "author": "someone", "description": "", "version": "1.0", "scheme": "light",
     "colors": {"bg": "#f4efe6", "accent": "#b4541a", "accent2": "#87401a", "text": "#2a211b", "muted": "#6e6660",
       "dim": "#928a84", "ok": "#1f8f4d", "wait": "#5b45c9", "err": "#c8321e", "link": "#1f6fd0",
       "panel": "#e9e3dc", "glow": "#c97f53"},
     "fonts": {"sans": "jakarta", "mono": "geist", "display": "doto"},
     "glass": {"opacity": 0.7, "blur": 12}, "radius": {"control": 8, "card": 12}, "pixels": {"glow": 0.5}}
    """

private var paper: Theme { checkTheme(json(paperJSON))! }

/// `paperJSON` with one part replaced.
private func paperWith(_ key: String, _ value: JSONValue) -> JSONValue {
    var object = json(paperJSON).objectValue!
    object[key] = value
    return .object(object)
}

private func colours(_ change: [String: JSONValue]) -> JSONValue {
    var object = json(paperJSON)["colors"]!.objectValue!
    for (key, value) in change { object[key] = value }
    return .object(object)
}

private func list(_ active: String, _ themes: [ThemeEntry]) -> ThemeList {
    ThemeList(active: active, themes: themes)
}

private let garyEntry = ThemeEntry(id: "gary", source: "builtin", theme: .gary)

@Suite("Themes: every colour comes from the theme")
struct ThemePaletteTests {
    @Test func garysOwnThemeGivesHisExactColours() {
        let own = palette(.gary)
        for (token, mix) in derivedTokens { #expect(own[token] == RGB(hex: mix.value), "\(token)") }
        for (token, mix) in phoneTokens { #expect(own[token] == RGB(hex: mix.value), "\(token)") }
        for (token, value) in keptTokens { #expect(own[token] == RGB(hex: value), "\(token)") }
        #expect(own["bg"] == RGB(13, 10, 8))
        #expect(own["hi"] == .white)
        #expect(own["lo"] == .black)
    }

    @Test func theMixesWorkedOutFromGarysColoursLandCloseToHisExactOnes() {
        let mixed = palette(.gary, exact: false)
        for table in [derivedTokens, phoneTokens] {
            for (token, mix) in table {
                let want = RGB(hex: mix.value)
                let got = mixed[token]!
                let off = max(abs(want.r - got.r), abs(want.g - got.g), abs(want.b - got.b))
                #expect(off <= 17, "\(token): \(got) for \(want)")
            }
        }
    }

    /// Every colour the phone drew with before themes, and the token that draws it now: in
    /// Gary's theme they are the very same, so his look did not change.
    @Test func thePhonesOldColoursAreWhatGarysThemeGives() {
        let own = palette(.gary)
        let old: [(String, String)] = [
            ("bg", "#0d0a08"), ("o", "#f2902b"), ("o2", "#ffb35c"), ("txt", "#efe9e3"), ("mut", "#9a9089"),
            ("dim", "#6d655f"), ("ok", "#5bd68a"), ("wait", "#8f78f0"), ("err-ui", "#f06a4f"), ("link", "#6cb1ff"),
            ("o-dot", "#b9671f"), ("o-end", "#ef8a24"), ("gen-end", "#d9d3cd"), ("on-btn", "#1a120c"), ("on-white", "#1a120c"),
            ("tint", "#ffecdc"), ("panel", "#281e18"), ("glass2", "#18120e"), ("glow", "#c9701f"),
            ("voice-deep", "#8c4214"), ("o-done", "#ffe0a6"), ("art-bg", "#120d0a"), ("flight1", "#f0d3b5"),
            ("flight2", "#f1bd87"), ("flight3", "#f2a659"), ("ramp0", "#78340e"), ("ramp2", "#c2621c"),
            ("glow-hot", "#e2801f"),
        ]
        for (token, hex) in old { #expect(own[token] == RGB(hex: hex), "\(token)") }
        // the dithered light is the ramp it always was
        #expect(
            glowRamp(own, strength: 1) == [
                GlowColour(red: 120 / 255, green: 52 / 255, blue: 14 / 255, alpha: 0.55),
                GlowColour(red: 194 / 255, green: 98 / 255, blue: 28 / 255, alpha: 0.7),
                GlowColour(red: 0xe2 / 255, green: 0x80 / 255, blue: 0x1f / 255),
                GlowColour(red: 0xff / 255, green: 0xb3 / 255, blue: 0x5c / 255),
            ])
        #expect(glowRamp(own, strength: 0).allSatisfy { $0.alpha == 0 })
    }

    @Test func aLightThemeTurnsTheWhiteOverlaysTowardsItsTextAndKeepsTheMemoryTypesReadable() {
        var theme = Theme.gary
        theme.scheme = "light"
        theme.colors.bg = "#f4efe6"
        theme.colors.text = "#2b2622"
        theme.colors.muted = "#6b625a"
        theme.colors.dim = "#8a8178"
        theme.colors.accent = "#c4570f"
        theme.colors.panel = "#e9e2d6"
        theme.colors.glow = "#d98a4a"
        let p = palette(theme)
        #expect(p["hi"] == RGB(hex: "#2b2622"))
        #expect(p["lo"] == .white)
        for token in ["mem-exp", "mem-world", "mem-obs", "syn-str", "syn-type"] {
            #expect(p[token]!.contrast(p["bg"]!) >= 3, "\(token)")
        }
        // light text tones become dark ones on a light ground
        #expect(p["txt-soft"]!.contrast(p["bg"]!) > 4)
        #expect(p["err-text"]!.contrast(p["bg"]!) > 3)
    }

    @Test func cornersFollowTheThemesRadii() {
        #expect(themedCorner(10, .gary) == 10)
        #expect(themedCorner(16, .gary) == 16)
        #expect(themedCorner(2, paper) == 2)
        #expect(abs(themedCorner(10, paper) - 8) < 1e-9)
        #expect(abs(themedCorner(14, paper) - 12) < 1e-9)
        var square = Theme.gary
        square.radiusControl = 0
        square.radiusCard = 0
        #expect(themedCorner(12, square) == 0)
        #expect(themedCorner(1.5, square) == 1.5)
    }
}

@Suite("Themes: checking a theme's shape")
struct ThemeShapeTests {
    @Test func takesTheDaemonsFullThemeAndReturnsACleanCopy() {
        var object = json(paperJSON).objectValue!
        object["extra"] = "<script>"
        let theme = checkTheme(.object(object))
        #expect(theme != nil)
        #expect(theme?.colors.bg == "#f4efe6")
        #expect(theme?.json["extra"] == nil)
        // and the copy reads back as the same theme
        #expect(checkTheme(theme!.json) == theme)
        #expect(checkTheme(Theme.gary.json, builtin: true) == .gary)
        #expect(checkTheme(Theme.gary.json) == nil)  // only Gary's own entry may be named Gary
    }

    @Test(arguments: [
        ("a colour that is not hex", paperWith("colors", colours(["bg": "red"]))),
        ("a colour with a url in it", paperWith("colors", colours(["bg": "url(https://x.example/a.png)"]))),
        ("a colour of the wrong length", paperWith("colors", colours(["text": "#fff"]))),
        ("a missing colour", paperWith("colors", colours(["glow": .null]))),
        ("a huge number", paperWith("radius", ["control": 1e9, "card": 12])),
        ("a negative number", paperWith("glass", ["opacity": -1, "blur": 12])),
        ("a number as text", paperWith("pixels", ["glow": "1"])),
        ("a font not on the list", paperWith("fonts", ["sans": "Comic Sans", "mono": "geist", "display": "doto"])),
        ("a font that is css", paperWith("fonts", ["sans": "jakarta", "mono": "x; background: url(y)", "display": "doto"])),
        ("another schema", paperWith("gary_theme", 3)),
        ("another scheme", paperWith("scheme", "dim")),
        ("a schema that is true", paperWith("gary_theme", true)),
        ("a name too long", paperWith("name", .string(String(repeating: "a", count: 41)))),
        ("no name", paperWith("name", "")),
        ("not an object", JSONValue.array([])),
    ])
    func refuses(_ why: String, _ value: JSONValue) {
        #expect(checkTheme(value) == nil, "\(why)")
    }

    @Test func aNumberThatIsNotFiniteIsRefused() {
        #expect(checkTheme(paperWith("glass", ["opacity": .number(.nan), "blur": 12])) == nil)
        #expect(checkTheme(paperWith("glass", ["opacity": .number(.infinity), "blur": 12])) == nil)
    }

    @Test func anEntryWithAProblemIsNeverUsableWhateverItsThemeSays() throws {
        let broken = try JSONDecoder().decode(
            ThemeEntry.self,
            from: Data(#"{"id":"file/x","source":"file","theme":null,"problem":"colors.bg: must look like #1a2b3c"}"#.utf8))
        #expect(broken.usable == nil)
        #expect(broken.name == "file/x")
        #expect(ThemeEntry(id: "file/x", source: "file", theme: paper, problem: "changed by hand").usable == nil)
        #expect(ThemeEntry(id: "file/x", source: "file", theme: paper).usable != nil)
        // a theme of the wrong shape is no theme at all
        let bad = try JSONDecoder().decode(
            ThemeEntry.self, from: Data(#"{"id":"a/b","source":"market","theme":{"gary_theme":1,"name":"X"}}"#.utf8))
        #expect(bad.theme == nil && bad.usable == nil)
    }
}

@Suite("Themes: wearing a theme")
struct ThemeWearTests {
    @Test func applyingChangesTheLookAndKeepsIt() {
        var wear = ThemeWear()
        #expect(wear.id == "gary" && wear.theme == .gary && wear.keptData == nil)
        let changed = wear.apply("gary-themes/paper", paper)
        #expect(changed)
        #expect(wear.id == "gary-themes/paper")
        #expect(palette(wear.theme)["bg"] == RGB(244, 239, 230))
        #expect(wear.kept?.id == "gary-themes/paper")
        // the same again changes nothing
        let again = wear.apply("gary-themes/paper", paper)
        #expect(!again)
    }

    @Test func followsTheListTheActiveEntryOrGarysOwnWhenItIsMissingOrBroken() {
        var wear = ThemeWear()
        wear.follow(list("gary-themes/paper", [garyEntry, ThemeEntry(id: "gary-themes/paper", source: "market", theme: paper)]))
        #expect(wear.id == "gary-themes/paper")
        wear.follow(list("file/broken", [garyEntry, ThemeEntry(id: "file/broken", source: "file", theme: nil, problem: "not JSON")]))
        #expect(wear.id == defaultThemeID)
        #expect(palette(wear.theme)["bg"] == RGB(hex: "#0d0a08"))
        wear.apply("gary-themes/paper", paper)
        wear.follow(list("gone", [garyEntry]))
        #expect(wear.id == defaultThemeID)
    }

    @Test func aPreviewIsNotKeptAndBackReturnsToWhatTheListSays() {
        var wear = ThemeWear()
        wear.follow(list("gary", [garyEntry]))
        wear.apply("gary-themes/paper", paper, preview: true)
        #expect(wear.previewing == "gary-themes/paper")
        #expect(wear.theme == paper)
        #expect(wear.kept?.id == "gary")
        // a refresh during the preview does not end it
        wear.follow(list("gary", [garyEntry]))
        #expect(wear.previewing == "gary-themes/paper")
        wear.endPreview(list("gary", [garyEntry]))
        #expect(wear.id == "gary" && wear.previewing == nil)
        #expect(wear.theme == .gary)
    }

    @Test func backWithoutAListReturnsToTheThemeWornBefore() {
        var wear = ThemeWear()
        wear.apply("file/mine", paper)
        var violet = paper
        violet.name = "Violet"
        wear.apply("a/violet", violet, preview: true)
        wear.apply("a/other", .gary, preview: true)
        wear.endPreview(nil)
        #expect(wear.id == "file/mine" && wear.theme == paper && wear.previewing == nil)
    }

    @Test func aChangeThePersonMadeEndsThePreview() {
        var wear = ThemeWear()
        wear.apply("gary-themes/paper", paper, preview: true)
        wear.follow(list("gary-themes/paper", [garyEntry, ThemeEntry(id: "gary-themes/paper", source: "market", theme: paper)]), ending: true)
        #expect(wear.previewing == nil && wear.id == "gary-themes/paper" && wear.kept?.id == "gary-themes/paper")
    }

    @Test func signingOutForgetsIt() {
        var wear = ThemeWear()
        wear.apply("gary-themes/paper", paper)
        let first = wear.reset()
        #expect(first)
        #expect(wear.id == defaultThemeID && wear.theme == .gary && wear.keptData == nil)
        let second = wear.reset()
        #expect(!second)
    }

    @Test func theNextLaunchStartsFromTheKeptTheme() throws {
        var wear = ThemeWear()
        wear.apply("gary-themes/paper", paper)
        let data = try #require(wear.keptData)
        var next = ThemeWear()
        next.restore(data)
        #expect(next.id == "gary-themes/paper" && next.theme == paper)
        // a preview is never what is kept
        wear.apply("a/b", .gary, preview: true)
        #expect(wear.keptData == data)
    }

    @Test func nothingKeptOrABrokenCopyStaysOnGarysOwn() {
        var wear = ThemeWear()
        wear.restore(nil)
        wear.restore(Data("{not json".utf8))
        #expect(wear.id == "gary")
        // a kept copy changed by hand is checked again like a theme from Gary
        var object = json(paperJSON).objectValue!
        object["colors"] = colours(["bg": "url(https://x.example/leak)"])
        let tampered = JSONValue.object(["v": 1, "id": "a/b", "theme": .object(object)])
        wear.restore(try? JSONEncoder().encode(tampered))
        #expect(wear.id == "gary" && wear.theme == .gary)
    }
}

@Suite("Themes: the Themes page")
struct ThemesPageTests {
    private func entry(_ id: String, _ name: String, problem: String? = nil) -> ThemeEntry {
        var theme = Theme.gary
        theme.name = name
        return ThemeEntry(
            id: id, source: id == "gary" ? "builtin" : "market", theme: problem == nil ? theme : nil, problem: problem)
    }

    @Test func listsGarysOwnFirstThenByNameTheBrokenOnesLast() {
        let order = orderInstalled([
            entry("b/zeta", "Zeta"), entry("file/broken", "", problem: "not JSON"), entry("gary", "Gary"),
            entry("a/alpha", "Alpha"),
        ]).map(\.id)
        #expect(order == ["gary", "a/alpha", "b/zeta", "file/broken"])
    }

    @Test func linksAThemeToGitHubOnlyFromPartsThatLookRight() {
        let sha = String(repeating: "a", count: 40)
        #expect(repoLink("someone/dusk") == "https://github.com/someone/dusk")
        #expect(repoLink("someone/themes", path: "dusk", sha: sha) == "https://github.com/someone/themes/tree/\(sha)/dusk")
        #expect(repoLink("someone/themes", path: "dusk", sha: "nope") == "https://github.com/someone/themes/tree/HEAD/dusk")
        #expect(repoLink("someone/themes", path: "../../evil") == "https://github.com/someone/themes")
        #expect(repoLink("javascript:alert(1)//x/y") == nil)
        #expect(repoLink("a/b/c") == nil)
        #expect(repoLink(nil) == nil)
    }

    @Test func countsInstallsInWords() {
        #expect(installsText(0) == "No installs yet")
        #expect(installsText(1) == "1 install")
        #expect(installsText(1234) == "1,234 installs")
    }

    @Test func drawsAPreviewFromTheThemesOwnValuesOnly() {
        var mono = Theme.gary
        mono.sans = "mono"
        mono.mono = "system"
        mono.display = "sans"
        let paint = PreviewPaint(mono)
        #expect(paint.theme.colors.bg == "#0d0a08")
        #expect(paint.glassAlpha == 0.55)
        #expect(paint.controlRadius == 10)
        #expect(paint.sansFace == "mono-system")
        #expect(paint.displayFace == "mono-system")
        // text on the accent: whichever of near-black and white reads better
        #expect(paint.onAccent == RGB(11, 11, 11))
        var blue = Theme.gary
        blue.colors.accent = "#1f3a8a"
        #expect(PreviewPaint(blue).onAccent == .white)
        #expect(PreviewPaint.dots.count == 16)
    }

    @Test func saysWhereAnInstalledThemeComesFrom() {
        #expect(themeSourceLine(garyEntry) == "built in")
        #expect(themeSourceLine(ThemeEntry(id: "file/mine", source: "file", theme: paper)) == "a file in Gary's themes folder")
        #expect(
            themeSourceLine(ThemeEntry(id: "a/b", source: "market", theme: paper, sha: "4bd26dc39c84f523217b1fea256ce369984f1978"))
                == "commit 4bd26dc")
    }

    @Test func onlyAGaryOfAPI24HasThemes() {
        #expect(!hasThemes(nil))
        #expect(!hasThemes(23))
        #expect(hasThemes(24))
        #expect(hasThemes(26))
    }
}

/// The real daemon's answers, copied from a throwaway gary serve (API 26) on 2026-12-09.
private let realList = """
    {"active": "gary-themes/paper", "schema": 1, "themes": [
     {"id": "gary", "source": "builtin", "theme": \(Theme.gary.jsonText)},
     {"id": "gary-themes/paper", "source": "market", "theme": \(paperJSON), "repo": "gary-themes/paper", "path": "",
      "sha": "5ffff746e59ddfc5792c86724f2a0a3ba180df0b", "installed_at": "2026-12-09T22:25:49Z"},
     {"id": "file/broken", "source": "file", "theme": null,
      "problem": "colors.text: too close to colors.bg to read (contrast 1.0, needs 4.5)"}]}
    """

extension Theme {
    fileprivate var jsonText: String { String(decoding: try! JSONEncoder().encode(json), as: UTF8.self) }
}

@Suite("Themes: the routes")
struct ThemeRouteTests {
    @Test func readsTheListAndWhatToWear() async throws {
        let transport = FakeTransport()
        transport.answer("GET /v1/themes", json: realList)
        let themes = try await makeClient(transport).themes()
        #expect(themes.active == "gary-themes/paper")
        #expect(themes.themes.map(\.id) == ["gary", "gary-themes/paper", "file/broken"])
        #expect(themes.themes[1].sha == "5ffff746e59ddfc5792c86724f2a0a3ba180df0b")
        #expect(themes.themes[1].installedAt == "2026-12-09T22:25:49Z")
        #expect(themes.themes[2].usable == nil && themes.themes[2].problem != nil)
        #expect(themes.worn?.id == "gary-themes/paper")
        #expect(themes.worn?.theme.isLight == true)
    }

    @Test func usesInstallsAndRemoves() async throws {
        let transport = FakeTransport()
        transport.answer("PUT /v1/themes/active", json: realList)
        transport.answer(
            "POST /v1/themes/install",
            json: #"{"theme": {"id": "gary-themes/paper", "source": "market", "theme": \#(paperJSON), "repo": "gary-themes/paper", "path": "", "sha": "4bd26dc39c84f523217b1fea256ce369984f1978", "installed_at": "2026-12-09T22:25:49Z"}}"#)
        transport.answer("DELETE /v1/themes/gary-themes/paper", json: realList)
        let client = makeClient(transport)
        _ = try await client.useTheme("gary-themes/paper")
        let installed = try await client.installTheme("gary-themes/paper", sha: "4bd26dc39c84f523217b1fea256ce369984f1978")
        #expect(installed.theme?.name == "Paper")
        _ = try await client.removeTheme("gary-themes/paper")
        let sent = transport.requests
        #expect(try JSONDecoder().decode(JSONValue.self, from: sent[0].httpBody ?? Data()) == ["id": "gary-themes/paper"])
        let install = try JSONDecoder().decode(JSONValue.self, from: sent[1].httpBody ?? Data())
        #expect(install["sha"]?.stringValue == "4bd26dc39c84f523217b1fea256ce369984f1978")
        // the id has a slash, so it goes as one encoded path segment
        #expect(sent[2].url?.absoluteString == "https://gary.test/v1/themes/gary-themes%2Fpaper")
    }

    @Test func anInstallThatFailsTheChecksCarriesTheCheckersList() async {
        let transport = FakeTransport()
        transport.answer(
            "POST /v1/themes/install", status: 422,
            json: #"{"error": "That theme does not pass Gary's checks.", "errors": ["colors.text: too close to colors.bg to read (contrast 1.0, needs 4.5)", 42]}"#)
        transport.answer("PUT /v1/themes/active", status: 404, json: #"{"error": "No theme with that id is installed."}"#)
        let client = makeClient(transport)
        do {
            _ = try await client.installTheme("someone/low-ink")
            Issue.record("a failing theme was installed")
        } catch {
            let problem = ThemeProblem.of(error)
            #expect(problem.message == "That theme does not pass Gary's checks.")
            #expect(problem.errors == ["colors.text: too close to colors.bg to read (contrast 1.0, needs 4.5)"])
            #expect(problem.status == 422)
        }
        do {
            _ = try await client.useTheme("nope/nope")
            Issue.record("an unknown theme was used")
        } catch {
            #expect(ThemeProblem.of(error) == ThemeProblem("No theme with that id is installed.", status: 404))
        }
    }

    @Test func theMarketplaceItsStatesAndTheListFromBefore() async throws {
        let transport = FakeTransport()
        let one = #"{"id": "gary-themes/paper", "repo": "gary-themes/paper", "path": "", "sha": "4bd26dc39c84f523217b1fea256ce369984f1978", "url": "https://github.com/gary-themes/paper", "name": "Paper", "author": "someone", "description": "A light theme.", "version": "1.0", "theme": \#(paperJSON), "installs": 37, "created_at": "2026-11-06T12:00:00Z", "updated_at": "2026-11-06T12:00:00Z", "installed": true, "update": false}"#
        let broken = #"{"id": "x/y", "name": "Y", "theme": {"gary_theme": 1}, "installs": 1}"#
        transport.answer("GET /v1/themes/market?sort=new", json: #"{"themes": [\#(one), \#(broken)], "total": 2}"#)
        transport.answer("GET /v1/themes/market?sort=top&q=no%20match", json: #"{"themes": [], "total": 0}"#)
        let client = makeClient(transport)
        let market = try await client.themeMarket()
        #expect(market.themes.map(\.id) == ["gary-themes/paper", "x/y"])
        #expect(market.themes[0].installed && !market.themes[0].update && market.themes[0].installs == 37)
        #expect(market.themes[0].link == "https://github.com/gary-themes/paper")
        #expect(market.themes[1].theme == nil)
        #expect(!market.off && !market.stale)
        #expect(try await client.themeMarket(query: " no match ", sort: "top").themes.isEmpty)

        transport.answer("GET /v1/themes/market?sort=new", json: #"{"themes": [], "off": true}"#)
        #expect(try await client.themeMarket().off)

        transport.answer(
            "GET /v1/themes/market?sort=new", status: 502,
            json: #"{"error": "The marketplace answered with error 503.", "themes": [\#(one)], "total": 1, "stale": true}"#)
        let stale = try await client.themeMarket()
        #expect(stale.stale && stale.themes.count == 1 && stale.error == "The marketplace answered with error 503.")

        transport.answer("GET /v1/themes/market?sort=new", status: 502, json: #"{"error": "The marketplace answered with error 503."}"#)
        await #expect(throws: ApiError(.http, "The marketplace answered with error 503.", status: 502)) {
            _ = try await client.themeMarket()
        }
    }

    @Test func theSettingsSayWhetherTheMarketplaceIsOn() throws {
        let config = try JSONDecoder().decode(
            ConfigState.self, from: Data(#"{"appearance": {"theme": "gary-themes/paper"}, "themes": {"market": ""}}"#.utf8))
        #expect(config.appearance?.theme == "gary-themes/paper")
        let row = try #require(features.first { $0.id == "themes_market" })
        #expect(row.read(config) == false)
        #expect(row.patch(true) == ["themes": ["market": "https://gary-agent.space"]])
        let old = try JSONDecoder().decode(ConfigState.self, from: Data("{}".utf8))
        #expect(row.read(old) == nil)
    }
}
