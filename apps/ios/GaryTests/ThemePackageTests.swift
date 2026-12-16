import Foundation
import GaryKit
import Testing

// Themes, second round: a theme as a package. The desktop's schema 2 cases (apps/desktop/src/lib/
// look.test.ts, "schema 2 in the app" and "pictures from Gary"), case for case, so the two cannot
// drift; then what is the phone's own: the rev a picture is kept under, the numbers the structured
// choices draw with, previewing a package from the marketplace, and the routes with a real
// daemon's answers (API 27).

private func json(_ text: String) -> JSONValue {
    try! JSONDecoder().decode(JSONValue.self, from: Data(text.utf8))
}

/// Gary's own theme as a round-one file (the desktop's DEFAULT_THEME).
/// Gary's own theme's JSON under another name and author: only Gary's own entry may be named Gary
/// (checkTheme refuses the name from anyone else, as the daemon does).
private var garyObject: [String: JSONValue] {
    var object = Theme.gary.json.objectValue!
    object["name"] = "Probe"
    object["author"] = "someone"
    return object
}

/// look.test.ts's PACKAGE: Gary's own theme as schema 2 with every choice made.
private var package: [String: JSONValue] {
    var object = garyObject
    object["gary_theme"] = 2
    object["name"] = "Dusk"
    object["background"] = ["image": "bg.webp", "fit": "tile", "dim": 0.35, "blur": 4]
    object["layout"] = ["messages": "plain", "density": "compact"]
    object["buttons"] = ["style": "outline", "shape": "pill"]
    object["css"] = "theme.css"
    object["assets"] = ["bg.webp", "mark.png"]
    return object
}

private func packageWith(_ key: String, _ value: JSONValue) -> JSONValue {
    var object = package
    object[key] = value
    return .object(object)
}

/// Gary's own theme as schema 2 with Gary's own everything (`{...DEFAULT_THEME, gary_theme: 2,
/// ...DEFAULT_LOOK}`).
private var garyAsPackage: JSONValue {
    var object = garyObject
    object["gary_theme"] = 2
    object["background"] = ["image": "", "fit": "cover", "dim": 0, "blur": 0]
    object["layout"] = ["messages": "bubbles", "density": "normal"]
    object["buttons"] = ["style": "glass", "shape": "round"]
    object["css"] = ""
    object["assets"] = []
    return .object(object)
}

/// Blueprint as a real gary serve (API 27) lists it, captured on 2026-12-10.
private let blueprintEntry = """
    {"id": "gary-themes/blueprint", "source": "market", "theme": {"gary_theme": 2, "name": "Blueprint", "author": "someone", "description": "Cobalt drafting paper, white line, a red pencil. Square, monospace and compact.", "version": "1.0", "scheme": "dark", "colors": {"bg": "#0c2a5b", "accent": "#ff6b6b", "accent2": "#ffb0a8", "text": "#eef5ff", "muted": "#a9bfe3", "dim": "#7590bf", "ok": "#7ef0b0", "wait": "#c9b2ff", "err": "#ffb36b", "link": "#9fe6ff", "panel": "#0f3672", "glow": "#3f6fb8"}, "fonts": {"sans": "mono", "mono": "system", "display": "mono"}, "glass": {"opacity": 0.55, "blur": 0.0}, "radius": {"control": 0.0, "card": 0.0}, "pixels": {"glow": 0.0}, "background": {"image": "sheet.webp", "fit": "cover", "dim": 0.15, "blur": 0.0}, "layout": {"messages": "plain", "density": "compact"}, "buttons": {"style": "outline", "shape": "square"}, "css": "theme.css", "assets": ["sheet.webp"]}, "repo": "gary-themes/blueprint", "path": "", "sha": "342fd57dbfa11167f30a92dae87cf7e317d06359", "installed_at": "2026-12-10T11:52:14Z", "rev": "c9d73bc301173b05"}
    """

/// The first bytes of each kind of picture, then zeros (look.test.ts's `bytes`).
private func bytes(_ head: [UInt8]) -> Data {
    Data(head + [UInt8](repeating: 0, count: 16))
}

private let webp = Data("RIFF\0\0\0\0WEBPVP8 ".utf8)

