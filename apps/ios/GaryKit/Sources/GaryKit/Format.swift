import Foundation

/// 950, 12 k, 1.4 M: short enough for a chip.
public func compactNumber(_ value: Int) -> String {
    if value >= 1_000_000 { return String(format: "%.1f M", Double(value) / 1_000_000) }
    if value >= 10_000 { return "\(Int((Double(value) / 1000).rounded())) k" }
    if value >= 1_000 { return String(format: "%.1f k", Double(value) / 1000) }
    return String(value)
}

/// 0.4s, 12s, 4m 12s, 2h 5m.
public func duration(_ seconds: Double) -> String {
    if seconds > 0, seconds < 0.1 { return "<0.1s" }
    if seconds < 10 { return String(format: "%.1fs", seconds) }
    let s = Int(seconds.rounded())
    if s < 60 { return "\(s)s" }
    let m = s / 60
    if m < 60 { return "\(m)m " + String(format: "%02d", s % 60) + "s" }
    let h = m / 60
    if h < 48 { return "\(h)h \(m % 60)m" }
    return "\(h / 24)d \(h % 24)h"
}

/// now, 5m, 2h, yesterday, Mon, 14 Nov: how long ago, from unix seconds.
public func ago(_ timestamp: Double, now: Date = Date()) -> String {
    let seconds = max(0, now.timeIntervalSince1970 - timestamp)
    if seconds < 60 { return "now" }
    if seconds < 3600 { return "\(Int(seconds / 60))m" }
    if seconds < 86400 { return "\(Int(seconds / 3600))h" }
    if seconds < 2 * 86400 { return "yesterday" }
    let formatter = DateFormatter()
    formatter.locale = Locale(identifier: "en_GB")
    formatter.dateFormat = seconds < 7 * 86400 ? "EEE" : "d MMM"
    return formatter.string(from: Date(timeIntervalSince1970: timestamp))
}

/// When something will happen, from unix seconds: now, in 5m, in 3h, Tue 07:00.
public func until(_ timestamp: Double, now: Date = Date()) -> String {
    let seconds = timestamp - now.timeIntervalSince1970
    if seconds <= 60 { return "now" }
    if seconds < 3600 { return "in \(Int((seconds / 60).rounded()))m" }
    if seconds < 12 * 3600 { return "in \(Int((seconds / 3600).rounded()))h" }
    let formatter = DateFormatter()
    formatter.locale = Locale(identifier: "en_GB")
    formatter.dateFormat = "EEE HH:mm"
    return formatter.string(from: Date(timeIntervalSince1970: timestamp))
}

/// 812 B, 34 kB, 2.4 MB.
public func sizeText(_ bytes: Int) -> String {
    if bytes < 1024 { return "\(bytes) B" }
    if bytes < 1024 * 1024 { return "\(max(1, Int((Double(bytes) / 1024).rounded()))) kB" }
    let mb = Double(bytes) / (1024 * 1024)
    return mb < 10 ? String(format: "%.1f MB", mb) : "\(Int(mb.rounded())) MB"
}

// --- attachments ------------------------------------------------------------------------------

/// What kind of file this is, by its type and name (the same rules as gary serve). A kind this
/// app does not know is shown as a file: `AttachKind(rawValue:) ?? .file`.
public enum AttachKind: String, Sendable, Equatable {
    case image, pdf, text, video, audio, file
}

public let maxFileBytes = 20 * 1024 * 1024
public let maxImageBytes = 5 * 1024 * 1024
/// A video goes as it is (no re-encoding), so it may be bigger than other files.
public let maxVideoBytes = 95 * 1024 * 1024
public let maxFiles = 10
/// Photos are scaled so their longest side is at most this many pixels before upload.
public let maxImageSide = 2048.0

private let imageTypes: Set<String> = ["image/png", "image/jpeg", "image/gif", "image/webp"]
private let videoTypes: Set<String> = ["video/quicktime", "video/mp4", "video/x-m4v"]
private let textExtensions: Set<String> = [
    "txt", "md", "markdown", "rst", "csv", "tsv", "json", "jsonl", "yaml", "yml", "toml", "ini",
    "cfg", "conf", "log", "xml", "html", "htm", "css", "scss", "js", "mjs", "cjs", "ts", "tsx",
    "jsx", "py", "rb", "go", "rs", "java", "kt", "swift", "c", "h", "cc", "cpp", "hpp", "cs", "php",
    "sh", "bash", "zsh", "ps1", "sql", "graphql", "proto", "lua", "dart", "vue", "svelte", "tf", "hcl",
]

public func attachKind(name: String, type: String) -> AttachKind {
    let ext = (name as NSString).pathExtension.lowercased()
    if imageTypes.contains(type) || ["png", "jpg", "jpeg", "gif", "webp"].contains(ext) { return .image }
    if type == "application/pdf" || ext == "pdf" { return .pdf }
    if videoTypes.contains(type) || videoMediaType(forName: name) != nil { return .video }
    if type.hasPrefix("audio/") { return .audio }
    if type.hasPrefix("text/") || type == "application/json" || textExtensions.contains(ext) { return .text }
    return .file
}

