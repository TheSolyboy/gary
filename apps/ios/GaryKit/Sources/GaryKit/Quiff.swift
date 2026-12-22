import Foundation

// Quiff, Gary's mascot: which state a turn puts it in, which frame shows when, and Quiff in an
// agent's colour. The same rules as gary/quiff.py and apps/desktop/src/lib/quiff.ts; the pixels
// come from assets/mascot/quiff-sprites.png and its JSON (see assets/mascot/README.md).

public enum QuiffState: String, Sendable, CaseIterable, Equatable {
    case idle, thinking, writing, working, command, reading, memory, waiting, done, error, sleeping

    /// What the state is called next to Quiff.
    public var label: String {
        switch self {
        case .idle: "idle"
        case .thinking: "thinking"
        case .writing: "writing"
        case .working: "working"
        case .command: "running a command"
        case .reading: "reading"
        case .memory: "remembering"
        case .waiting: "waiting for you"
        case .done: "done"
        case .error: "something went wrong"
        case .sleeping: "sleeping"
        }
    }
}

public enum QuiffSize: String, Sendable, Equatable {
    case full, compact
}

/// A state shows at least this long, so a tool that takes milliseconds is still seen.
public let quiffDwellMs = 600.0

/// A rest between rounds of a loop, holding the first frame: idle breathes and blinks now and
/// then instead of all the time, so a Gary with nothing to do looks calm, not busy.
public func quiffRestMs(_ state: QuiffState) -> Double {
    state == .idle ? 2600 : 0
}

public struct QuiffAnim: Decodable, Sendable, Equatable {
    public var ms: Int
    public var loop: Bool
    public var next: String?
    /// Where the idle body's top left corner sits inside this state's frames.
    public var anchor: [Int]
    /// Width and height of every frame.
    public var size: [Int]
    /// The top left corner of each frame on the sheet.
    public var frames: [[Int]]

    public init(ms: Int, loop: Bool, next: String? = nil, anchor: [Int], size: [Int], frames: [[Int]]) {
        self.ms = ms
        self.loop = loop
        self.next = next
        self.anchor = anchor
        self.size = size
        self.frames = frames
    }
}

public struct QuiffSizeSheet: Decodable, Sendable, Equatable {
    /// left, top, width, height of the box every state of this size is drawn in, relative to
    /// the idle body's corner. Drawing in it keeps the body still when the state changes.
    public var box: [Int]
    public var states: [String: QuiffAnim]

    public init(box: [Int], states: [String: QuiffAnim]) {
        self.box = box
        self.states = states
    }
}

/// quiff-sprites.json.
public struct QuiffSheet: Decodable, Sendable, Equatable {
    public var palette: [String: String]
    public var full: QuiffSizeSheet
    public var compact: QuiffSizeSheet

    public init(palette: [String: String], full: QuiffSizeSheet, compact: QuiffSizeSheet) {
        self.palette = palette
        self.full = full
        self.compact = compact
    }

    public static func decode(_ data: Data) throws -> QuiffSheet {
        try JSONDecoder().decode(QuiffSheet.self, from: data)
    }

    public func sheet(_ size: QuiffSize) -> QuiffSizeSheet {
        size == .full ? full : compact
    }

    public func anim(_ size: QuiffSize, _ state: QuiffState) -> QuiffAnim {
        let states = sheet(size).states
        return states[state.rawValue] ?? states["idle"]
            ?? QuiffAnim(ms: 1000, loop: true, anchor: [0, 0], size: [1, 1], frames: [[0, 0]])
    }

    /// A pose by name: a state, or one of the jump's moves (crouch, air, land), which are not
    /// states a turn asks for. Nil when the sheet has no such pose (an older export).
    public func anim(_ size: QuiffSize, named name: String) -> QuiffAnim? {
        sheet(size).states[name]
    }

    /// Where a frame of this state goes inside the size's box, in sheet pixels.
    public func offset(_ size: QuiffSize, _ state: QuiffState) -> (x: Int, y: Int) {
        let box = sheet(size).box
        let a = anim(size, state)
        return (-box[0] - a.anchor[0], -box[1] - a.anchor[1])
    }
}

