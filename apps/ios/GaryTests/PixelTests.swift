import Foundation
import GaryKit
import Testing

@Suite("The pixel layer's maths")
struct PixelTests {
    @Test func bayerThresholdsAreSixteenEvenSteps() {
        let sorted = Dither.bayer.sorted()
        #expect(sorted.count == 16)
        for (index, value) in sorted.enumerated() {
            #expect(abs(value - (Double(index) + 0.5) / 16) < 1e-12)
        }
        // the matrix repeats every 4 cells, both ways
        #expect(Dither.threshold(1, 2) == Dither.threshold(5, 6))
        #expect(Dither.threshold(0, 0) == 0.5 / 16)
        #expect(Dither.threshold(1, 0) == 8.5 / 16)
        #expect(Dither.threshold(0, 1) == 12.5 / 16)
    }

    @Test func theFlickerIsTheSameEveryTimeAndBetweenZeroAndOne() {
        for seed in 0..<20 {
            for cell in 0..<40 {
                let value = Dither.hash(cell, cell * 3 + 1, seed)
                #expect(value >= 0 && value <= 1)
                #expect(value == Dither.hash(cell, cell * 3 + 1, seed))
            }
        }
        #expect(Dither.hash(1, 2, 3) != Dither.hash(2, 1, 3))
        // negative cells and large seeds do not trap
        #expect(Dither.hash(-5, -7, 9_000_000_000) >= 0)
    }

    @Test func aGlowIsBrightAtItsLightsAndDarkAwayFromThem() {
        let field = GlowField(blobs: [GlowBlob(x: 0.5, y: 0.5, radiusX: 0.3, radiusY: 0.3, strength: 1)])
        #expect(field.value(u: 0.5, v: 0.5, time: 0) > 0.39)
        #expect(field.value(u: 0.5, v: 0.5, time: 0) <= 1)
        #expect(field.value(u: 0.95, v: 0.5, time: 0) == 0)
        #expect(field.value(u: 0.5, v: 0.05, time: 12) == 0)
        // nothing is drawn where the field is dark, and a level stays inside the ramp
        #expect(field.level(x: 0, y: 0, columns: 40, rows: 40, time: 3) == nil)
        var lit = 0
        for y in 0..<40 {
            for x in 0..<40 {
                if let level = field.level(x: x, y: y, columns: 40, rows: 40, time: 3) {
                    #expect(level >= 0 && level < 4)
                    lit += 1
                }
            }
        }
        #expect(lit > 20)
        #expect(lit < 40 * 40 / 2)
        // an empty grid has no cells
        #expect(field.level(x: 0, y: 0, columns: 0, rows: 0, time: 0) == nil)
    }

    @Test func theGridGivesTheSamePixelsAsThePlainFormula() {
        for (field, columns, rows) in [(GlowField.screen, 30, 64), (GlowField.sidebar, 21, 40)] {
            let grid = GlowGrid(field: field, columns: columns, rows: rows)
            #expect(grid.cells.count > 0)
            #expect(grid.cells.count < columns * rows)
            for time in [0.0, 0.4, 3.3, 17.9, 1234.5] {
                for still in [false, true] {
                    var fromGrid: [Int: Int] = [:]
                    grid.forEachLit(time: time, still: still) { x, y, level in
                        fromGrid[y * columns + x] = level
                    }
                    var plain: [Int: Int] = [:]
                    for y in 0..<rows {
                        for x in 0..<columns {
                            if let level = field.level(
                                x: x, y: y, columns: columns, rows: rows, time: time, flicker: still ? 0 : 0.16)
                            {
                                plain[y * columns + x] = level
                            }
                        }
                    }
                    #expect(!plain.isEmpty)
                    #expect(fromGrid == plain)
                }
            }
        }
        // the wave by two multiplies is the wave by a sine
        let field = GlowField.screen
        for step in 0..<50 {
            let u = Double(step) / 50
            let v = Double(step * 7 % 50) / 50
            let phase = field.phase(u: u, v: v)
            let time = Double(step) * 0.37
            let split = sin(time * 0.9) * cos(phase) + cos(time * 0.9) * sin(phase)
            #expect(abs(split - sin(time * 0.9 + phase)) < 1e-12)
            #expect(abs(field.strength(u: u, v: v) * (0.7 + 0.3 * split) - field.value(u: u, v: v, time: time)) < 1e-12)
        }
        // nothing to draw on an empty grid
        #expect(GlowGrid(field: field, columns: 0, rows: 10).cells.isEmpty)
    }

    @Test func theScreenGlowStaysLowBehindText() {
        // the phone's ground never reaches the two bright colours of the ramp
        for time in [0.0, 1.3, 7.7, 40.0] {
            for y in 0..<50 {
                for x in 0..<24 {
                    let value = GlowField.screen.value(u: Double(x) / 24, v: Double(y) / 50, time: time)
                    #expect(value < 0.56)
                }
            }
        }
    }

    @Test func anEdgeIsSolidOnItsOwnSideAndGoneAcross() {
        for time in [0.0, 2.5, 9.0] {
            for step in 0..<20 {
                let along = Double(step) / 20 * 3
                #expect(edgeValue(along: along, across: 0, time: time) >= 1)
                #expect(edgeValue(along: along, across: 1, time: time) == 0)
            }
        }
    }

