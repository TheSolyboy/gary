import Foundation

/// One server-sent event.
public struct SSEMessage: Sendable, Equatable {
    public var id: String?
    public var event: String
    public var data: String

    public init(id: String? = nil, event: String, data: String) {
        self.id = id
        self.event = event
        self.data = data
    }
}

/// A parser for server-sent events, fed with bytes as they arrive (the same rules as
/// `apps/desktop/src/lib/sse.ts`). Chunks can end anywhere: in the middle of a line, inside a
/// UTF-8 character, or between the CR and LF of a CRLF. Lines are decoded whole, so a character
/// split across two chunks comes out right.
public struct SSEParser: Sendable {
    private var line: [UInt8] = []
    private var afterCR = false
    private var id: String?
    private var event = ""
    private var data: [String] = []

    public init() {}

    public mutating func push(_ bytes: some Sequence<UInt8>) -> [SSEMessage] {
        var out: [SSEMessage] = []
        for byte in bytes {
            switch byte {
            case 0x0A:
                if afterCR {
                    afterCR = false
                    continue
                }
                if let message = endLine() { out.append(message) }
            case 0x0D:
                afterCR = true
                if let message = endLine() { out.append(message) }
            default:
                afterCR = false
                line.append(byte)
            }
        }
        return out
    }

    public mutating func push(_ text: String) -> [SSEMessage] {
        push(Array(text.utf8))
    }

    /// Whatever is left when the stream ends; a last event without its blank line counts.
    public mutating func end() -> [SSEMessage] {
        var out: [SSEMessage] = []
        if !line.isEmpty, let message = endLine() { out.append(message) }
        if let message = process("") { out.append(message) }
        afterCR = false
        return out
    }

    private mutating func endLine() -> SSEMessage? {
        let text = String(decoding: line, as: UTF8.self)
        line.removeAll(keepingCapacity: true)
        return process(text)
    }

    private mutating func process(_ text: String) -> SSEMessage? {
        if text.isEmpty {
            if data.isEmpty {
                event = ""
                return nil
            }
            let message = SSEMessage(
                id: id, event: event.isEmpty ? "message" : event, data: data.joined(separator: "\n"))
            event = ""
            data = []
            return message
        }
        if text.hasPrefix(":") { return nil }  // a comment: the server's keep-alive
        let field: Substring
        var value: Substring
        if let colon = text.firstIndex(of: ":") {
            field = text[..<colon]
            value = text[text.index(after: colon)...]
            if value.hasPrefix(" ") { value = value.dropFirst() }
        } else {
            field = Substring(text)
            value = ""
        }
        switch field {
        case "data": data.append(String(value))
        case "event": event = String(value)
        case "id": if !value.contains("\0") { id = String(value) }
        default: break
        }
        return nil
    }
}

/// One event of a turn, as gary serve sends it, with its position in the turn's stream.
public struct WireEvent: Sendable, Equatable {
    public var seq: Int
    public var type: String
    public var fields: [String: JSONValue]

    public init(_ type: String, seq: Int = 0, _ fields: [String: JSONValue] = [:]) {
        self.type = type
        self.seq = seq
        self.fields = fields
    }

    /// The event in an SSE message: its JSON data, its type (from the data, or the event name)
    /// and its number (the SSE id). Nil for data that is not a JSON object.
    public init?(message: SSEMessage) {
        guard let data = message.data.data(using: .utf8),
            let value = try? JSONDecoder().decode(JSONValue.self, from: data),
            let object = value.objectValue
        else { return nil }
        self.fields = object
        self.type = object["type"]?.stringValue ?? message.event
        self.seq = Int(message.id ?? "") ?? 0
    }

    public subscript(key: String) -> JSONValue? { fields[key] }

    public func string(_ key: String) -> String {
        fields[key]?.text ?? ""
    }

    public func optionalString(_ key: String) -> String? {
        guard let value = fields[key], !value.isNull else { return nil }
        return value.text
    }

    public func double(_ key: String) -> Double {
        if let number = fields[key]?.numberValue { return number }
        if let text = fields[key]?.stringValue, let number = Double(text) { return number }
        return 0
    }

    public func int(_ key: String) -> Int {
        let value = double(key)
        return value.isFinite ? Int(value) : 0
    }

    public func bool(_ key: String) -> Bool {
        switch fields[key] {
        case .bool(let value)?: return value
        case .number(let value)?: return value != 0
        case .string(let value)?: return !value.isEmpty
        default: return false
        }
    }
}