/// The frame `elapsed` ms after the state began; nil once a one-shot is over.
public func quiffFrame(_ anim: QuiffAnim, elapsed: Double, rest: Double = 0) -> Int? {
    let t = max(elapsed, 0)
    let count = max(anim.frames.count, 1)
    let ms = Double(max(anim.ms, 1))
    if anim.loop {
        let round = ms * Double(count)
        let inRound = rest > 0 ? t.truncatingRemainder(dividingBy: round + rest) : t.truncatingRemainder(dividingBy: round)
        if inRound >= round { return 0 }
        return Int(inRound / ms) % count
    }
    let step = Int(t / ms)
    return step < count ? step : nil
}

/// The state on screen and since when (ms on any clock), given the states asked for. A new state
/// waits until the one showing has had its dwell (waiting never waits); a one-shot that is over
/// becomes its next.
public struct QuiffShowing: Sendable, Equatable {
    public var state: QuiffState
    public var since: Double
    /// The next state, once the one showing has had its time.
    public var pending: QuiffState?
    /// What was asked for after that, while `pending` still waited.
    public var next: QuiffState?

    public init(state: QuiffState, since: Double, pending: QuiffState? = nil, next: QuiffState? = nil) {
        self.state = state
        self.since = since
        self.pending = pending
        self.next = next
    }

    public func ask(_ wanted: QuiffState, now: Double) -> QuiffShowing {
        if wanted == .waiting { return QuiffShowing(state: wanted, since: now) }
        guard let pending else {
            if wanted == state { return self }
            if now - since >= quiffDwellMs { return QuiffShowing(state: wanted, since: now) }
            return QuiffShowing(state: state, since: since, pending: wanted)
        }
        // a state already waits its turn (a tool that took a few milliseconds): it still shows,
        // and whatever is asked for now comes after it
        if wanted == pending {
            var out = self
            out.next = nil
            return out
        }
        var out = self
        out.next = wanted
        return out
    }

    /// Move time on: a pending state whose turn has come, and a one-shot that has ended.
    public func settle(_ sheet: QuiffSheet, size: QuiffSize, now: Double) -> QuiffShowing {
        var s = self
        while let pending = s.pending, now - s.since >= quiffDwellMs {
            let after = (s.next != nil && s.next != pending) ? s.next : nil
            s = QuiffShowing(state: pending, since: s.since + quiffDwellMs, pending: after)
        }
        var a = sheet.anim(size, s.state)
        var guardSteps = 0
        while quiffFrame(a, elapsed: now - s.since) == nil, guardSteps < 8 {
            let nextState = QuiffState(rawValue: a.next ?? "idle") ?? .idle
            s = QuiffShowing(
                state: nextState, since: s.since + Double(a.ms * a.frames.count), pending: s.pending,
                next: s.next)
            a = sheet.anim(size, s.state)
            guardSteps += 1
        }
        return s
    }
}

private let commandTools: Set<String> = ["terminal", "process"]
private let readTools: Set<String> = [
    "read_file", "search_files", "web_fetch", "web_search", "skill_view", "skills_list",
    "session_search", "mcp_describe",
]

/// The state a tool call puts Quiff in.
public func quiffToolState(_ name: String) -> QuiffState {
    if commandTools.contains(name) { return .command }
    if name == artifactTool { return .writing }
    if name.hasPrefix("memory_") { return .memory }
    if readTools.contains(name) || name.hasPrefix("web_") || name.hasPrefix("browser") { return .reading }
    return .working
}

extension Transcript {
    /// The state of a running turn: waiting while an approval is open, the newest running tool's
    /// state, writing while text streams, and thinking otherwise. `memory` says recall runs
    /// before the answer, so a turn starts there.
    public func quiffState(memory: Bool = false) -> QuiffState {
        guard running else { return .idle }
        for item in items.reversed() {
            if item.isMessage { break }
            if case .tools(_, let rows) = item, rows.contains(where: { $0.status == .waiting }) {
                return .waiting
            }
        }
        switch items.last {
        case .tools(_, let rows)?:
            if let running = rows.last(where: { $0.status == .running }) {
                return quiffToolState(running.name)
            }
            return .thinking
        case .text?:
            return .writing
        case .artifact(_, let card)?:
            return card.status == .writing || card.status == .running ? .writing : .thinking
        case .user?, .fromMain?:
            return memory ? .memory : .thinking
        default:
            return .thinking
        }
    }

    /// How many tool calls the transcript has, and the newest one's name. A call that starts
    /// and ends between two looks is only seen this way.
    public var toolTally: (count: Int, newest: String?) {
        var count = 0
        var newest: String?
        for item in items {
            guard case .tools(_, let rows) = item else { continue }
            count += rows.count
            if let last = rows.last { newest = last.name }
        }
        return (count, newest)
    }