@Suite("Themes, packages: schema 2 in the app")
struct ThemeSchemaTwoTests {
    @Test func takesAPackageAndKeepsItsChoices() throws {
        let theme = try #require(checkTheme(.object(package)))
        #expect(theme.schema == 2)
        var expected = ThemeLook()
        expected.image = "bg.webp"
        expected.fit = "tile"
        expected.dim = 0.35
        expected.blur = 4
        expected.messages = "plain"
        expected.density = "compact"
        expected.buttonStyle = "outline"
        expected.buttonShape = "pill"
        expected.css = "theme.css"
        expected.assets = ["bg.webp", "mark.png"]
        #expect(theme.look == expected)
        #expect(hasFiles(theme))
        #expect(restyles(theme))
        // and the copy the phone keeps reads back as the same theme
        #expect(checkTheme(theme.json) == theme)
    }

    @Test func givesARoundOneThemeGarysOwnChoicesAndNoFiles() {
        #expect(Theme.gary.look == .gary)
        #expect(!hasFiles(.gary))
        #expect(changedChoices(.gary).isEmpty)
        // a round-one theme goes back out exactly in the round-one shape
        #expect(Theme.gary.json["gary_theme"] == 1)
        #expect(Theme.gary.json["background"] == nil && Theme.gary.json["css"] == nil)
    }

    @Test func aSchemaTwoThemeWithGarysOwnEverythingIsGarysOwnLookColourForColour() throws {
        let own = try #require(checkTheme(garyAsPackage))
        #expect(own.schema == 2)
        #expect(own.looksLikeGary)
        #expect(palette(own) == palette(.gary))
        #expect(changedChoices(own).isEmpty)
        #expect(choicesLine(own) == "")
    }

    @Test func theChoicesThatDifferAreTheDesktopsRootAttributes() throws {
        let theme = try #require(checkTheme(.object(package)))
        #expect(
            changedChoices(theme) == [
                "data-messages": "plain", "data-density": "compact", "data-buttons": "outline", "data-shape": "pill",
                "data-bgfit": "tile",
            ])
        #expect(choicesLine(theme) == "a background picture · plain messages · compact · outline buttons · pill buttons")
        // a picture's fit only counts when there is a picture
        var object = package
        object["background"] = ["fit": "contain"]
        #expect(changedChoices(try #require(checkTheme(.object(object))))["data-bgfit"] == nil)
    }

    @Test func anyChoiceOfItsOwnMakesItNotGarysOwnLook() throws {
        // the desktop's sameAsDefault: anything of schema 2 that is not Gary's own counts
        var object = garyObject
        object["gary_theme"] = 2
        object["layout"] = ["density": "roomy"]
        #expect(try #require(checkTheme(.object(object))).looksLikeGary == false)
    }

    @Test(arguments: [
        ("a choice not on the list", packageWith("layout", ["messages": "cards"])),
        ("a key it does not know", packageWith("buttons", ["glow": "on"])),
        ("a dim too strong", packageWith("background", ["image": "bg.webp", "dim": 0.95])),
        ("a blur too large", packageWith("background", ["image": "bg.webp", "blur": 41])),
        ("a background picture not in assets", packageWith("background", ["image": "other.webp"])),
        ("a stylesheet not ending in .css", packageWith("css", "theme.txt")),
        ("a stylesheet in a folder", packageWith("css", "../theme.css")),
        ("an SVG picture", packageWith("assets", ["logo.svg"])),
        ("a picture listed twice", packageWith("assets", ["bg.webp", "bg.webp"])),
        ("a hidden file", packageWith("assets", [".bg.png"])),
        ("the theme itself as a file", packageWith("css", "gary-theme.json")),
        (
            "21 pictures",
            {
                var object = package
                object["assets"] = .array((0..<21).map { .string("p\($0).png") })
                object["background"] = [:]
                return JSONValue.object(object)
            }()
        ),
        // the phone's own: the same rules where JSON can say more than JavaScript lets through
        ("a dim given as text", packageWith("background", ["image": "bg.webp", "dim": "0.3"])),
        ("a dim that is true", packageWith("background", ["dim": true])),
        ("a choice that is a number", packageWith("buttons", ["shape": 1])),
        ("a group that is a list", packageWith("layout", ["plain"])),
        ("a stylesheet name in capitals", packageWith("css", "Theme.css")),
        ("a picture name with a slash", packageWith("assets", ["a/b.png"])),
        ("assets that are not a list", packageWith("assets", "bg.webp")),
        ("a schema 3", packageWith("gary_theme", 3)),
    ])
    func refuses(_ why: String, _ value: JSONValue) {
        #expect(checkTheme(value) == nil, "\(why)")
    }

    @Test func nullMeansNotGivenAsOnTheDesktop() throws {
        var object = garyObject
        object["gary_theme"] = 2
        object["css"] = .null
        object["assets"] = .null
        object["layout"] = .null
        let theme = try #require(checkTheme(.object(object)))
        #expect(theme.look == .gary)
    }

    @Test func aRealDaemonsPackageEntryReadsWithItsRev() throws {
        let entry = try JSONDecoder().decode(ThemeEntry.self, from: Data(blueprintEntry.utf8))
        let theme = try #require(entry.usable)
        #expect(entry.rev == "c9d73bc301173b05")
        #expect(theme.schema == 2 && theme.look.image == "sheet.webp" && theme.look.dim == 0.15)
        #expect(plainMessages(theme) && buttonDress(theme) == .outline)
        #expect(theme.look.buttonShape == "square" && theme.look.density == "compact")
        #expect(choicesLine(theme) == "a background picture · plain messages · compact · outline buttons · square buttons")
    }
}

