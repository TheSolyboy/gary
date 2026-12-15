import Foundation

// Themes (docs/themes.md): the active theme of the Gary the phone is connected to, turned into
// the colours, fonts, glass and corners the app draws with. A port of the desktop's
// apps/desktop/src/lib/theme.ts (the shape check, the palette, applying and previewing) and the
// logic of its screens/Themes.tsx; GaryTests/ThemeTests.swift carries their test cases, so the
// two cannot drift.
//
// A theme is data: twelve colours, three font choices from a fixed list and a few numbers, made
// whole and checked by the daemon (gary/themes/schema.py). It is checked again here for shape
// (hex colours, numbers in range, fonts from the list) before anything uses it. Every colour the
// app draws with is a token: the twelve theme colours, and DERIVED ones that are Gary's exact
// colour in his own theme and a mix of two anchors in any other (`hi` towards the text, `lo`
// towards the ground, so a light theme works). KEPT colours keep their hue in every theme.

/// A colour as 0 to 255 red, green and blue.
public struct RGB: Sendable, Equatable, Hashable, CustomStringConvertible {
    public var r: Int
    public var g: Int
    public var b: Int

    public init(_ r: Int, _ g: Int, _ b: Int) {
        self.r = r
        self.g = g
        self.b = b
    }

    /// "#rrggbb" (checked by the caller).
    public init(hex: String) {
        let value = UInt32(hex.dropFirst(), radix: 16) ?? 0
        self.init(Int((value >> 16) & 0xFF), Int((value >> 8) & 0xFF), Int(value & 0xFF))
    }

    public var hex: String {
        "#" + [r, g, b].map { component in
            let text = String(max(0, min(255, component)), radix: 16)
            return text.count == 1 ? "0" + text : text
        }.joined()
    }

    public var description: String { hex }

    /// `share` of `other` into this one, rounded like the desktop's mixRgb.
    public func mixed(with other: RGB, _ share: Double) -> RGB {
        func mix(_ a: Int, _ b: Int) -> Int { Int((Double(a) + Double(b - a) * share).rounded(.toNearestOrAwayFromZero)) }
        return RGB(mix(r, other.r), mix(g, other.g), mix(b, other.b))
    }

    /// WCAG relative luminance, as schema.py works it out.
    public var luminance: Double {
        func channel(_ value: Int) -> Double {
            let c = Double(value) / 255
            return c <= 0.03928 ? c / 12.92 : pow((c + 0.055) / 1.055, 2.4)
        }
        return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)
    }

    /// WCAG contrast ratio of two colours, 1 to 21.
    public func contrast(_ other: RGB) -> Double {
        let (x, y) = (luminance, other.luminance)
        return (max(x, y) + 0.05) / (min(x, y) + 0.05)
    }

    public static let white = RGB(255, 255, 255)
    public static let black = RGB(0, 0, 0)
}

/// One theme, checked: the shape `GET /v1/themes` and the marketplace send (schema.py's whole
/// theme, every default filled in).
public struct Theme: Sendable, Equatable {
    public struct Colors: Sendable, Equatable {
        public var bg, accent, accent2, text, muted, dim, ok, wait, err, link, panel, glow: String

        public init(
            bg: String, accent: String, accent2: String, text: String, muted: String, dim: String, ok: String,
            wait: String, err: String, link: String, panel: String, glow: String
        ) {
            self.bg = bg
            self.accent = accent
            self.accent2 = accent2
            self.text = text
            self.muted = muted
            self.dim = dim
            self.ok = ok
            self.wait = wait
            self.err = err
            self.link = link
            self.panel = panel
            self.glow = glow
        }

        public static let keys = [
            "bg", "accent", "accent2", "text", "muted", "dim", "ok", "wait", "err", "link", "panel", "glow",
        ]

        public subscript(key: String) -> String {
            get {
                switch key {
                case "bg": bg
                case "accent": accent
                case "accent2": accent2
                case "text": text
                case "muted": muted
                case "dim": dim
                case "ok": ok
                case "wait": wait
                case "err": err
                case "link": link
                case "panel": panel
                default: glow
                }
            }
            set {
                switch key {
                case "bg": bg = newValue
                case "accent": accent = newValue
                case "accent2": accent2 = newValue
                case "text": text = newValue
                case "muted": muted = newValue
                case "dim": dim = newValue
                case "ok": ok = newValue
                case "wait": wait = newValue
                case "err": err = newValue
                case "link": link = newValue
                case "panel": panel = newValue
                default: glow = newValue
                }
            }
        }
    }

    public var name: String
    public var author: String
    public var description: String
    public var version: String
    /// "dark" or "light".
    public var scheme: String
    public var colors: Colors
    /// sans: jakarta, system, serif or mono; mono: geist or system; display: doto, mono or sans.
    public var sans: String
    public var mono: String
    public var display: String
    public var glassOpacity: Double
    public var glassBlur: Double
    public var radiusControl: Double
    public var radiusCard: Double
    public var pixelsGlow: Double
    /// 1: the first round (JSON only); 2: a package (`look` filled in from the theme).
    public var schema = 1
    /// What schema 2 adds: the background picture, the structured choices, the stylesheet and
    /// pictures. Gary's own on a round-one theme.
    public var look = ThemeLook.gary

    public var isLight: Bool { scheme == "light" }

    /// Gary's own theme: gary/themes/schema.py default_theme(), and docs/design/STYLE.md.
    public static let gary = Theme(
        name: "Gary", author: "Gary", description: "Warm glass over a dark ground, orange accent.", version: "1.0",
        scheme: "dark",
        colors: Colors(
            bg: "#0d0a08", accent: "#f2902b", accent2: "#ffb35c", text: "#efe9e3", muted: "#9a9089",
            dim: "#6d655f", ok: "#5bd68a", wait: "#8f78f0", err: "#ff7a66", link: "#6cb1ff", panel: "#281e18",
            glow: "#c9701f"),
        sans: "jakarta", mono: "geist", display: "doto", glassOpacity: 0.55, glassBlur: 22, radiusControl: 10,
        radiusCard: 14, pixelsGlow: 1)

    public static let fonts: [String: [String]] = [
        "sans": ["jakarta", "system", "serif", "mono"],
        "mono": ["geist", "system"],
        "display": ["doto", "mono", "sans"],
    ]

    /// (group, key, lowest, highest), schema.py's NUMBERS.
    static let numbers: [(String, String, Double, Double)] = [
        ("glass", "opacity", 0, 1), ("glass", "blur", 0, 40),
        ("radius", "control", 0, 16), ("radius", "card", 0, 24),
        ("pixels", "glow", 0, 1),
    ]

