import Foundation

// Small pure helpers for the pages the side bar opens: cron in words (Jobs, the port of
// apps/desktop/src/lib/cron.ts), Home's month strip (apps/desktop/src/lib/usageMonth.ts), its
// half-year grid (usageHalf.ts) and the speech languages for voice input.

// --- cron --------------------------------------------------------------------------------------

private let weekdays = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]

private func two(_ value: Int) -> String { value < 10 ? "0\(value)" : "\(value)" }

private func whole(_ field: Substring, _ max: Int) -> Int? {
    guard !field.isEmpty, field.allSatisfy(\.isNumber), let value = Int(field), value <= max else { return nil }
    return value
}

/// Five fields, each made of the characters cron allows. Not a full check: gary serve checks.
public func looksLikeCron(_ expression: String) -> Bool {
    let fields = expression.split(whereSeparator: \.isWhitespace)
    let allowed = Set("0123456789*,/-abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")
    return fields.count == 5 && fields.allSatisfy { $0.allSatisfy { allowed.contains($0) } }
}

private func dayWords(_ field: Substring) -> String? {
    if field == "*" { return nil }
    if field == "1-5" { return "weekdays" }
    if field == "0,6" || field == "6,0" { return "weekends" }
    var names: [String] = []
    for part in field.split(separator: ",") {
        guard let day = whole(part, 7) else { return "" }
        names.append(weekdays[day % 7] + "s")
    }
    return names.joined(separator: ", ")
}

private func step(_ field: Substring) -> Substring? {
    guard field.hasPrefix("*/") else { return nil }
    let rest = field.dropFirst(2)
    return !rest.isEmpty && rest.allSatisfy(\.isNumber) ? rest : nil
}

/// "every day at 07:00", "weekdays at 07:30", "every 15 minutes", or the expression itself.
public func describeCron(_ expression: String) -> String {
    let raw = expression.trimmingCharacters(in: .whitespaces)
    guard looksLikeCron(raw) else { return raw }
    let f = raw.split(whereSeparator: \.isWhitespace)
    let (minute, hour, dom, month, dow) = (f[0], f[1], f[2], f[3], f[4])
    guard month == "*" else { return raw }
    if minute == "*", hour == "*", dom == "*", dow == "*" { return "every minute" }
    if let n = step(minute), hour == "*", dom == "*", dow == "*" { return "every \(n) minutes" }
    guard let m = whole(minute, 59) else { return raw }
    if hour == "*", dom == "*", dow == "*" { return m == 0 ? "every hour" : "every hour at :\(two(m))" }
    if let n = step(hour), dom == "*", dow == "*" { return "every \(n) hours at :\(two(m))" }
    let hours = hour.split(separator: ",").map { whole($0, 23) }
    guard !hours.contains(where: { $0 == nil }) else { return raw }
    let times = hours.map { "\(two($0!)):\(two(m))" }.joined(separator: " and ")
    let days = dayWords(dow)
    if days == "" { return raw }
    if dom == "*" { return days.map { "\($0) at \(times)" } ?? "every day at \(times)" }
    guard let date = whole(dom, 31), days == nil else { return raw }
    return "day \(date) of every month at \(times)"
}

/// Schedules to start from in the job form.
public let cronPresets: [(label: String, cron: String)] = [
    ("Every morning", "0 7 * * *"),
    ("Weekdays", "30 7 * * 1-5"),
    ("Every hour", "0 * * * *"),
    ("Mondays", "0 9 * * 1"),
]

// --- the month strip ---------------------------------------------------------------------------

public struct MonthCell: Sendable, Equatable, Identifiable {
    public var day: String
    /// Day of the month, 1 to 31.
    public var date: Int
    public var tokens: Int
    /// 0 (none) to 4 (the busiest quarter).
    public var level: Int
    public var today: Bool
    /// After today: drawn as a faint outline.
    public var future: Bool

    public var id: String { day }
}

public struct MonthGrid: Sendable, Equatable {
    public var days: [MonthCell]
    public var total: Int
    /// Days with any use so far.
    public var used: Int
    /// The busiest day.
    public var peak: MonthCell?
}

func quantile(_ sorted: [Int], _ q: Double) -> Double {
    guard !sorted.isEmpty else { return 0 }
    let at = Double(sorted.count - 1) * q
    let low = Int(at.rounded(.down))
    let high = Int(at.rounded(.up))
    return Double(sorted[low]) + Double(sorted[high] - sorted[low]) * (at - Double(low))
}

