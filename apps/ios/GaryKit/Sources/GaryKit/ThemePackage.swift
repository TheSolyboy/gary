import Foundation

// Themes, second round (docs/themes.md): a theme can be a package, its JSON plus a stylesheet and
// pictures. The phone is native, so a stylesheet means nothing here: it wears what the JSON says
// (colours, fonts, glass, corners, the pixel layer), the background picture under its veil, and
// the structured choices (`layout`, `buttons`), drawn natively in every screen. This file is the
// part of that which is not a screen: which picture to fetch and keep, checking its bytes, and the
// numbers the screens draw the choices with. The desktop's lib/look.ts and the choices' rules in
// its styles.css are the reference; GaryTests/ThemePackageTests.swift carries their cases.

/// The level of gary serve that has theme packages (schema 2, GET /v1/themes/asset).
public let themeFilesAPI = 27

/// Whether this Gary can send a theme's files.
public func hasThemeFiles(_ api: Int?) -> Bool {
    (api ?? 1) >= themeFilesAPI
}

/// What the Themes page says once about what a theme can change on the phone.
public let phoneThemeReach =
    "On this iPhone a theme brings its colours, fonts, corners, background picture and button and message choices; layout changes from its stylesheet are for the desktop app and the web UI."

// --- the background picture --------------------------------------------------------------------

/// The background picture the phone should wear: which theme's file, and the key it is kept under
/// on the phone (the theme's rev changes whenever any of its files does).
public struct ThemePictureWanted: Sendable, Equatable, Hashable {
    public var id: String
    public var rev: String
    public var name: String

    public init(id: String, rev: String, name: String) {
        self.id = id
        self.rev = rev
        self.name = name
    }

    /// The desktop's keyOf: the id and the rev (the name when there is no rev).
    public var key: String { id + "\n" + (rev.isEmpty ? "-" : rev) + "\n" + name }
}

/// The largest picture a theme may carry (schema.py ASSET_MAX_BYTES).
public let themePictureMaxBytes = 2 * 1024 * 1024

/// A picture's type by its first bytes (PNG, JPEG or WebP), or nil: the desktop's pictureOf, minus
/// the content type, which the phone's transport does not hand over (the bytes are what count).
public func themePictureType(_ data: Data) -> String? {
    guard !data.isEmpty, data.count <= themePictureMaxBytes else { return nil }
    let b = [UInt8](data.prefix(16))
    if b.count >= 4 && b[0] == 0x89 && b[1] == 0x50 && b[2] == 0x4E && b[3] == 0x47 { return "image/png" }
    if b.count >= 3 && b[0] == 0xFF && b[1] == 0xD8 && b[2] == 0xFF { return "image/jpeg" }
    if b.count >= 12 && b[0..<4].elementsEqual("RIFF".utf8) && b[8..<12].elementsEqual("WEBP".utf8) {
        return "image/webp"
    }
    return nil
}

/// Whether a theme's picture is still, read from its chunks as gary/themes/schema.py
/// `image_facts` reads them: a PNG with an `acTL`, `fcTL` or `fdAT` chunk anywhere, or a WebP with
/// the VP8X animation flag or an `ANIM` or `ANMF` chunk, is animated, and so is not still; a file
/// whose chunks run past its end is not either. A JPEG has no frames. (The phone draws only a
/// picture's first frame anyway; a theme's pictures are still, and one that is not is not drawn.)
public func themePictureIsStill(_ data: Data) -> Bool {
    let b = [UInt8](data)
    func text(_ at: Int) -> String { String(decoding: b[at..<(at + 4)], as: UTF8.self) }
    switch themePictureType(data) {
    case "image/png":
        var at = 8
        while at + 8 <= b.count {
            let length = Int(b[at]) << 24 | Int(b[at + 1]) << 16 | Int(b[at + 2]) << 8 | Int(b[at + 3])
            let kind = text(at + 4)
            let end = at + 12 + length
            if end > b.count { return false }
            if kind == "acTL" || kind == "fcTL" || kind == "fdAT" { return false }
            at = end
            if kind == "IEND" { break }
        }
        return at > 8
    case "image/webp":
        if b.count >= 21 && text(12) == "VP8X" && b[20] & 0x02 != 0 { return false }
        // the chunks the RIFF header says it holds (a decoder reads no further)
        let riff = Int(b[4]) | Int(b[5]) << 8 | Int(b[6]) << 16 | Int(b[7]) << 24
        let last = min(b.count, 8 + riff)
        var at = 12
        while at + 8 <= last {
            let size = Int(b[at + 4]) | Int(b[at + 5]) << 8 | Int(b[at + 6]) << 16 | Int(b[at + 7]) << 24
            if at + 8 + size > last { return false }
            let kind = text(at)
            if kind == "ANIM" || kind == "ANMF" { return false }
            at += 8 + size + (size & 1)
        }
        return true
    case "image/jpeg":
        return true
    default:
        return false
    }
}