    /// The theme as JSON again, in the daemon's shape (for the memory picture and the phone's
    /// own copy): a round-one theme exactly as in round one, a schema 2 theme in full.
    public var json: JSONValue {
        var colours: [String: JSONValue] = [:]
        for key in Colors.keys { colours[key] = .string(colors[key]) }
        var object: [String: JSONValue] = [
            "gary_theme": .number(Double(schema)), "name": .string(name), "author": .string(author),
            "description": .string(description), "version": .string(version), "scheme": .string(scheme),
            "colors": .object(colours),
            "fonts": .object(["sans": .string(sans), "mono": .string(mono), "display": .string(display)]),
            "glass": .object(["opacity": .number(glassOpacity), "blur": .number(glassBlur)]),
            "radius": .object(["control": .number(radiusControl), "card": .number(radiusCard)]),
            "pixels": .object(["glow": .number(pixelsGlow)]),
        ]
        if schema == 2 {
            object["background"] = .object([
                "image": .string(look.image), "fit": .string(look.fit), "dim": .number(look.dim),
                "blur": .number(look.blur),
            ])
            object["layout"] = .object(["messages": .string(look.messages), "density": .string(look.density)])
            object["buttons"] = .object(["style": .string(look.buttonStyle), "shape": .string(look.buttonShape)])
            object["css"] = .string(look.css)
            object["assets"] = .array(look.assets.map { .string($0) })
        }
        return .object(object)
    }

    /// Everything that changes the look is Gary's own (his exact colours are used then). The
    /// desktop's sameAsDefault: schema 2's part counts too.
    public var looksLikeGary: Bool {
        let d = Theme.gary
        return scheme == d.scheme && colors == d.colors && sans == d.sans && mono == d.mono && display == d.display
            && glassOpacity == d.glassOpacity && glassBlur == d.glassBlur && radiusControl == d.radiusControl
            && radiusCard == d.radiusCard && pixelsGlow == d.pixelsGlow && look == .gary
    }
}

/// What schema 2 adds to a theme (docs/themes.md, the desktop's ThemeLook): a background picture
/// under a veil of the ground colour, the structured choices, the stylesheet and the pictures.
/// The phone wears the picture and the choices; the stylesheet is for the desktop and the web.
public struct ThemeLook: Sendable, Equatable {
    /// The background picture's file name (one of `assets`), "" for none.
    public var image = ""
    /// cover, contain or tile.
    public var fit = "cover"
    /// The veil of the ground colour over the picture, 0 to 0.9.
    public var dim = 0.0
    /// How much the picture is blurred, 0 to 40.
    public var blur = 0.0
    /// plain or bubbles (your messages in glass bubbles: Gary's own).
    public var messages = "bubbles"
    /// compact, normal or roomy.
    public var density = "normal"
    /// glass, solid or outline.
    public var buttonStyle = "glass"
    /// round (the theme's corners), pill or square.
    public var buttonShape = "round"
    /// The stylesheet's file name, "" for none.
    public var css = ""
    /// The pictures' file names.
    public var assets: [String] = []

    public init() {}

    /// Gary's own look for everything schema 2 adds.
    public static let gary = ThemeLook()

    /// Schema 2's choices, each (group, key, options), the default first only where Gary's own is
    /// the first (the desktop's CHOICES).
    public static let choices: [(group: String, key: String, options: [String])] = [
        ("background", "fit", ["cover", "contain", "tile"]),
        ("layout", "messages", ["plain", "bubbles"]),
        ("layout", "density", ["compact", "normal", "roomy"]),
        ("buttons", "style", ["glass", "solid", "outline"]),
        ("buttons", "shape", ["round", "pill", "square"]),
    ]
}

/// Text of at most `most` characters (counted as JavaScript counts them), or nil.
private func text(_ value: JSONValue?, _ most: Int) -> String? {
    guard let value = value?.stringValue, value.utf16.count <= most else { return nil }
    return value
}

private func isHexColour(_ value: String) -> Bool {
    let scalars = Array(value.unicodeScalars)
    guard scalars.count == 7, scalars[0] == "#" else { return false }
    return scalars.dropFirst().allSatisfy { ("0"..."9").contains($0) || ("a"..."f").contains($0) || ("A"..."F").contains($0) }
}

/// A file of a package: lower case, no folders, nothing hidden (schema.py's file names, the
/// desktop's FILE_NAME), never the theme's own JSON.
public func isThemeFileName(_ value: String) -> Bool {
    let scalars = Array(value.unicodeScalars)
    guard (1...64).contains(scalars.count), !value.contains(".."), value != "gary-theme.json" else { return false }
    func plain(_ c: Unicode.Scalar) -> Bool { ("a"..."z").contains(c) || ("0"..."9").contains(c) }
    return plain(scalars[0]) && scalars.dropFirst().allSatisfy { plain($0) || $0 == "." || $0 == "_" || $0 == "-" }
}

/// A picture's file name: PNG, JPEG or WebP by its ending (no SVG).
private func isPictureName(_ value: String) -> Bool {
    isThemeFileName(value)
        && (value.hasSuffix(".png") || value.hasSuffix(".jpg") || value.hasSuffix(".jpeg") || value.hasSuffix(".webp"))
}

/// A value that is there and not null (JavaScript's `value ?? fallback`).
private func given(_ value: JSONValue?) -> JSONValue? {
    guard let value, !value.isNull else { return nil }
    return value
}

/// Schema 2's part of a theme, checked; nil when anything in it is off (the desktop's
/// checkLook: a choice not on the list, a key it does not know, a number out of range, a
/// background picture not among the assets, a stylesheet or picture name that is not a plain file).
func checkLook(_ value: JSONValue) -> ThemeLook? {
    let assetValues = given(value["assets"]) ?? .array([])
    guard let assetList = assetValues.arrayValue, assetList.count <= 20 else { return nil }
    var assets: [String] = []
    for item in assetList {
        guard let name = item.stringValue, isPictureName(name), !assets.contains(name) else { return nil }
        assets.append(name)
    }
    guard let css = (given(value["css"]) ?? .string("")).stringValue else { return nil }
    if !css.isEmpty && !(isThemeFileName(css) && css.hasSuffix(".css")) { return nil }
    var look = ThemeLook()
    look.css = css
    look.assets = assets
    for group in ["background", "layout", "buttons"] {
        guard let fields = (given(value[group]) ?? .object([:])).objectValue else { return nil }
        for (key, choice) in fields {
            if let options = ThemeLook.choices.first(where: { $0.group == group && $0.key == key })?.options {
                guard let picked = choice.stringValue, options.contains(picked) else { return nil }
                switch key {
                case "fit": look.fit = picked
                case "messages": look.messages = picked
                case "density": look.density = picked
                case "style": look.buttonStyle = picked
                default: look.buttonShape = picked
                }
            } else if group == "background" && (key == "dim" || key == "blur") {
                let high = key == "dim" ? 0.9 : 40
                // a bool is not a number here, as in JavaScript's typeof
                guard case .number(let n) = choice, n.isFinite, n >= 0, n <= high else { return nil }
                if key == "dim" { look.dim = n } else { look.blur = n }
            } else if group == "background" && key == "image" {
                guard let picture = choice.stringValue, picture.isEmpty || assets.contains(picture) else { return nil }
                look.image = picture
            } else {
                return nil
            }
        }
    }
    return look
}

