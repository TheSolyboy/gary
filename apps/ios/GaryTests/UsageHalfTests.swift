import Foundation
import GaryKit
import Testing

// Home's half-year grid, with the dates and expectations of
// apps/desktop/src/lib/usageHalf.test.ts.
@Suite("This half of the year")
struct UsageHalfTests {
    let calendar: Calendar = {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "UTC")!
        return calendar
    }()

    func date(_ year: Int, _ month: Int, _ day: Int, hour: Int = 12) -> Date {
        calendar.date(from: DateComponents(year: year, month: month, day: day, hour: hour))!
    }

    /// Wednesday 2 December 2026
    var today: Date { date(2026, 12, 2, hour: 15) }

    @Test func coversJulyToDecemberInWeeksMondayFirst() {
        let g = halfGrid([], today: today, calendar: calendar)
        #expect(g.label == "Jul – Dec 2026")
        // 1 July 2026 is a Wednesday: Monday and Tuesday of the first week are outside
        #expect(g.weeks[0][0] == nil)
        #expect(g.weeks[0][2]?.day == "2026-07-01")
        let cells = g.weeks.flatMap { $0 }.compactMap { $0 }
        #expect(cells.count == 184)
        #expect(cells.last?.day == "2026-12-31")
        #expect(cells.first { $0.today }?.day == "2026-12-02")
        #expect(cells.first { $0.day == "2026-12-03" }?.future == true)
        #expect(g.weeks.count == 27)
    }

    @Test func takesJanuaryToJuneInTheFirstHalf() {
        let g = halfGrid([], today: date(2026, 3, 10), calendar: calendar)
        #expect(g.label == "Jan – Jun 2026")
        let cells = g.weeks.flatMap { $0 }.compactMap { $0 }
        #expect(cells.first?.day == "2026-01-01")
        #expect(cells.last?.day == "2026-06-30")
    }

    @Test func countsTotalsDaysUsedBusiestAndStreaks() {
        let g = halfGrid(
            [
                Usage.Day(day: "2026-06-30", totalTokens: 1000),  // first half: not counted
                Usage.Day(day: "2026-11-25", totalTokens: 5),
                Usage.Day(day: "2026-11-26", totalTokens: 7),
                Usage.Day(day: "2026-11-30", totalTokens: 10),
                Usage.Day(day: "2026-12-01", totalTokens: 200),
                Usage.Day(day: "2026-12-02", totalTokens: 30),
                Usage.Day(day: "2026-12-03", totalTokens: 999),
            ],
            today: today, calendar: calendar)
        #expect(g.total == 252)
        #expect(g.used == 5)
        #expect(g.busiest?.day == "2026-12-01")
        #expect(g.busiest?.level == 4)
        #expect(g.streak == 3)
        #expect(g.longest == 3)
    }

    @Test func namesEachMonthOnceOverTheWeekOfItsFirst() {
        let g = halfGrid([], today: today, calendar: calendar)
        #expect(g.months.map(\.label) == ["Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])
        #expect(g.months[0].column == 0)
    }

    @Test func saysADayAsTheWebDoes() {
        #expect(cellDate("2026-11-24") == "Tue 24 Nov")
        #expect(cellDate("2026-12-02") == "Wed 2 Dec")
    }
}