@Suite("Themes, packages: pictures from Gary")
struct ThemePictureTests {
    @Test func takesAPictureWhoseFirstBytesAreWhatItSays() {
        #expect(themePictureType(bytes([0x89, 0x50, 0x4E, 0x47])) == "image/png")
        #expect(themePictureType(bytes([0xFF, 0xD8, 0xFF])) == "image/jpeg")
        #expect(themePictureType(webp) == "image/webp")
    }

    @Test func refusesAPictureThatIsNotOneAnSVGOrOneTooLarge() {
        #expect(themePictureType(Data("<svg/>".utf8)) == nil)
        #expect(themePictureType(Data("RIFF\0\0\0\0WAVEfmt ".utf8)) == nil)
        #expect(themePictureType(Data(repeating: 0, count: 2 * 1024 * 1024 + 1)) == nil)
        var big = bytes([0x89, 0x50, 0x4E, 0x47])
        big.append(Data(repeating: 0, count: 2 * 1024 * 1024))
        #expect(themePictureType(big) == nil)
        #expect(themePictureType(Data()) == nil)
        #expect(themePictureType(Data([0x89, 0x50])) == nil)
    }

    /// The third red team's Flicker: an animated PNG strobed the desktop. The phone draws only a
    /// first frame, but a theme's pictures are still, so one that is animated is not drawn at all.
    @Test func anAnimatedPictureIsNotStillInEitherFormatThatCanBeOne() {
        func chunk(_ kind: String, _ body: [UInt8]) -> [UInt8] {
            let n = UInt32(body.count)
            return [UInt8(n >> 24), UInt8(n >> 16 & 255), UInt8(n >> 8 & 255), UInt8(n & 255)] + Array(kind.utf8) + body + [0, 0, 0, 0]
        }
        let head: [UInt8] = [0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A] + chunk("IHDR", [0, 0, 0, 4, 0, 0, 0, 4, 8, 6, 0, 0, 0])
        let still = Data(head + chunk("IDAT", []) + chunk("IEND", []))
        #expect(themePictureIsStill(still))
        for frames in ["acTL", "fcTL", "fdAT"] {
            #expect(!themePictureIsStill(Data(head + chunk(frames, [0, 0, 0, 2, 0, 0, 0, 0]) + chunk("IDAT", []) + chunk("IEND", []))), "\(frames)")
        }
        #expect(!themePictureIsStill(Data(head + [0, 0, 0x27, 0x0F] + Array("IDAT".utf8))))  // runs past its end
        func riff(_ chunks: [UInt8]) -> Data {
            let n = UInt32(chunks.count + 4)
            return Data(Array("RIFF".utf8) + [UInt8(n & 255), UInt8(n >> 8 & 255), UInt8(n >> 16 & 255), UInt8(n >> 24)] + Array("WEBP".utf8) + chunks)
        }
        let vp8x: (UInt8) -> [UInt8] = { flags in Array("VP8X".utf8) + [10, 0, 0, 0, flags, 0, 0, 0, 3, 0, 0, 3, 0, 0] }
        #expect(themePictureIsStill(riff(vp8x(0x10))))
        #expect(!themePictureIsStill(riff(vp8x(0x02))))
        #expect(!themePictureIsStill(riff(vp8x(0x10) + Array("ANIM".utf8) + [6, 0, 0, 0, 0, 0, 0, 0, 0, 0])))
        #expect(themePictureIsStill(webp))
    }