/// A theme as the daemon sends it, checked for shape: every colour a hex colour, every number a
/// finite number in its range, every font from the list, and for a schema 2 theme its package
/// part (checkLook). Returns a clean copy, or nil. The same rules as the desktop's checkTheme().
/// A name or an author that passes for Gary (ThemeNames.swift) is refused too, as the daemon
/// refuses it; only Gary's own theme (`builtin`) may carry the name.
public func checkTheme(_ value: JSONValue?, builtin: Bool = false) -> Theme? {
    guard let value, value.objectValue != nil, let schema = value["gary_theme"]?.numberValue,
        schema == 1 || schema == 2
    else { return nil }
    let look: ThemeLook
    if schema == 2 {
        guard let checked = checkLook(value) else { return nil }
        look = checked
    } else {
        look = .gary
    }
    let missingOrNull = { (key: String) -> JSONValue? in
        guard let found = value[key], !found.isNull else { return nil }
        return found
    }
    guard let name = text(value["name"], 40), !name.isEmpty,
        let author = text(value["author"], 40),
        let description = text(missingOrNull("description") ?? .string(""), 140),
        let version = text(missingOrNull("version") ?? .string("1.0"), 14)
    else { return nil }
    if !builtin, themeNameProblem(name: name, author: author) != nil { return nil }
    guard let scheme = value["scheme"]?.stringValue, scheme == "dark" || scheme == "light" else { return nil }
    guard let colours = value["colors"]?.objectValue, let fonts = value["fonts"]?.objectValue else { return nil }
    var clean = Theme.gary.colors
    for key in Theme.Colors.keys {
        guard let colour = colours[key]?.stringValue, isHexColour(colour) else { return nil }
        clean[key] = colour.lowercased()
    }
    var chosen: [String: String] = [:]
    for (key, allowed) in Theme.fonts {
        guard let choice = fonts[key]?.stringValue, allowed.contains(choice) else { return nil }
        chosen[key] = choice
    }
    var numbers: [String: Double] = [:]
    for (group, key, low, high) in Theme.numbers {
        guard let given = value[group]?.objectValue, let n = given[key]?.numberValue, n.isFinite, n >= low, n <= high
        else { return nil }
        numbers[group + "." + key] = n
    }
    // a theme the daemon would refuse for its colours is refused here too, and the scheme must be
    // the one its ground gives (the anchors the app's own text is made from follow it)
    guard colourErrors(clean).isEmpty, scheme == (RGB(hex: clean.bg).luminance > 0.4 ? "light" : "dark") else {
        return nil
    }
    return Theme(
        name: name, author: author, description: description, version: version, scheme: scheme, colors: clean,
        sans: chosen["sans"] ?? "jakarta", mono: chosen["mono"] ?? "geist", display: chosen["display"] ?? "doto",
        glassOpacity: numbers["glass.opacity"] ?? 0.55, glassBlur: numbers["glass.blur"] ?? 22,
        radiusControl: numbers["radius.control"] ?? 10, radiusCard: numbers["radius.card"] ?? 14,
        pixelsGlow: numbers["pixels.glow"] ?? 1, schema: Int(schema), look: look)
}

// --- the colours' own checks (gary/themes/schema.py) -------------------------------------------------

/// Text must stay readable on the window's ground (schema.py CONTRAST): (front, back, least).
public let themeContrast: [(front: String, back: String, least: Double)] = [
    ("text", "bg", 4.5), ("muted", "bg", 3.0), ("accent", "bg", 2.5), ("err", "bg", 3.0),
]
/// ... and on every card's ground: `panel` over `bg` at every twentieth (schema.py CARD_CONTRAST).
public let cardContrast: [(front: String, least: Double)] = [
    ("text", 4.5), ("muted", 3.0), ("accent", 2.5), ("accent2", 3.0), ("err", 3.0),
]
public let cardSteps = 20

/// `share` of b into a, rounded as schema.py's mix rounds (Python's round: halves to even).
public func schemaMix(_ a: RGB, _ b: RGB, _ share: Double) -> RGB {
    func mix(_ x: Int, _ y: Int) -> Int {
        Int((Double(x) * (1 - share) + Double(y) * share).rounded(.toNearestOrEven))
    }
    return RGB(mix(a.r, b.r), mix(a.g, b.g), mix(a.b, b.b))
}

/// What schema.py's validate says about a theme's filled-in colours, word for word, in its order
/// ([] when they pass): each colour on the window's ground, the text going the other way from
/// the ground, and each colour on every card's ground.
public func colourErrors(_ colors: Theme.Colors) -> [String] {
    func rgb(_ key: String) -> RGB { RGB(hex: colors[key]) }
    func number(_ value: Double) -> String { String(format: "%.1f", value) }
    var errors: [String] = []
    for (front, back, least) in themeContrast {
        let ratio = rgb(front).contrast(rgb(back))
        if ratio < least {
            errors.append(
                "colors.\(front): too close to colors.\(back) to read (contrast \(number(ratio)), needs \(least))")
        }
    }
    let light = rgb("bg").luminance > 0.4
    let textLighter = rgb("text").luminance > rgb("bg").luminance
    if textLighter == light {
        errors.append(
            light
                ? "colors.text: must be darker than colors.bg on a light ground"
                : "colors.text: must be lighter than colors.bg on a dark ground")
    }
    for (front, least) in cardContrast {
        var worst = Double.infinity
        var worstStep = 0
        for step in 0...cardSteps {
            let ground = schemaMix(rgb("bg"), rgb("panel"), Double(step) / Double(cardSteps))
            let ratio = rgb(front).contrast(ground)
            if ratio < worst {
                worst = ratio
                worstStep = step
            }
        }
        if worst < least {
            errors.append(
                "colors.\(front): too close to a card's ground (colors.panel at \(worstStep * 100 / cardSteps)% over "
                    + "colors.bg) to read (contrast \(number(worst)), needs \(least))")
        }
    }
    return errors
}