    @Test func aSweepStartsAndEndsOffTheButton() {
        var litAtStart = 0
        var litAtEnd = 0
        var litMidway = 0
        for y in 0..<10 {
            for x in 0..<40 {
                if sweepLit(x: x, y: y, columns: 40, progress: 0) { litAtStart += 1 }
                if sweepLit(x: x, y: y, columns: 40, progress: 1) { litAtEnd += 1 }
                if sweepLit(x: x, y: y, columns: 40, progress: 0.5) { litMidway += 1 }
            }
        }
        #expect(litAtStart == 0)
        #expect(litAtEnd == 0)
        #expect(litMidway > 50)
    }

    @Test func aHoldFillsWhilePressedAndApprovesWhenFull() {
        var hold = HoldProgress(fill: 1.2, drain: 0.38)
        #expect(hold.value(at: 100) == 0)
        hold.press(at: 100)
        #expect(hold.pressing)
        #expect(abs(hold.value(at: 100.6) - 0.5) < 1e-9)
        #expect(hold.value(at: 101.2) == 1)
        #expect(hold.value(at: 105) == 1)
        hold.complete()
        #expect(hold.completed)
        #expect(!hold.pressing)
        #expect(hold.value(at: 0) == 1)
        // nothing moves a finished hold
        hold.press(at: 200)
        hold.release(at: 201)
        #expect(hold.value(at: 300) == 1)
    }

    @Test func lettingGoEarlyDrainsTheBar() {
        var hold = HoldProgress(fill: 1.2, drain: 0.38)
        hold.press(at: 10)
        hold.release(at: 10.6)
        #expect(!hold.pressing)
        #expect(!hold.completed)
        #expect(abs(hold.value(at: 10.6) - 0.5) < 1e-9)
        #expect(abs(hold.value(at: 10.6 + 0.19) - 0) < 1e-9)
        #expect(hold.value(at: 12) == 0)
        // pressing again while it drains starts from where the bar stands, and is full one
        // whole hold later
        hold = HoldProgress(fill: 1.2, drain: 0.38)
        hold.press(at: 0)
        hold.release(at: 0.6)
        hold.press(at: 0.6 + 0.038)
        #expect(abs(hold.value(at: 0.638) - 0.4) < 1e-9)
        #expect(hold.value(at: 0.638 + 1.19) < 1)
        #expect(hold.value(at: 0.638 + 1.2) == 1)
        hold.reset()
        #expect(hold.value(at: 50) == 0)
        #expect(!hold.pressing)
    }

    @Test func aSegmentGoesThroughThreeLevels() {
        // 10 segments: segment 4 fills between 0.4 and 0.5
        #expect(HoldProgress.level(progress: 0.4, segment: 4, of: 10) == 0)
        #expect(HoldProgress.level(progress: 0.44, segment: 4, of: 10) == 1)
        #expect(HoldProgress.level(progress: 0.47, segment: 4, of: 10) == 2)
        #expect(HoldProgress.level(progress: 0.5, segment: 4, of: 10) == 3)
        #expect(HoldProgress.level(progress: 0.5, segment: 5, of: 10) == 0)
        let empty = (0..<10).map { HoldProgress.level(progress: 0, segment: $0, of: 10) }
        let full = (0..<10).map { HoldProgress.level(progress: 1, segment: $0, of: 10) }
        #expect(empty == Array(repeating: 0, count: 10))
        #expect(full == Array(repeating: 3, count: 10))
        // out of range is clamped
        #expect(HoldProgress.level(progress: 2, segment: 9, of: 10) == 3)
        #expect(HoldProgress.level(progress: -1, segment: 0, of: 10) == 0)
        #expect(HoldProgress.level(progress: 0.5, segment: 0, of: 0) == 0)
    }

    @Test func steppedCornersWalkThePixelGrid() {
        let points = steppedCorners(width: 100, height: 40, step: 3, steps: 2)
        #expect(points.count == 20)
        #expect(
            Array(points.prefix(5)) == [
                CGPoint(x: 0, y: 6), CGPoint(x: 3, y: 6), CGPoint(x: 3, y: 3), CGPoint(x: 6, y: 3), CGPoint(x: 6, y: 0),
            ])
        #expect(
            Array(points[5..<10]) == [
                CGPoint(x: 94, y: 0), CGPoint(x: 94, y: 3), CGPoint(x: 97, y: 3), CGPoint(x: 97, y: 6),
                CGPoint(x: 100, y: 6),
            ])
        #expect(
            Array(points[10..<15]) == [
                CGPoint(x: 100, y: 34), CGPoint(x: 97, y: 34), CGPoint(x: 97, y: 37), CGPoint(x: 94, y: 37),
                CGPoint(x: 94, y: 40),
            ])
        #expect(
            Array(points[15..<20]) == [
                CGPoint(x: 6, y: 40), CGPoint(x: 6, y: 37), CGPoint(x: 3, y: 37), CGPoint(x: 3, y: 34),
                CGPoint(x: 0, y: 34),
            ])
        // every edge runs along the grid: each step moves along one axis only
        for (index, point) in points.enumerated() {
            let next = points[(index + 1) % points.count]
            #expect(point.x == next.x || point.y == next.y)
        }
    }

    @Test func aSmallControlGetsFewerStepsOrNone() {
        // 10 pt high: only one 3 pt step fits in half of it
        #expect(steppedCorners(width: 60, height: 10, step: 3, steps: 3).count == 12)
        // too small for any step: a plain rectangle
        #expect(
            steppedCorners(width: 4, height: 4, step: 3, steps: 2) == [
                CGPoint(x: 0, y: 0), CGPoint(x: 4, y: 0), CGPoint(x: 4, y: 4), CGPoint(x: 0, y: 4),
            ])
        #expect(steppedCorners(width: 0, height: 10, step: 3, steps: 2).isEmpty)
    }
}