/// Level 0 to 4 of a day's tokens against the month's quartiles. The busiest day is always 4.
public func monthLevel(_ tokens: Int, steps: [Double], max: Int) -> Int {
    if tokens <= 0 { return 0 }
    if tokens >= max { return 4 }
    let t = Double(tokens)
    if t > steps[2] { return 4 }
    if t > steps[1] { return 3 }
    if t > steps[0] { return 2 }
    return 1
}

/// The month that holds `today`, a cell per day, from `daily` (YYYY-MM-DD and tokens).
public func monthGrid(_ daily: [Usage.Day], today: Date = Date(), calendar: Calendar = .current) -> MonthGrid {
    let parts = calendar.dateComponents([.year, .month, .day], from: today)
    let year = parts.year ?? 2026
    let month = parts.month ?? 1
    let now = parts.day ?? 1
    let count = calendar.range(of: .day, in: .month, for: today)?.count ?? 30
    var byDay: [String: Int] = [:]
    for day in daily { byDay[day.day] = day.totalTokens }
    let iso = { (date: Int) in "\(year)-\(two(month))-\(two(date))" }
    let tokens = (1...count).map { byDay[iso($0)] ?? 0 }
    let used = tokens.filter { $0 > 0 }.sorted()
    let steps = [quantile(used, 0.25), quantile(used, 0.5), quantile(used, 0.75)]
    let max = used.last ?? 0
    let days = tokens.enumerated().map { index, value in
        MonthCell(
            day: iso(index + 1), date: index + 1, tokens: value,
            level: monthLevel(value, steps: steps, max: max), today: index + 1 == now, future: index + 1 > now)
    }
    let peak = days.filter { $0.tokens > 0 }.max { $0.tokens < $1.tokens }
    return MonthGrid(days: days, total: tokens.reduce(0, +), used: used.count, peak: peak)
}

// --- this half of the year ----------------------------------------------------------------------

// Home's usage card (the port of apps/desktop/src/lib/usageHalf.ts): this half of the year
// (January to June, or July to December) as a GitHub-style grid, a column per week (Monday on
// top) and a square per day. Days outside the half are left out; days after today are faint
// outlines. Colours come in five steps from the quartiles of the half's days that had any use.

private let monthNames = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

public struct YearCell: Sendable, Equatable, Identifiable {
    /// YYYY-MM-DD, local.
    public var day: String
    public var tokens: Int
    /// 0 (none) to 4 (the busiest quarter).
    public var level: Int
    public var today: Bool
    /// After today: drawn as a faint outline.
    public var future: Bool

    public var id: String { day }
}

public struct HalfGrid: Sendable, Equatable {
    public struct MonthLabel: Sendable, Equatable {
        /// The week (column) that holds the month's 1st.
        public var column: Int
        public var label: String
    }

    /// "Jul – Dec 2026".
    public var label: String
    /// A column per week, 7 slots Monday first; nil where a day is outside the half.
    public var weeks: [[YearCell?]]
    /// A month's short name over the column that holds its 1st.
    public var months: [MonthLabel]
    public var total: Int
    /// Days with any use.
    public var used: Int
    public var busiest: YearCell?
    /// Days in a row with use, ending today (or yesterday, when today has none yet).
    public var streak: Int
    public var longest: Int
}