/// Why a file cannot go, or nil when it can. `count` is how many are already there.
public func refuseFile(name: String, size: Int, type: String, count: Int) -> String? {
    if count >= maxFiles { return "At most \(maxFiles) files per message." }
    if size == 0 { return "\(name) is empty." }
    if attachKind(name: name, type: type) == .video {
        return size > maxVideoBytes ? "\(name) is \(sizeText(size)); videos can be at most 95 MB." : nil
    }
    if size > maxFileBytes { return "\(name) is \(sizeText(size)); files can be at most 20 MB." }
    if attachKind(name: name, type: type) == .image, size > maxImageBytes {
        return "\(name) is \(sizeText(size)); images can be at most 5 MB."
    }
    return nil
}

/// The media type a video goes up with, by its name: video/quicktime for .mov, video/mp4 for
/// .mp4 and .m4v; nil for anything else.
public func videoMediaType(forName name: String) -> String? {
    switch (name as NSString).pathExtension.lowercased() {
    case "mov": "video/quicktime"
    case "mp4", "m4v": "video/mp4"
    default: nil
    }
}

/// What Paste in the text field does: a picture on the clipboard is attached (as the
/// paperclip's Paste does), text goes into the field, and with neither there is no Paste.
public enum PasteAction: Sendable, Equatable {
    case attach, text, nothing
}

public func pasteAction(hasImages: Bool, hasStrings: Bool) -> PasteAction {
    if hasImages { return .attach }
    if hasStrings { return .text }
    return .nothing
}

/// The size a photo is scaled to before upload: the longest side at most `limit`, never bigger.
public func scaledSize(width: Double, height: Double, limit: Double = maxImageSide) -> (Double, Double) {
    let longest = max(width, height)
    guard longest > limit, longest > 0 else { return (width, height) }
    let factor = limit / longest
    return ((width * factor).rounded(), (height * factor).rounded())
}

/// The longest sides a picture over the 5 MB limit is tried at as JPEG, in turn, until it fits
/// (as the web does).
public let shrinkSides: [Double] = [2560, 2048, 1600]

/// The sizes to try for a picture of `width` x `height` pixels that is over the limit: each of
/// `shrinkSides` in turn, never bigger than the picture itself.
public func shrinkSizes(width: Double, height: Double) -> [(Double, Double)] {
    shrinkSides.map { scaledSize(width: width, height: height, limit: $0) }
}

private func stamp(_ now: Date) -> String {
    let formatter = DateFormatter()
    formatter.locale = Locale(identifier: "en_US_POSIX")
    formatter.timeZone = TimeZone(identifier: "UTC")
    formatter.dateFormat = "yyyyMMdd-HHmmss"
    return formatter.string(from: now)
}

/// A name for a photo, which has none of its own: photo-20261125-142233.jpg.
public func photoName(_ ext: String = "jpg", now: Date = Date()) -> String {
    "photo-\(stamp(now)).\(ext)"
}

/// A name for a pasted picture, which has none either: pasted-20261202-142233.png.
public func pastedName(_ ext: String = "png", now: Date = Date()) -> String {
    "pasted-\(stamp(now)).\(ext)"
}

// --- pairing -------------------------------------------------------------------------------------

/// The link the desktop app shows as a QR code: gary://connect?url=...&token=...
public func pairingLink(_ connection: Connection) -> String {
    "gary://connect?url=\(percentEncode(connection.url))&token=\(percentEncode(connection.token))"
}

/// The connection in a scanned or pasted pairing link, or nil when the text is not one.
public func parsePairing(_ text: String) -> Connection? {
    let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
    if let parts = URLComponents(string: trimmed), parts.scheme?.lowercased() == "gary",
        parts.host?.lowercased() == "connect"
            || ((parts.host ?? "").isEmpty && ["connect", "/connect"].contains(parts.path.lowercased()))
    {
        let items = parts.queryItems ?? []
        let url = items.first { $0.name == "url" }?.value ?? ""
        let token = items.first { $0.name == "token" }?.value ?? ""
        guard !url.isEmpty, !token.isEmpty else { return nil }
        return Connection(url: url, token: token)
    }
    if let data = trimmed.data(using: .utf8),
        let connection = try? JSONDecoder().decode(Connection.self, from: data),
        !connection.url.isEmpty, !connection.token.isEmpty
    {
        return connection
    }
    return nil
}

// --- motion ----------------------------------------------------------------------------------------

/// How much the app moves (Settings > Motion), as in the desktop app. Full by default.
public enum MotionSetting: String, Sendable, CaseIterable, Equatable {
    case full, system, reduced

    public var label: String {
        switch self {
        case .full: "Full"
        case .system: "Follow system"
        case .reduced: "Reduced"
        }
    }

    public var hint: String {
        switch self {
        case .full: "Everything moves"
        case .system: "Still when Reduce Motion is on"
        case .reduced: "Still pictures, nothing moves"
        }
    }

    /// Whether things move, for this setting and whether iOS asks for less motion.
    public func allows(systemReduced: Bool) -> Bool {
        switch self {
        case .full: true
        case .system: !systemReduced
        case .reduced: false
        }
    }
}
