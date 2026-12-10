import Foundation

// The ink of Gary's own cards on the phone: the approval (in the chat and in voice mode's panel).
// A port of the desktop's apps/desktop/src/lib/ink.ts; GaryTests/CardInkTests.swift carries the
// cases of its ink.test.ts, so the two cannot drift (docs/themes.md, "Gary's own cards").
//
// What a card says must not depend on a theme for being readable:
// - The card is drawn on an opaque ground of its own (the panel colour at 60 % over the ground,
//   solid: no glass, no background picture through it), in the theme's colours only when every
//   pair of text and ground the card draws reads on it (`inkPairs`), else in Gary's own
//   (`cardTheme`). Gary's own theme and the example themes pass, so they keep their colours.
// - Before an answer is taken the app asks `cardRefusal`: the ink again, and whether the card's
//   words are wholly on screen. A card that fails refuses the answer and says why.

/// How much contrast the words of a card need: body text, and the small print beside it.
public let inkLeast = 4.5
public let inkLeastFine = 3.0

/// A card's ground in a theme: the panel colour at 60 % over the window's ground, opaque.
public func cardGround(_ theme: Theme) -> RGB {
    let p = palette(theme)
    return p["bg"]!.mixed(with: p["panel"]!, 0.6)
}

/// One colour of words on one ground of a card, and the contrast it needs.
public struct InkPair: Sendable, Equatable {
    public var what: String
    public var ink: RGB
    public var ground: RGB
    public var least: Double
}

/// The token the phone's approval writes its reason in: the muted colour in Gary's own theme (as
/// it always was), the desktop's reason colour in any other (the muted one is small print, made
/// to read at 3, not 4.5).
public func cardReasonToken(_ theme: Theme) -> String {
    theme.looksLikeGary ? "mut" : "txt-js"
}

/// Every pair of text colour and ground Gary's own cards draw with in this theme: the desktop's
/// (styles.css and components/Guard.tsx, as lib/ink.ts lists them), then the phone's own
/// (Components/TranscriptViews.swift ApprovalCard, Pixel.swift HoldToApprove, Theme.swift
/// ButtonGround). A gradient counts by its two ends and its middle.
public func inkPairs(_ theme: Theme) -> [InkPair] {
    let p = palette(theme)
    let g = cardGround(theme)
    func over(_ top: String, _ alpha: Double, _ ground: RGB) -> RGB { ground.mixed(with: p[top]!, alpha) }
    func ramp(_ a: String, _ b: String) -> [RGB] { [p[a]!, p[a]!.mixed(with: p[b]!, 0.5), p[b]!] }
    var pairs: [InkPair] = []
    func add(_ what: String, _ ink: String, _ grounds: [RGB], _ least: Double = inkLeast) {
        for ground in grounds { pairs.append(InkPair(what: what, ink: p[ink]!, ground: ground, least: least)) }
    }
    let soft = over("hi", 0.04, g)
    add("the question", "hi", [g])
    add("the command", "txt", [g])
    add("the reason", "txt-js", [g])
    add("a button", "txt-soft", [soft, g])
    add("Hold to approve", "txt", [over("hold-bg", 0.7, g)])
    add("the value asked for", "txt", [over("lo", 0.25, g)])
    // a filled button's one word, in bold
    add("Send", "on-hi", ramp("hi", "gen-end"), inkLeastFine)
    add("Keep", "on-o", ramp("o2", "o-end"), inkLeastFine)
    add("the bar", "txt", [g])
    add("the small print", "mut", [g], inkLeastFine)
    add("the secret's heading", "o2", [g], inkLeastFine)
    add("a refusal", "err-text", [g], inkLeastFine)
    // the phone's approval: its title and Deny in the text colour, the command in the light
    // accent, the reason; Deny on the ground its `buttons` choice gives (glass: the faint fill,
    // solid: the panel, outline: none), the hold's words on its faint fill and its empty cells,
    // and "Approved" on the lit cells
    let quiet = over("hi", 0.06, g)
    add("the phone's title", "txt", [g])
    add("the phone's command", "o2", [g])
    add("the phone's reason", cardReasonToken(theme), [g])
    add("Deny", "txt", [quiet, p["panel"]!, g])
    add("the phone's hold", "txt", [quiet, over("hi", 0.045, quiet)])
    add("Approved", "on-btn", [p["o"]!], inkLeastFine)
    // a refusal or a problem on the phone's cards, in its error red; the preview bar's Keep
    add("the phone's refusal", "err-ui", [g], inkLeastFine)
    add("the phone's Keep", "on-btn", ramp("o2", "o-end"), inkLeastFine)
    return pairs
}

/// What would not read on Gary's own cards in this theme ([] when everything does), each once,
/// in the order of `inkPairs`.
public func inkProblems(_ theme: Theme) -> [String] {
    var out: [String] = []
    for pair in inkPairs(theme) where pair.ink.contrast(pair.ground) < pair.least {
        if !out.contains(pair.what) { out.append(pair.what) }
    }
    return out
}

/// The theme Gary's own cards wear: this one when all of their words read in it, else Gary's own.
public func cardTheme(_ theme: Theme) -> Theme {
    inkProblems(theme).isEmpty ? theme : .gary
}

/// A rectangle on the screen, in points (the app's global coordinates).
public struct ScreenBox: Sendable, Equatable {
    public var x: Double
    public var y: Double
    public var width: Double
    public var height: Double

    public init(x: Double, y: Double, width: Double, height: Double) {
        self.x = x
        self.y = y
        self.width = width
        self.height = height
    }

    /// Wholly inside `other`, give or take a point (the desktop's `inside`).
    public func isInside(_ other: ScreenBox) -> Bool {
        x >= other.x - 1 && y >= other.y - 1 && x + width <= other.x + other.width + 1
            && y + height <= other.y + other.height + 1
    }
}

/// Why an answer on Gary's own card is not taken now, or nil when it may be: checked as the hold
/// starts and again as it completes. `ink`: the theme the card's words are drawn in
/// (`cardTheme`); `words`: where the card's words are (the title, the reason and the command);
/// `area`: where a card can be read on the screen it is on (nil when it is not in a scrolling
/// list: voice mode's panel).
public func cardRefusal(ink: Theme, words: ScreenBox?, area: ScreenBox?) -> String? {
    if !inkProblems(ink).isEmpty { return "Not taken: words on the card do not stand out from it." }
    guard let words, words.width >= 1, words.height >= 1 else { return "Not taken: the card is not on screen." }
    if let area, !words.isInside(area) {
        if words.height > area.height + 1 {
            return "Not taken: the card is taller than the room the chat has for it. A smaller text size lets it fit."
        }
        return "Not taken: part of the card is off screen. Scroll until all of it shows, then answer."
    }
    return nil
}

/// Whether a tap on the phone that lets Gary do more or destroys something asks first, in a
/// dialog iOS draws (docs/themes.md, "What protects each risky control"): while the theme lays a
/// picture under the app. The desktop asks while a stylesheet is worn; the phone wears none, and
/// without a picture every pixel of a page is the app's own, in colours the checks made readable.
public func themeAsksFirst(_ theme: Theme) -> Bool {
    !theme.look.image.isEmpty
}