    @Test func aKeptPictureReadsBackOnlyAsItWasWritten() throws {
        let wanted = ThemePictureWanted(id: "gary-themes/blueprint", rev: "c9d73bc301173b05", name: "sheet.webp")
        let kept = KeptPicture(key: wanted.key, data: webp)
        let back = try #require(KeptPicture.decode(kept.encoded))
        #expect(back == kept)
        #expect(KeptPicture.decode(nil) == nil)
        #expect(KeptPicture.decode(Data("12\nshort".utf8)) == nil)
        #expect(KeptPicture.decode(Data("no newline at all".utf8)) == nil)
        // a file changed by hand into something that is not a picture is not shown
        #expect(KeptPicture.decode(KeptPicture(key: "k", data: Data("<svg/>".utf8)).encoded) == nil)
        // another rev is another key
        #expect(ThemePictureWanted(id: wanted.id, rev: "0000000000000000", name: wanted.name).key != wanted.key)
    }
}

@Suite("Themes, packages: wearing one")
struct ThemePackageWearTests {
    private var blueprint: ThemeEntry {
        try! JSONDecoder().decode(ThemeEntry.self, from: Data(blueprintEntry.utf8))
    }

    @Test func followsTheListWithItsRevAndWantsItsPicture() throws {
        var wear = ThemeWear()
        #expect(wear.picture == nil)
        wear.follow(ThemeList(active: blueprint.id, schema: 2, themes: [blueprint]))
        #expect(wear.id == blueprint.id && wear.rev == "c9d73bc301173b05")
        #expect(wear.picture == ThemePictureWanted(id: blueprint.id, rev: "c9d73bc301173b05", name: "sheet.webp"))
        // a new rev (a file changed) is a change, even with the same JSON
        var newer = blueprint
        newer.rev = "d000000000000000"
        let changed = wear.follow(ThemeList(active: newer.id, schema: 2, themes: [newer]))
        #expect(changed)
        #expect(wear.picture?.rev == "d000000000000000")
    }

    @Test func theRevIsKeptForTheNextLaunchAndARoundOneCopyStaysAsItWas() throws {
        var wear = ThemeWear()
        wear.follow(ThemeList(active: blueprint.id, schema: 2, themes: [blueprint]))
        var next = ThemeWear()
        next.restore(wear.keptData)
        #expect(next == wear)
        #expect(next.picture?.key == wear.picture?.key)
        // a round-one theme is kept exactly as before: no rev
        var plain = ThemeWear()
        plain.apply("file/mine", .gary)
        let kept = try #require(plain.keptData)
        #expect(String(decoding: kept, as: UTF8.self).contains("\"rev\"") == false)
    }

    @Test func aPreviewOfAPackageGoesBackToTheThemeAndRevWornBefore() {
        var wear = ThemeWear()
        wear.follow(ThemeList(active: blueprint.id, schema: 2, themes: [blueprint]))
        wear.apply("a/other", .gary, preview: true)
        #expect(wear.picture == nil)
        wear.endPreview(nil)
        #expect(wear.id == blueprint.id && wear.rev == "c9d73bc301173b05" && wear.picture != nil)
    }

    @Test func aRevThatIsNotHexIsDropped() {
        #expect(cleanRev("c9d73bc301173b05") == "c9d73bc301173b05")
        #expect(cleanRev("../x") == "")
        #expect(cleanRev(String(repeating: "a", count: 65)) == "")
        #expect(cleanRev(nil) == "")
        var wear = ThemeWear()
        wear.apply("a/b", .gary, rev: "C9D7")
        #expect(wear.rev == "")
    }
}

@Suite("Themes, packages: the choices, natively")
struct ThemeChoiceTests {
    private func theme(_ change: (inout ThemeLook) -> Void) -> Theme {
        var theme = Theme.gary
        theme.schema = 2
        change(&theme.look)
        return theme
    }