/// Whether a theme carries files the app has to fetch (a stylesheet or a background picture),
/// the desktop's hasFiles.
public func hasFiles(_ theme: Theme?) -> Bool {
    guard let theme else { return false }
    return !theme.look.css.isEmpty || !theme.look.image.isEmpty
}

/// Whether a theme restyles the layout (it has a stylesheet): the desktop and the web UI wear
/// that, the phone does not.
public func restyles(_ theme: Theme?) -> Bool {
    !(theme?.look.css.isEmpty ?? true)
}

/// The structured choices that are not Gary's own, by the desktop's root attribute names
/// (lib/theme.ts rootAttributes): what the phone draws differently for this theme.
public func changedChoices(_ theme: Theme) -> [String: String] {
    let look = theme.look
    let d = ThemeLook.gary
    var out: [String: String] = [:]
    if look.messages != d.messages { out["data-messages"] = look.messages }
    if look.density != d.density { out["data-density"] = look.density }
    if look.buttonStyle != d.buttonStyle { out["data-buttons"] = look.buttonStyle }
    if look.buttonShape != d.buttonShape { out["data-shape"] = look.buttonShape }
    if !look.image.isEmpty && look.fit != d.fit { out["data-bgfit"] = look.fit }
    return out
}

/// The choices a theme makes, in words for its card ("plain messages · compact · outline
/// buttons · square buttons · a background picture"), or "" when it makes none.
public func choicesLine(_ theme: Theme) -> String {
    let look = theme.look
    var words: [String] = []
    if !look.image.isEmpty { words.append("a background picture") }
    if look.messages != ThemeLook.gary.messages { words.append(look.messages + " messages") }
    if look.density != ThemeLook.gary.density { words.append(look.density) }
    if look.buttonStyle != ThemeLook.gary.buttonStyle { words.append(look.buttonStyle + " buttons") }
    if look.buttonShape != ThemeLook.gary.buttonShape { words.append(look.buttonShape + " buttons") }
    return words.joined(separator: " · ")
}

// --- the palette ---------------------------------------------------------------------------------

/// The theme colours' own tokens (the desktop's names).
public let baseTokens: [(token: String, key: String)] = [
    ("bg", "bg"), ("o", "accent"), ("o2", "accent2"), ("txt", "text"), ("mut", "muted"), ("dim", "dim"),
    ("ok", "ok"), ("wait", "wait"), ("err", "err"), ("link", "link"), ("panel", "panel"), ("glow", "glow"),
]

/// A token made from two anchors: exactly `value` in Gary's own theme, `share` of b into a in any
/// other.
public struct DerivedToken: Sendable {
    public let value: String
    public let a: String
    public let b: String
    public let share: Double
}

private func d(_ value: String, _ a: String, _ b: String, _ share: Double) -> DerivedToken {
    DerivedToken(value: value, a: a, b: b, share: share)
}

/// The desktop's DERIVED table (lib/theme.ts), the same values and shares.
public let derivedTokens: [String: DerivedToken] = [
    "txt-soft": d("#d6cabf", "txt", "mut", 0.349),
    "txt-warm": d("#e8dccf", "txt", "glow", 0.106),
    "txt-low": d("#c9bfb7", "txt", "mut", 0.47),
    "txt-rail": d("#cfc4ba", "txt", "mut", 0.417),
    "txt-ph": d("#a3978d", "txt", "mut", 0.925),
    "txt-pill": d("#d8cdc3", "txt", "mut", 0.315),
    "txt-greet": d("#dccfc3", "txt", "mut", 0.293),
    "txt-list": d("#d9cfc6", "txt", "mut", 0.292),
    "txt-md": d("#e6ddd4", "txt", "mut", 0.137),
    "txt-bub": d("#f6efe8", "txt", "hi", 0.252),
    "txt-hi": d("#f1ece6", "txt", "hi", 0.119),
    "txt-step": d("#bfb3a8", "txt", "mut", 0.611),
    "txt-art": d("#b9aca0", "txt", "mut", 0.69),
    "txt-js": d("#cdb9a6", "txt", "mut", 0.544),
    "txt-ask": d("#ead6cc", "txt", "err", 0.174),
    "txt-todo": d("#fff3ea", "o2", "hi", 0.866),
    "cwin-txt": d("#a8a29b", "txt", "dim", 0.543),
    "seg-on": d("#f4efe9", "txt", "hi", 0.249),
    "gen-end": d("#d9d3cd", "txt", "dim", 0.168),
    "on-hi": d("#1b1714", "bg", "dim", 0.142),
    "o-deep": d("#e5781a", "o", "glow", 0.528),
    "o-end": d("#ef8a24", "o", "glow", 0.14),
    "o-text": d("#ffbf7a", "o2", "hi", 0.179),
    "o-code": d("#ffcf99", "o2", "hi", 0.373),
    "o-pale": d("#ffd2a0", "o2", "hi", 0.416),
    "o-pale2": d("#ffd2a1", "o2", "hi", 0.421),
    "o-pale3": d("#ffd29e", "o2", "hi", 0.405),
    "o-knob": d("#ffe2c2", "o2", "hi", 0.624),
    "o-dot": d("#b9671f", "panel", "glow", 0.899),
    "o-umber": d("#a95c1b", "bg", "glow", 0.824),
    "o-ember": d("#c2621c", "bg", "glow", 0.939),
    "o-flare": d("#ffaa50", "o", "o2", 0.762),
    "o-line": d("#f2a05a", "o", "o2", 0.754),
    "o-done": d("#ffe0a6", "o2", "hi", 0.479),
    "o-ring": d("#ffc88c", "o2", "hi", 0.291),
    "o-spark": d("#fff3e4", "o2", "hi", 0.836),
    "o-nebula": d("#ff9a3d", "o", "o2", 0.369),
    "tint": d("#ffecdc", "o", "hi", 0.834),
    "tint2": d("#ffdcc0", "o", "hi", 0.7),
    "hl": d("#fff0e1", "o2", "white", 0.814),
    "hl-act": d("#ffc896", "o2", "white", 0.342),
    "on-o": d("#1d1007", "o", "ink", 0.881),
    "on-logo": d("#1a1006", "o", "ink", 0.891),
    "ramp0": d("#78340e", "glow", "lo", 0.436),
    "ramp1": d("#a04c14", "glow", "lo", 0.234),
    "ramp2": d("#c2621c", "glow", "lo", 0.057),
    "wave3": d("#6e3410", "glow", "lo", 0.473),
    "use1": d("#5c3216", "bg", "glow", 0.416),
    "use2": d("#94501d", "bg", "glow", 0.713),
    "use3": d("#d27424", "glow", "o", 0.196),
    "haze0": d("#5a2a10", "night", "glow", 0.387),
    "haze1": d("#3a1e0f", "night", "glow", 0.23),
    "haze2": d("#1e120b", "night", "glow", 0.088),
    "haze-flat": d("#5a2a10", "bg", "glow", 0.387),
    "err-text": d("#ffab9c", "err", "hi", 0.36),
    "err-soft": d("#ffc4b8", "err", "hi", 0.545),
    "err-pale": d("#ffd0c6", "err", "hi", 0.636),
    "err-mid": d("#ff8a7a", "err", "hi", 0.126),
    "ok-text": d("#8fe3ae", "ok", "hi", 0.314),
    "ok-pale": d("#c4f0d4", "ok", "hi", 0.637),
    "ok-flow": d("#78f0a5", "ok", "hi", 0.212),
    "wait-text": d("#bfb2ff", "wait", "hi", 0.433),
    "glass2": d("#18120e", "bg", "panel", 0.399),
    "deep": d("#080605", "bg", "lo", 0.387),
    "deeper": d("#050302", "bg", "lo", 0.667),
    "sunk": d("#0a0806", "bg", "lo", 0.225),
    "well": d("#140f0c", "bg", "panel", 0.255),
    "tip-end": d("#1c1510", "bg", "panel", 0.544),
    "tip-top": d("#2c211a", "panel", "txt", 0.015),
    "greet-bg": d("#140e0a", "bg", "panel", 0.217),
    "side-bg": d("#1a130e", "bg", "panel", 0.453),
    "pane-bg": d("#140f0b", "bg", "panel", 0.243),
    "hint-bg": d("#14100c", "bg", "panel", 0.269),
    "stage-bg": d("#18100b", "bg", "panel", 0.336),
    "hold-bg": d("#120d09", "bg", "panel", 0.152),
    "quiffy-bg": d("#16100c", "bg", "panel", 0.308),
    "art-bg": d("#120d0a", "bg", "panel", 0.164),
    "pop-top": d("#2a1f19", "panel", "txt", 0.007),
    "pop-end": d("#1a130f", "bg", "panel", 0.464),
    "cfocus": d("#0f0d0c", "bg", "dim", 0.032),
    "art-kind": d("#17110d", "bg", "panel", 0.354),
    "cwin": d("#2b2622", "bg", "dim", 0.307),
    "ctabs": d("#171412", "bg", "txt", 0.045),
    "idle": d("#4a423c", "panel", "dim", 0.502),
]