/// The half of the year that holds `today`, from `daily` (YYYY-MM-DD and tokens).
public func halfGrid(_ daily: [Usage.Day], today: Date = Date(), calendar: Calendar = .current) -> HalfGrid {
    var byDay: [String: Int] = [:]
    for day in daily { byDay[day.day] = day.totalTokens }
    let now = calendar.startOfDay(for: today)
    let parts = calendar.dateComponents([.year, .month], from: now)
    let year = parts.year ?? 2026
    let firstMonth = (parts.month ?? 1) <= 6 ? 1 : 7
    let start = calendar.date(from: DateComponents(year: year, month: firstMonth, day: 1)) ?? now
    let after = calendar.date(byAdding: .month, value: 6, to: start) ?? now
    let count = calendar.dateComponents([.day], from: start, to: after).day ?? 0
    let todayIndex = calendar.dateComponents([.day], from: start, to: now).day ?? 0
    // Monday on top: how many slots of the first week come before the 1st
    let lead = (calendar.component(.weekday, from: start) + 5) % 7

    var cells: [YearCell] = []
    var months: [HalfGrid.MonthLabel] = []
    for index in 0..<count {
        let date = calendar.date(byAdding: .day, value: index, to: start) ?? start
        let d = calendar.dateComponents([.year, .month, .day], from: date)
        let month = d.month ?? 1
        let dayOfMonth = d.day ?? 1
        if dayOfMonth == 1 { months.append(HalfGrid.MonthLabel(column: (lead + index) / 7, label: monthNames[month - 1])) }
        let iso = "\(d.year ?? year)-\(two(month))-\(two(dayOfMonth))"
        let future = index > todayIndex
        cells.append(
            YearCell(day: iso, tokens: future ? 0 : byDay[iso] ?? 0, level: 0, today: index == todayIndex, future: future))
    }

    let used = cells.map(\.tokens).filter { $0 > 0 }.sorted()
    let steps = [quantile(used, 0.25), quantile(used, 0.5), quantile(used, 0.75)]
    let max = used.last ?? 0
    for index in cells.indices { cells[index].level = monthLevel(cells[index].tokens, steps: steps, max: max) }

    let columns = (lead + count + 6) / 7
    var weeks: [[YearCell?]] = Array(repeating: Array(repeating: nil, count: 7), count: columns)
    for (index, cell) in cells.enumerated() {
        let slot = lead + index
        weeks[slot / 7][slot % 7] = cell
    }

    let past = cells.filter { !$0.future }
    var longest = 0
    var run = 0
    for cell in past {
        run = cell.tokens > 0 ? run + 1 : 0
        longest = Swift.max(longest, run)
    }
    var streak = 0
    // today without use yet does not break the streak
    var i = past.count - 1
    if i >= 0 && past[i].tokens == 0 { i -= 1 }
    while i >= 0 && past[i].tokens > 0 {
        streak += 1
        i -= 1
    }
    var busiest: YearCell? = nil
    for cell in past where cell.tokens > (busiest?.tokens ?? 0) { busiest = cell }
    return HalfGrid(
        label: "\(monthNames[firstMonth - 1]) – \(monthNames[firstMonth + 4]) \(year)",
        weeks: weeks, months: months, total: past.reduce(0) { $0 + $1.tokens }, used: used.count,
        busiest: busiest, streak: streak, longest: longest)
}

/// "Tue 24 Nov" for a day (YYYY-MM-DD), as the web says it.
public func cellDate(_ day: String) -> String {
    let parts = day.split(separator: "-").compactMap { Int($0) }
    guard parts.count == 3, (1...12).contains(parts[1]) else { return day }
    var calendar = Calendar(identifier: .gregorian)
    calendar.timeZone = TimeZone(identifier: "UTC") ?? calendar.timeZone
    guard let date = calendar.date(from: DateComponents(year: parts[0], month: parts[1], day: parts[2])) else { return day }
    let weekday = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"][calendar.component(.weekday, from: date) - 1]
    return "\(weekday) \(parts[2]) \(monthNames[parts[1] - 1])"
}

// --- speech languages --------------------------------------------------------------------------

/// The speech language the mic uses: empty is Automatic (the phone's language).
public struct SpeechChoice: Sendable, Equatable, Identifiable, Hashable {
    /// A BCP-47 identifier (nb-NO, en-US), or "" for Automatic.
    public var id: String
    public var name: String
}

/// Languages first in the list: Norwegian Bokmål, then English, then the rest by name.
public let speechFirst = ["nb-NO", "en-US", "en-GB"]

/// Every language the recogniser knows, named in English (the app's language), Automatic first,
/// then `speechFirst`, then the rest by name. Identifiers come as Apple gives them (nb-NO or
/// nb_NO); they are written with a dash.
public func speechChoices(_ identifiers: [String], automatic: String = "Automatic") -> [SpeechChoice] {
    let english = Locale(identifier: "en_US")
    var seen = Set<String>()
    var list: [SpeechChoice] = []
    for raw in identifiers {
        let id = raw.replacingOccurrences(of: "_", with: "-")
        guard seen.insert(id).inserted else { continue }
        let name = english.localizedString(forIdentifier: id) ?? id
        list.append(SpeechChoice(id: id, name: name))
    }
    list.sort { a, b in
        let ra = speechFirst.firstIndex(of: a.id) ?? Int.max
        let rb = speechFirst.firstIndex(of: b.id) ?? Int.max
        if ra != rb { return ra < rb }
        return a.name.localizedCaseInsensitiveCompare(b.name) == .orderedAscending
    }
    return [SpeechChoice(id: "", name: automatic)] + list
}

/// The locale a recording uses: the chosen one, else the phone's first language. `phone` is the
/// phone's own list of languages (Settings > General > Language). `Locale.current` is not that:
/// it is the language the app runs in, and the app is in English only, so Automatic listened
/// for English on a Norwegian phone.
public func speechLocale(
    _ chosen: String?, phone: [String] = Locale.preferredLanguages, current: Locale = .current
) -> Locale {
    if let chosen, !chosen.isEmpty { return Locale(identifier: chosen) }
    if let first = phone.first(where: { !$0.isEmpty }) { return Locale(identifier: first) }
    return current
}