    @Test func densityScalesThePhonesSpacesTheWayTheDesktopsNumbersScale() {
        // Gary's own: as the phone always had them
        for kind in Spacing.allCases { #expect(spaced(22, kind, .gary) == 22) }
        let compact = theme { $0.density = "compact" }
        let roomy = theme { $0.density = "roomy" }
        // the chat's messages: 22 apart at normal, as on the desktop (13 and 32 there)
        #expect(spaced(22, .messages, compact) == 13)
        #expect(spaced(22, .messages, roomy) == 32)
        // a tool row's 10: 6 / 9 / 12 on the desktop
        #expect(spaced(10, .toolRow, compact) == 7)
        #expect(spaced(10, .toolRow, roomy) == 13)
        // a session row's 8: 5 / 6 / 10 on the desktop
        #expect(spaced(8, .listRow, compact) == 7)
        #expect(spaced(8, .listRow, roomy) == 13)
        // the composer's 12: 10 / 14 / 18 on the desktop
        #expect(spaced(12, .composer, compact) == 9)
        #expect(spaced(12, .composer, roomy) == 15)
    }

    @Test func aButtonsCornerFollowsItsShape() {
        #expect(buttonCorner(10, .gary) == 10)
        var sharp = Theme.gary
        sharp.radiusControl = 5
        #expect(buttonCorner(10, sharp) == 5)
        #expect(buttonCorner(10, theme { $0.buttonShape = "pill" }) == 999)
        #expect(buttonCorner(10, theme { $0.buttonShape = "square" }) == 0)
    }

    @Test func buttonsAreDressedAsTheThemeSays() {
        #expect(buttonDress(.gary) == .glass)
        #expect(buttonDress(theme { $0.buttonStyle = "solid" }) == .solid)
        #expect(buttonDress(theme { $0.buttonStyle = "outline" }) == .outline)
        #expect(!plainMessages(.gary))
        #expect(plainMessages(theme { $0.messages = "plain" }))
    }

    @Test func onlyAGaryOfAPI27SendsAThemesFiles() {
        #expect(!hasThemeFiles(nil))
        #expect(!hasThemeFiles(26))
        #expect(hasThemeFiles(27))
        #expect(phoneThemeReach.contains("desktop app and the web UI"))
        #expect(!phoneThemeReach.contains("\u{2014}"))
    }
}

@Suite("Themes, packages: the marketplace and the routes")
struct ThemePackageRouteTests {
    private func market(_ text: String) throws -> MarketTheme {
        try JSONDecoder().decode(MarketTheme.self, from: Data(text.utf8))
    }

    private func item(_ theme: String, installed: Bool, update: Bool, hasCss: Bool) -> String {
        #"{"id": "gary-themes/x", "repo": "gary-themes/x", "path": "", "sha": "5fcf63181ef0a1c2fb00ff022246b1b5dc92ace7", "theme": \#(theme), "installs": 3, "installed": \#(installed), "update": \#(update), "has_css": \#(hasCss)}"#
    }

    private var blueprintTheme: String {
        String(decoding: try! JSONEncoder().encode(json(blueprintEntry)["theme"]!), as: UTF8.self)
    }

    @Test func previewsAPackageTheWayItsPictureCanReachThePhone() throws {
        // no picture (a stylesheet only, like Folio): worn from the marketplace's JSON
        let folio = try market(item(String(decoding: try JSONEncoder().encode(JSONValue.object(garyObject)), as: UTF8.self), installed: false, update: false, hasCss: true))
        #expect(folio.hasCss && folio.restylesLayout)
        #expect(marketPreview(folio) == .wear)
        // a picture: Gary fetches it at install, so it is installed first and removed on Back
        #expect(marketPreview(try market(item(blueprintTheme, installed: false, update: false, hasCss: true))) == .install(temporary: true))
        // installed at this commit: the installed one is worn, its picture is on Gary
        #expect(marketPreview(try market(item(blueprintTheme, installed: true, update: false, hasCss: true))) == .wearInstalled)
        // installed at another commit: the new one is installed and stays
        #expect(marketPreview(try market(item(blueprintTheme, installed: true, update: true, hasCss: true))) == .install(temporary: false))
        // an older marketplace answer without has_css still reads, as no stylesheet
        let old = try market(#"{"id": "a/b", "theme": null}"#)
        #expect(!old.hasCss && !old.restylesLayout)
    }

    @Test func fetchesAThemesPictureFromGaryAndChecksIt() async throws {
        let transport = FakeTransport()
        let path = "GET /v1/themes/asset?id=gary-themes%2Fblueprint&name=sheet.webp"
        transport.answer(path, data: webp)
        let client = makeClient(transport)
        #expect(try await client.themePicture("gary-themes/blueprint", name: "sheet.webp") == webp)
        // the id goes as one query value, its slash encoded
        #expect(transport.requests[0].url?.absoluteString == "https://gary.test/v1/themes/asset?id=gary-themes%2Fblueprint&name=sheet.webp")
        // what is not a picture is refused, whatever Gary said
        transport.answer(path, data: Data("<svg onload=x/>".utf8))
        await #expect(throws: ThemeProblem("sheet.webp is not the picture the theme says.")) {
            _ = try await client.themePicture("gary-themes/blueprint", name: "sheet.webp")
        }
        // the route's own refusal, in Gary's words
        transport.answer(path, status: 404, json: #"{"error": "That theme has no such file."}"#)
        do {
            _ = try await client.themePicture("gary-themes/blueprint", name: "sheet.webp")
            Issue.record("a missing file was taken")
        } catch {
            #expect(ThemeProblem.of(error).message == "That theme has no such file.")
            #expect(ThemeProblem.of(error).status == 404)
        }
    }
}