/// Colours only the phone has had, in the same form (shares fitted to Gary's own colours like the
/// desktop's): the phone's error red, the text on its orange and white buttons, the brightest step of its
/// glow, the voice wave's deepest step and the text flight's warm steps.
public let phoneTokens: [String: DerivedToken] = [
    "err-ui": d("#f06a4f", "err", "lo", 0.103),
    "on-btn": d("#1a120c", "o", "ink", 0.866),
    "on-white": d("#1a120c", "bg", "dim", 0.089),
    "glow-hot": d("#e2801f", "glow", "o", 0.452),
    "voice-deep": d("#8c4214", "glow", "lo", 0.335),
    "flight1": d("#f0d3b5", "txt", "o", 0.25),
    "flight2": d("#f1bd87", "txt", "o", 0.5),
    "flight3": d("#f2a659", "txt", "o", 0.75),
]

/// Fixed on purpose: the memory types and the code highlighting keep their hues in every theme.
public let keptTokens: [String: String] = [
    "mem-exp": "#f2902b",
    "mem-world": "#e8cfa0",
    "mem-obs": "#5fbfae",
    "mem-exp-text": "#ffbf7a",
    "mem-obs-text": "#8fd6c9",
    "syn-str": "#c8e3a0",
    "syn-type": "#d9a3ff",
    "syn-title": "#f6d7b0",
]

/// The anchors: the twelve colours, towards the text (`hi`), towards the ground (`lo`), shadows
/// (`shade`), text on the accent (`ink`) and the 3D memory picture's ground (`night`).
func anchors(_ theme: Theme) -> [String: RGB] {
    var c: [String: RGB] = [:]
    for (token, key) in baseTokens { c[token] = RGB(hex: theme.colors[key]) }
    let light = theme.isLight
    let accent = c["o"]!
    c["hi"] = light ? c["txt"]! : .white
    c["lo"] = light ? .white : .black
    c["white"] = .white
    c["black"] = .black
    c["shade"] = light ? c["bg"]!.mixed(with: c["txt"]!, 0.45) : .black
    c["ink"] = accent.contrast(.black) >= accent.contrast(.white) ? .black : .white
    c["night"] = light ? c["txt"]!.mixed(with: .black, 0.3) : c["bg"]!
    return c
}

/// A kept colour on this ground: as it is, or darker (lighter on a dark one) until it reads.
public func readable(_ colour: RGB, on ground: RGB, least: Double = 3) -> RGB {
    var out = colour
    let towards: RGB = ground.luminance > 0.4 ? .black : .white
    var step = 1
    while step <= 20 && out.contrast(ground) < least {
        out = colour.mixed(with: towards, Double(step) * 0.05)
        step += 1
    }
    return out
}

/// Every colour token of a theme. `exact`: Gary's own colours as they are (his theme only).
public func palette(_ theme: Theme, exact: Bool? = nil) -> [String: RGB] {
    let own = exact ?? theme.looksLikeGary
    let a = anchors(theme)
    var out: [String: RGB] = [:]
    for (token, _) in baseTokens { out[token] = a[token] }
    for token in ["hi", "lo", "shade", "night"] { out[token] = a[token] }
    for table in [derivedTokens, phoneTokens] {
        for (token, mix) in table {
            out[token] = own ? RGB(hex: mix.value) : a[mix.a]!.mixed(with: a[mix.b]!, mix.share)
        }
    }
    for (token, value) in keptTokens {
        out[token] = theme.isLight ? readable(RGB(hex: value), on: a["bg"]!) : RGB(hex: value)
    }
    return out
}

/// The phone's dithered light from dark to light (Components/Pixel.swift DitherGlow): in Gary's
/// theme the bright ramp it always had, in another the same steps of that theme's glow, each as
/// strong as its `pixels.glow` says (0 draws nothing).
public func glowRamp(_ colours: [String: RGB], strength: Double) -> [GlowColour] {
    [("ramp0", 0.55), ("ramp2", 0.7), ("glow-hot", 1.0), ("o2", 1.0)].map { token, alpha in
        let c = colours[token] ?? .black
        return GlowColour(
            red: Double(c.r) / 255, green: Double(c.g) / 255, blue: Double(c.b) / 255,
            alpha: alpha * max(0, min(1, strength)))
    }
}