/// The picture kept on the phone for the next launch: its key next to its bytes, so a picture of
/// another theme (or an older rev) is never shown.
public struct KeptPicture: Sendable, Equatable {
    public var key: String
    public var data: Data

    public init(key: String, data: Data) {
        self.key = key
        self.data = data
    }

    /// One file: a line with the key's length, the key, then the bytes.
    public var encoded: Data {
        let head = Data(key.utf8)
        return Data("\(head.count)\n".utf8) + head + data
    }

    /// Read back, checked again (a picture's bytes); nil for anything else.
    public static func decode(_ file: Data?) -> KeptPicture? {
        guard let file, let newline = file.firstIndex(of: 0x0A), newline - file.startIndex <= 8,
            let length = Int(String(decoding: file[file.startIndex..<newline], as: UTF8.self)), length > 0,
            file.endIndex - (newline + 1) > length
        else { return nil }
        let keyStart = newline + 1
        let keyEnd = keyStart + length
        let key = String(decoding: file[keyStart..<keyEnd], as: UTF8.self)
        let data = Data(file[keyEnd...])
        guard themePictureType(data) != nil else { return nil }
        return KeptPicture(key: key, data: data)
    }
}

// --- the structured choices, natively ------------------------------------------------------------

/// The spaces `layout.density` changes, each with the desktop's own numbers for compact, normal
/// and roomy (styles.css): between the chat's messages (.feed gap 13 / 22 / 32), inside a tool
/// row (.tl 6 / 9 / 12), inside a list row (.srow 5 / 6 / 10) and inside the composer (14 at
/// normal, 10 compact, 18 roomy).
public enum Spacing: Sendable, CaseIterable {
    case messages, toolRow, listRow, composer

    var desktop: (compact: Double, normal: Double, roomy: Double) {
        switch self {
        case .messages: (13, 22, 32)
        case .toolRow: (6, 9, 12)
        case .listRow: (5, 6, 10)
        case .composer: (10, 14, 18)
        }
    }
}

/// `points` (the phone's own space at normal density) in the theme's density: scaled the way the
/// desktop's numbers scale, to whole points. Gary's own density leaves it as it is.
public func spaced(_ points: Double, _ kind: Spacing, _ theme: Theme) -> Double {
    let d = kind.desktop
    let share: Double
    switch theme.look.density {
    case "compact": share = d.compact / d.normal
    case "roomy": share = d.roomy / d.normal
    default: return points
    }
    return (points * share).rounded()
}

/// A button's corner in the theme: its own corner radius (round), a capsule (pill: SwiftUI keeps a
/// rounded rectangle's radius to half its height) or none (square). The desktop's data-shape.
public func buttonCorner(_ points: Double, _ theme: Theme) -> Double {
    switch theme.look.buttonShape {
    case "pill": 999
    case "square": 0
    default: themedCorner(points, theme)
    }
}

/// How a button is dressed in the theme (the desktop's data-buttons): Gary's glass and gradients,
/// solid (the panel colour, the main one flat accent), or outline (an edge only).
public enum ButtonDress: String, Sendable {
    case glass, solid, outline
}

public func buttonDress(_ theme: Theme) -> ButtonDress {
    ButtonDress(rawValue: theme.look.buttonStyle) ?? .glass
}

/// Your messages as bubbles (Gary's own) or plain, under "You", like Gary's answers.
public func plainMessages(_ theme: Theme) -> Bool {
    theme.look.messages == "plain"
}

// --- previewing a marketplace package --------------------------------------------------------------

/// How the phone previews a marketplace theme. Its picture is a file only Gary can fetch (the phone
/// never reaches GitHub), so a theme with a background picture is installed first, as on the
/// desktop; a theme with a stylesheet and no picture is not, since the phone wears nothing of the
/// stylesheet.
public enum MarketPreview: Sendable, Equatable {
    /// Wear the JSON the marketplace sent.
    case wear
    /// Installed at this very commit: wear the installed entry, whose picture Gary has.
    case wearInstalled
    /// Install it at the listed commit, then wear it. `temporary`: it was not installed before, so
    /// Back removes it again.
    case install(temporary: Bool)
}

public func marketPreview(_ t: MarketTheme) -> MarketPreview {
    guard let theme = t.theme, !theme.look.image.isEmpty else { return .wear }
    if t.installed && !t.update { return .wearInstalled }
    return .install(temporary: !t.installed)
}