    /// How a finished turn ended: an error notice after the last message means it went wrong.
    public var quiffEndState: QuiffState {
        for item in items.reversed() {
            if item.isMessage { break }
            if case .notice(_, let tone, _) = item { return tone == .error ? .error : .done }
        }
        return .done
    }
}

// --- Quiff in an agent's colour -----------------------------------------------------------------

/// Red, green and blue of "#rrggbb", or nil.
public func rgb(_ hex: String) -> (UInt8, UInt8, UInt8)? {
    var text = hex.trimmingCharacters(in: .whitespaces)
    if text.hasPrefix("#") { text.removeFirst() }
    guard text.count == 6, let value = UInt32(text, radix: 16) else { return nil }
    return (UInt8((value >> 16) & 255), UInt8((value >> 8) & 255), UInt8(value & 255))
}

func hsl(_ hex: String) -> (Double, Double, Double)? {
    guard let bytes = rgb(hex) else { return nil }
    let r = Double(bytes.0) / 255
    let g = Double(bytes.1) / 255
    let b = Double(bytes.2) / 255
    let high = max(r, g, b)
    let low = min(r, g, b)
    let l = (high + low) / 2
    if high == low { return (0, 0, l) }
    let d = high - low
    let s = l > 0.5 ? d / (2 - high - low) : d / (high + low)
    var h: Double
    if high == r {
        h = (g - b) / d + (g < b ? 6 : 0)
    } else if high == g {
        h = (b - r) / d + 2
    } else {
        h = (r - g) / d + 4
    }
    h *= 60
    return (h, s, l)
}

func hex(_ h: Double, _ s: Double, _ l: Double) -> String {
    func k(_ n: Double) -> Double { (n + h / 30).truncatingRemainder(dividingBy: 12) }
    let a = s * min(l, 1 - l)
    func f(_ n: Double) -> Double { l - a * max(-1, min(k(n) - 3, 9 - k(n), 1)) }
    let parts = [f(0), f(8), f(4)].map { value -> String in
        let byte = Int((max(0, min(1, value)) * 255).rounded())
        return String(format: "%02X", byte)
    }
    return "#" + parts.joined()
}

/// Quiff's palette for an agent: the body (O) is the agent's colour, the light shade (L) the
/// same hue a little lighter, the eyes (K) and the grey props (G) never change. A colour too dark
/// to read on Gary's dark ground is lifted. Gary's own orange gives the palette Quiff always had.
public func agentPalette(_ colour: String?, base: [String: String]) -> [String: String] {
    guard let colour, colour.lowercased() != Agent.garyColour, let value = hsl(colour) else {
        return base
    }
    let bodyL = max(value.2, 0.42)
    var out = base
    out["O"] = hex(value.0, value.1, bodyL)
    out["L"] = hex(value.0, min(1, value.1 + 0.06), min(0.88, bodyL + 0.14))
    return out
}

/// Paint a sheet's pixels (RGBA, 8 bits each) in another palette: every opaque pixel in a colour
/// of `from` becomes the colour with the same letter in `to`. Colours match within `tolerance`
/// per channel, because decoding a PNG through a colour space can move a value by a step or two.
public func recolor(
    _ pixels: inout [UInt8], from: [String: String], to: [String: String], tolerance: Int = 6
) {
    var pairs: [((Int, Int, Int), (UInt8, UInt8, UInt8))] = []
    for (letter, old) in from.sorted(by: { $0.key < $1.key }) {
        guard let new = to[letter], new.lowercased() != old.lowercased(), let o = rgb(old),
            let n = rgb(new)
        else { continue }
        pairs.append(((Int(o.0), Int(o.1), Int(o.2)), n))
    }
    if pairs.isEmpty { return }
    var index = 0
    while index + 3 < pixels.count {
        if pixels[index + 3] > 200 {
            let r = Int(pixels[index])
            let g = Int(pixels[index + 1])
            let b = Int(pixels[index + 2])
            for (old, new) in pairs
            where abs(r - old.0) <= tolerance && abs(g - old.1) <= tolerance && abs(b - old.2) <= tolerance {
                pixels[index] = new.0
                pixels[index + 1] = new.1
                pixels[index + 2] = new.2
                break
            }
        }
        index += 4
    }
}