/// How much the theme's radii scale Gary's own: controls (10 in his theme) and cards (14).
public func radiusScale(_ theme: Theme) -> (control: Double, card: Double) {
    (theme.radiusControl / Theme.gary.radiusControl, theme.radiusCard / Theme.gary.radiusCard)
}

/// A corner of `points` in the theme: under 4 stays as it is (dots, hairlines); up to 12 follows
/// the controls' radius, larger the cards'. The desktop's `calc(Npx * var(--rk))`.
public func themedCorner(_ points: Double, _ theme: Theme) -> Double {
    if points < 4 { return points }
    let scale = radiusScale(theme)
    return points * (points <= 12 ? scale.control : scale.card)
}

// --- a card's preview ------------------------------------------------------------------------------

/// What a theme's live preview is drawn with, from that theme's own values only (the desktop's
/// components/ThemePreview.tsx previewVariables, and the website's gallery).
public struct PreviewPaint: Sendable, Equatable {
    public var theme: Theme
    /// The glass: the panel colour at the glass's opacity.
    public var glassAlpha: Double
    /// Edges: the text colour at .14.
    public var lineAlpha: Double { 0.14 }
    /// The ground of the accent, ok, wait and err chips and the selected rail item: .18.
    public var tintAlpha: Double { 0.18 }
    /// Text on the accent button: whichever of near-black and white reads better.
    public var onAccent: RGB
    public var controlRadius: Double
    public var cardRadius: Double
    /// How strong the preview's glow is (`pixels.glow`), and its colour's alpha.
    public var glow: Double
    public var glowAlpha: Double { 0.85 }

    public init(_ theme: Theme) {
        self.theme = theme
        glassAlpha = theme.glassOpacity
        let accent = RGB(hex: theme.colors.accent)
        let nearBlack = RGB(11, 11, 11)
        onAccent = accent.contrast(nearBlack) >= accent.contrast(.white) ? nearBlack : .white
        controlRadius = theme.radiusControl
        cardRadius = theme.radiusCard
        glow = theme.pixelsGlow
    }

    /// The face of each part: sans for words, mono for times, display for the count. "mono" as
    /// the sans means the theme's mono face.
    public var sansFace: String { theme.sans == "mono" ? "mono-" + theme.mono : theme.sans }
    public var monoFace: String { "mono-" + theme.mono }
    public var displayFace: String {
        switch theme.display {
        case "mono": monoFace
        case "sans": sansFace
        default: "doto"
        }
    }

    /// The dot-chart row: 16 cells, 1 to 4 the accent at rising strength, 5 the light accent.
    public static let dots = [1, 2, 1, 3, 4, 2, 3, 4, 4, 3, 2, 4, 3, 5, 4, 3]

    public static func dotAlpha(_ level: Int) -> Double {
        switch level {
        case 1: 0.16
        case 2: 0.32
        case 3: 0.56
        case 4: 0.85
        default: 1
        }
    }
}

// --- the list and the marketplace --------------------------------------------------------------

public let defaultThemeID = "gary"
/// The level of gary serve that has themes.
public let themesAPI = 24

/// Whether this Gary has themes at all.
public func hasThemes(_ api: Int?) -> Bool {
    (api ?? 1) >= themesAPI
}

/// What a theme is called where its own name may not be shown (the name passes for Gary).
public let refusedThemeName = "A theme with a hidden name"

/// The problem to show when a theme's JSON, as sent, has a name or an author that passes for
/// Gary or his own look; nil when it has not (or is not a theme's shape at all).
public func refusedNames(_ value: JSONValue?) -> String? {
    guard let value, value.objectValue != nil else { return nil }
    return themeNameProblem(name: value["name"]?.stringValue ?? "", author: value["author"]?.stringValue ?? "")
}

/// One installed theme as GET /v1/themes lists it. `theme` is nil when the stored file has a
/// `problem`, or when what came is not a theme's shape.
public struct ThemeEntry: Decodable, Sendable, Equatable, Identifiable {
    public var id: String
    /// builtin, market or file.
    public var source: String
    public var theme: Theme?
    public var repo: String?
    public var path: String?
    public var sha: String?
    public var installedAt: String?
    public var problem: String?
    /// A theme with a stylesheet or pictures (API 27): changes when the JSON or any file does,
    /// so a picture kept on the phone is known to be current.
    public var rev: String?

    public init(
        id: String, source: String, theme: Theme?, repo: String? = nil, path: String? = nil, sha: String? = nil,
        installedAt: String? = nil, problem: String? = nil, rev: String? = nil
    ) {
        self.id = id
        self.source = source
        self.theme = theme
        self.repo = repo
        self.path = path
        self.sha = sha
        self.installedAt = installedAt
        self.problem = problem
        self.rev = rev
    }

    enum CodingKeys: String, CodingKey {
        case id, source, theme, repo, path, sha, problem, rev
        case installedAt = "installed_at"
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        source = try c.decodeIfPresent(String.self, forKey: .source) ?? "file"
        let given = try c.decodeIfPresent(JSONValue.self, forKey: .theme)
        // only Gary's own entry may be named Gary
        theme = checkTheme(given, builtin: source == "builtin" && id == defaultThemeID)
        repo = try? c.decodeIfPresent(String.self, forKey: .repo)
        path = try? c.decodeIfPresent(String.self, forKey: .path)
        sha = try? c.decodeIfPresent(String.self, forKey: .sha)
        installedAt = try? c.decodeIfPresent(String.self, forKey: .installedAt)
        problem = try? c.decodeIfPresent(String.self, forKey: .problem)
        rev = try? c.decodeIfPresent(String.self, forKey: .rev)
        // an older daemon let it through: shown as a theme with a problem, never worn (the daemon's
        // own answer for such a file)
        if problem == nil, theme == nil, let why = refusedNames(given) { problem = why }
    }

    /// The theme that can be applied: none with a `problem`, whatever `theme` says.
    public var usable: Theme? { problem == nil ? theme : nil }

    public var name: String { theme?.name ?? id }
}

/// GET /v1/themes (also the answer of PUT /v1/themes/active and DELETE).
public struct ThemeList: Decodable, Sendable, Equatable {
    public var active: String
    public var schema: Int
    public var themes: [ThemeEntry]

    public init(active: String, schema: Int = 1, themes: [ThemeEntry]) {
        self.active = active
        self.schema = schema
        self.themes = themes
    }

    enum CodingKeys: String, CodingKey { case active, schema, themes }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        active = try c.decodeIfPresent(String.self, forKey: .active) ?? defaultThemeID
        schema = try c.decodeIfPresent(Int.self, forKey: .schema) ?? 1
        themes = try c.decodeIfPresent([ThemeEntry].self, forKey: .themes) ?? []
    }

    /// The theme the list says to wear: its active entry when that can be applied, else nil.
    public var worn: (id: String, theme: Theme, rev: String)? {
        guard let entry = themes.first(where: { $0.id == active }), let theme = entry.usable else { return nil }
        return (entry.id, theme, entry.rev ?? "")
    }
}

/// One theme of the marketplace (the website's entry, rebuilt and checked by the daemon).
public struct MarketTheme: Decodable, Sendable, Equatable, Identifiable {
    public var id: String
    public var repo: String
    public var path: String
    public var sha: String
    public var url: String
    public var name: String
    public var author: String
    public var description: String
    public var version: String
    public var theme: Theme?
    public var installs: Int
    public var installed: Bool
    public var update: Bool
    /// It carries a stylesheet: it restyles the layout on the desktop and the web (API 27).
    public var hasCss: Bool
    /// Why this theme is not offered: its name or author passes for Gary or his own look. Its
    /// `name` and `author` are then not its own words (`refusedThemeName`).
    public var refusal: String?

    enum CodingKeys: String, CodingKey {
        case id, repo, path, sha, url, name, author, description, version, theme, installs, installed, update
        case hasCss = "has_css"
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        repo = (try? c.decodeIfPresent(String.self, forKey: .repo)) ?? ""
        path = (try? c.decodeIfPresent(String.self, forKey: .path)) ?? ""
        sha = (try? c.decodeIfPresent(String.self, forKey: .sha)) ?? ""
        url = (try? c.decodeIfPresent(String.self, forKey: .url)) ?? ""
        let given = try c.decodeIfPresent(JSONValue.self, forKey: .theme)
        theme = checkTheme(given)
        var listedName = (try? c.decodeIfPresent(String.self, forKey: .name)) ?? theme?.name ?? id
        var listedAuthor = (try? c.decodeIfPresent(String.self, forKey: .author)) ?? theme?.author ?? ""
        // the listing's name and author, and the theme's own, are all judged: a theme that passes
        // for Gary shows under neither, and cannot be previewed or installed from here
        refusal = themeNameProblem(name: listedName, author: listedAuthor) ?? refusedNames(given)
        if refusal != nil {
            theme = nil
            listedName = refusedThemeName
            listedAuthor = ""
        }
        name = listedName
        author = listedAuthor
        description = (try? c.decodeIfPresent(String.self, forKey: .description)) ?? theme?.description ?? ""
        version = (try? c.decodeIfPresent(String.self, forKey: .version)) ?? theme?.version ?? "1.0"
        installs = (try? c.decodeIfPresent(Int.self, forKey: .installs)) ?? 0
        installed = (try? c.decodeIfPresent(Bool.self, forKey: .installed)) ?? false
        update = (try? c.decodeIfPresent(Bool.self, forKey: .update)) ?? false
        hasCss = (try? c.decodeIfPresent(Bool.self, forKey: .hasCss)) ?? false
    }

    /// It changes the layout on the desktop and the web: a stylesheet, as the marketplace says or
    /// its JSON names one.
    public var restylesLayout: Bool { hasCss || restyles(theme) }

    /// A link to the theme on GitHub: the website's when it is a github.com one, else one made
    /// from the parts.
    public var link: String? {
        url.hasPrefix("https://github.com/") ? url : repoLink(repo, path: path, sha: sha)
    }
}

/// GET /v1/themes/market. `off`: the marketplace is switched off on this Gary. `stale`: the
/// website did not answer and this is the list from before (`error` says why).
public struct MarketList: Decodable, Sendable, Equatable {
    public var themes: [MarketTheme]
    public var total: Int?
    public var off: Bool
    public var stale: Bool
    public var error: String?

    public init(themes: [MarketTheme] = [], total: Int? = nil, off: Bool = false, stale: Bool = false, error: String? = nil) {
        self.themes = themes
        self.total = total
        self.off = off
        self.stale = stale
        self.error = error
    }

    enum CodingKeys: String, CodingKey { case themes, total, off, stale, error }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        // one theme the app cannot read leaves the rest
        let raw = (try? c.decodeIfPresent([JSONValue].self, forKey: .themes)) ?? []
        themes = raw.compactMap { value in
            guard let data = try? JSONEncoder().encode(value) else { return nil }
            return try? JSONDecoder().decode(MarketTheme.self, from: data)
        }
        total = try? c.decodeIfPresent(Int.self, forKey: .total)
        off = (try? c.decodeIfPresent(Bool.self, forKey: .off)) ?? false
        stale = (try? c.decodeIfPresent(Bool.self, forKey: .stale)) ?? false
        error = try? c.decodeIfPresent(String.self, forKey: .error)
    }
}

/// What went wrong with a theme action, in words to show: the daemon's sentence and, for a theme
/// that fails the checks (422), the validator's list.
public struct ThemeProblem: Error, Sendable, Equatable, LocalizedError {
    public var message: String
    public var errors: [String]
    public var status: Int?

    public init(_ message: String, errors: [String] = [], status: Int? = nil) {
        self.message = message
        self.errors = errors
        self.status = status
    }

    public var errorDescription: String? { message }

    /// Any error of a theme call, as a problem to show.
    public static func of(_ error: any Error) -> ThemeProblem {
        if let problem = error as? ThemeProblem { return problem }
        let api = ApiError.wrap(error)
        return ThemeProblem(api.message, status: api.status)
    }

    /// The validator's list from an error answer's body (at most 12, text only).
    static func errors(in body: Data) -> [String] {
        guard let object = try? JSONDecoder().decode(JSONValue.self, from: body),
            let list = object["errors"]?.arrayValue
        else { return [] }
        return Array(list.compactMap(\.stringValue).prefix(12))
    }
}

// --- the Themes page's logic -------------------------------------------------------------------

/// The website's guide to making a theme.
public let themeGuide = "https://gary-agent.space/themes/#make"

private func only(_ text: String, _ allowed: String, _ least: Int, _ most: Int) -> Bool {
    let set = Set(allowed.unicodeScalars)
    let scalars = Array(text.unicodeScalars)
    return scalars.count >= least && scalars.count <= most && scalars.allSatisfy { set.contains($0) }
}

private let letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"

/// A link to a theme's folder on GitHub, only from parts that look right (the desktop's repoLink).
public func repoLink(_ repo: String?, path: String? = "", sha: String? = "") -> String? {
    guard let repo else { return nil }
    let parts = repo.split(separator: "/", omittingEmptySubsequences: false).map(String.init)
    guard parts.count == 2, only(parts[0], letters + "-", 1, 39), only(parts[1], letters + "._-", 1, 100) else {
        return nil
    }
    let path = path ?? ""
    let folder =
        !path.isEmpty && only(path, letters + "._/-", 1, 250)
            && !path.split(separator: "/", omittingEmptySubsequences: false).contains(where: { $0 == ".." || $0 == "." })
        ? path : ""
    let sha = sha ?? ""
    let at = only(sha, "0123456789abcdef", 40, 40) ? sha : "HEAD"
    return "https://github.com/\(repo)" + (folder.isEmpty ? "" : "/tree/\(at)/\(folder)")
}

/// "No installs yet", "1 install", "1,234 installs".
public func installsText(_ count: Int?) -> String {
    guard let count, count != 0 else { return "No installs yet" }
    if count == 1 { return "1 install" }
    let formatter = NumberFormatter()
    formatter.numberStyle = .decimal
    formatter.locale = Locale(identifier: "en_US")
    return (formatter.string(from: NSNumber(value: count)) ?? String(count)) + " installs"
}

/// Installed: Gary's own first, then the rest by name; broken ones last.
public func orderInstalled(_ themes: [ThemeEntry]) -> [ThemeEntry] {
    let own = themes.filter { $0.id == defaultThemeID }
    let rest = themes.filter { $0.id != defaultThemeID }.sorted { a, b in
        let (x, y) = (a.problem != nil, b.problem != nil)
        if x != y { return !x }
        return a.name.localizedCompare(b.name) == .orderedAscending
    }
    return own + rest
}

/// A short line of where an installed theme comes from.
public func themeSourceLine(_ entry: ThemeEntry) -> String {
    switch entry.source {
    case "builtin": return "built in"
    case "file": return "a file in Gary's themes folder"
    default: return entry.sha.map { "commit " + String($0.prefix(7)) } ?? ""
    }
}

// --- wearing a theme ---------------------------------------------------------------------------

/// A theme's rev as the desktop takes it (hex, at most 64), else "".
public func cleanRev(_ rev: String?) -> String {
    guard let rev, (1...64).contains(rev.count), rev.allSatisfy({ ("0"..."9").contains($0) || ("a"..."f").contains($0) })
    else { return "" }
    return rev
}

/// The theme the phone wears, the one being previewed, and what is kept for the next launch.
/// The desktop's applyTheme / followList / endPreview / resetTheme as a value (Look in the app
/// holds one and draws with it).
public struct ThemeWear: Sendable, Equatable {
    public private(set) var id = defaultThemeID
    public private(set) var theme = Theme.gary
    /// The worn theme's rev (its files' version), "" when it has none.
    public private(set) var rev = ""
    /// The id being previewed (the whole app wears it until Keep or Back), or nil.
    public private(set) var previewing: String? = nil
    /// What was worn before the preview began.
    public private(set) var before: Kept? = nil
    /// The last theme worn that was not a preview: what the phone keeps for the next launch.
    public private(set) var kept: Kept? = nil

    public struct Kept: Sendable, Equatable {
        public var id: String
        public var theme: Theme
        public var rev = ""
    }

    public init() {}

    /// Wear `theme` (kept for the next launch unless it is a preview). Answers whether the look
    /// changed.
    @discardableResult
    public mutating func apply(_ id: String, _ theme: Theme, rev: String? = nil, preview: Bool = false) -> Bool {
        let rev = cleanRev(rev)
        let same = id == self.id && theme == self.theme && rev == self.rev
        let was = previewing
        if preview, previewing == nil { before = Kept(id: self.id, theme: self.theme, rev: self.rev) }
        previewing = preview ? id : nil
        if !preview { before = nil }
        self.id = id
        self.theme = theme
        self.rev = rev
        if !preview { kept = Kept(id: id, theme: theme, rev: rev) }
        return !same || was != previewing
    }

    /// Wear what a list says: its active entry when that can be applied, else Gary's own. A
    /// preview in progress is left alone (a refresh must not end it), unless `ending`: a change
    /// the person made (Use, Keep, Remove) ends it.
    @discardableResult
    public mutating func follow(_ list: ThemeList?, ending: Bool = false) -> Bool {
        if ending {
            previewing = nil
            before = nil
        }
        guard let list, previewing == nil else { return false }
        if let worn = list.worn { return apply(worn.id, worn.theme, rev: worn.rev) }
        return apply(defaultThemeID, .gary)
    }

    /// Leave a preview: back to what the list says, or to the theme worn before it.
    @discardableResult
    public mutating func endPreview(_ list: ThemeList?) -> Bool {
        guard previewing != nil else { return false }
        let back = before
        previewing = nil
        before = nil
        if let list { return follow(list) }
        if let back { return apply(back.id, back.theme, rev: back.rev) }
        return apply(defaultThemeID, .gary)
    }

    /// Back to Gary's own and forget the kept one: sign-out, another Gary.
    @discardableResult
    public mutating func reset() -> Bool {
        let was = id != defaultThemeID || theme != .gary || previewing != nil
        self = ThemeWear()
        return was
    }

    /// Start from what the last launch kept (checked again), or stay on Gary's own.
    public mutating func restore(_ data: Data?) {
        guard let data, let stored = try? JSONDecoder().decode(JSONValue.self, from: data),
            stored["v"]?.numberValue == 1, let id = stored["id"]?.stringValue, !id.isEmpty,
            let theme = checkTheme(stored["theme"], builtin: id == defaultThemeID)
        else { return }
        apply(id, theme, rev: stored["rev"]?.stringValue)
    }

    /// What to keep on the phone for the next launch (nil: nothing, Gary's own). The rev only
    /// when there is one, so a round-one theme is kept exactly as before.
    public var keptData: Data? {
        guard let kept else { return nil }
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys]
        var object: [String: JSONValue] = ["v": 1, "id": .string(kept.id), "theme": kept.theme.json]
        if !kept.rev.isEmpty { object["rev"] = .string(kept.rev) }
        return try? encoder.encode(JSONValue.object(object))
    }

    /// The background picture the phone should show now: the theme's file and the key it is kept
    /// under, or nil (no picture in this theme).
    public var picture: ThemePictureWanted? {
        guard !theme.look.image.isEmpty else { return nil }
        return ThemePictureWanted(id: id, rev: rev, name: theme.look.image)
    }
}
