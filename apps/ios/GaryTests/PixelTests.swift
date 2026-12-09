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

    // --- the smooth glow ----------------------------------------------------------------------

    @Test func aCellFadesInOverItsThreshold() {
        #expect(ditherFade(0.2, 0.5) == 0)
        #expect(ditherFade(0.5, 0.5) == 0)
        #expect(ditherFade(0.62, 0.5) == 1)
        #expect(ditherFade(0.9, 0.5) == 1)
        let half = ditherFade(0.56, 0.5)
        #expect(abs(half - 0.5) < 1e-9)
        // it only ever rises
        var before = 0.0
        for step in 0...40 {
            let now = ditherFade(0.45 + Double(step) * 0.005, 0.5)
            #expect(now >= before)
            before = now
        }
        // no softness: on or off
        #expect(ditherFade(0.51, 0.5, soft: 0) == 1)
        #expect(ditherFade(0.5, 0.5, soft: 0) == 0)
    }

    // --- the calm area (the chat's transcript) -------------------------------------------------

    @Test func theGlowKeepsOutOfACalmAreaAndComesBackAFeatherAway() {
        // the same numbers as the desktop's pixel.test.ts
        let calm = [CalmArea(left: 100, top: 100, right: 300, bottom: 200)]
        #expect(calmFactor(x: 150, y: 150, calm: calm, feather: 80) == 0)
        #expect(calmFactor(x: 300, y: 150, calm: calm, feather: 80) == 0)
        #expect(abs(calmFactor(x: 340, y: 150, calm: calm, feather: 80) - 0.5) < 1e-9)
        #expect(calmFactor(x: 380, y: 150, calm: calm, feather: 80) == 1)
        #expect(calmFactor(x: 900, y: 900, calm: calm, feather: 80) == 1)
        #expect(calmFactor(x: 5, y: 5, calm: [], feather: 80) == 1)
        // it only ever rises on the way out
        var before = 0.0
        for step in 0...40 {
            let now = calmFactor(x: 150, y: 200 + Double(step) * 3, calm: calm, feather: 80)
            #expect(now >= before)
            before = now
        }
    }

    @Test func theGridLeavesOutWhatACalmAreaTakes() {
        // a phone of 100 x 200 cells of 4 pt, the transcript between the top bar and the composer
        let columns = 100
        let rows = 200
        let calm = [CalmArea(left: 0, top: 100, right: 400, bottom: 700)]
        let plain = GlowGrid(field: .screen, columns: columns, rows: rows)
        let kept = GlowGrid(
            field: .screen, columns: columns, rows: rows,
            keep: { x, y in
                calmFactor(x: (Double(x) + 0.5) * 4, y: (Double(y) + 0.5) * 4, calm: calm, feather: 72)
            })
        #expect(kept.cells.count < plain.cells.count)
        // no cell of the transcript is ever lit, and there is light above and under it
        #expect(!kept.cells.contains(where: { $0.y >= 25 && $0.y < 175 }))
        #expect(kept.cells.contains(where: { $0.y < 25 }))
        #expect(kept.cells.contains(where: { $0.y >= 175 }))
        // a cell far from the transcript is as strong as without it; one near it is weaker
        let far = kept.cells.first(where: { $0.y == 0 })
        let farPlain = plain.cells.first(where: { $0.y == 0 && $0.x == far?.x })
        #expect(far != nil)
        #expect(far?.strength == farPlain?.strength)
        let near = kept.cells.first(where: { $0.y == 20 })
        if let near, let same = plain.cells.first(where: { $0.x == near.x && $0.y == 20 }) {
            #expect(near.strength < same.strength)
        }
        // nothing calm: the same grid
        let untouched = GlowGrid(field: .screen, columns: columns, rows: rows, keep: { _, _ in 1 })
        #expect(untouched == plain)
    }

    @Test func aCalmAreaEndsWhereTheComposerStarts() {
        let area = CalmArea(left: 0, top: 100, right: 400, bottom: 800)
        #expect(area.cut(at: nil) == area)
        #expect(area.cut(at: 900) == area)
        #expect(area.cut(at: 700) == CalmArea(left: 0, top: 100, right: 400, bottom: 700))
        #expect(area.cut(at: 100) == nil)
        #expect(CalmArea(left: 0, top: 0, right: 0, bottom: 10).cut(at: nil) == nil)
    }

    @Test func theGlowPictureIsSmoothFromFrameToFrame() {
        let ramp = [
            GlowColour(red: 0.47, green: 0.2, blue: 0.05, alpha: 0.55),
            GlowColour(red: 0.76, green: 0.38, blue: 0.11, alpha: 0.7),
            GlowColour(red: 0.89, green: 0.5, blue: 0.12),
            GlowColour(red: 1, green: 0.7, blue: 0.36),
        ]
        let grid = GlowGrid(field: .screen, columns: 30, rows: 64)
        let first = grid.pixels(time: 3, ramp: ramp)
        #expect(first.count == 30 * 64 * 4)
        // something is lit, most of it is not, and no colour is brighter than its alpha
        var lit = 0
        for cell in 0..<(30 * 64) {
            let alpha = first[cell * 4 + 3]
            if alpha > 0 { lit += 1 }
            #expect(first[cell * 4] <= alpha)
            #expect(first[cell * 4 + 1] <= alpha)
            #expect(first[cell * 4 + 2] <= alpha)
        }
        #expect(lit > 20)
        #expect(lit < 30 * 64 / 2)
        // a cell that no light reaches stays clear
        #expect(first[(32 * 30 + 15) * 4 + 3] == 0)
        // a thirtieth of a second later no cell has jumped: it fades, it does not pop
        var most = 0
        var time = 3.0
        var last = first
        for _ in 0..<90 {
            time += 1.0 / 30
            let next = grid.pixels(time: time, ramp: ramp)
            for cell in 0..<(30 * 64) {
                most = max(most, abs(Int(next[cell * 4 + 3]) - Int(last[cell * 4 + 3])))
            }
            last = next
        }
        #expect(most > 0)
        #expect(most < 48)
        // the same moment gives the same picture, and nothing to draw gives an empty one
        #expect(grid.pixels(time: 3, ramp: ramp) == first)
        #expect(grid.pixels(time: 3, ramp: []).allSatisfy { $0 == 0 })
        #expect(GlowGrid(field: .screen, columns: 0, rows: 9).pixels(time: 1, ramp: ramp).isEmpty)
        // a cell's light is the wave through its strength plus its own shimmer
        for cell in grid.cells.prefix(40) {
            let wave = cell.strength * (0.7 + 0.3 * sin(3 * 0.9 + GlowField.screen.phase(
                u: Double(cell.x) / 30, v: Double(cell.y) / 64)))
            #expect(abs(grid.light(cell, time: 3) - wave) <= GlowGrid.shimmer + 1e-9)
        }
    }

    // --- the wave while the mic is on ----------------------------------------------------------

    @Test func theVoiceIsReadAsALevel() {
        #expect(voiceLevel(rms: 0) == 0)
        #expect(voiceLevel(rms: -1) == 0)
        #expect(voiceLevel(rms: 0.0005) == 0)
        #expect(voiceLevel(rms: 1) == 1)
        #expect(voiceLevel(rms: 0.05) > 0.5)
        #expect(voiceLevel(rms: 0.05) < voiceLevel(rms: 0.2))

        var envelope = VoiceEnvelope()
        #expect(envelope.level(at: 10) == 0)
        envelope.add(0.2, at: 1)
        envelope.add(0.8, at: 1.1)
        // between two samples: straight from one to the other
        #expect(abs(envelope.level(at: 1.05) - 0.5) < 1e-9)
        #expect(envelope.level(at: 0.5) == 0)
        // it rises at once and falls slowly
        envelope.add(0, at: 1.2)
        #expect(abs(envelope.level(at: 1.2) - 0.48) < 1e-9)
        // after the last sample it dies away in a quarter of a second
        #expect(envelope.level(at: 1.2 + 0.125) < 0.3)
        #expect(envelope.level(at: 1.5) == 0)
        // a sample from the past is not taken, and old ones are let go
        envelope.add(1, at: 1.0)
        #expect(envelope.samples.count == 3)
        for step in 0..<400 { envelope.add(0.5, at: 2 + Double(step) * 0.02) }
        #expect(envelope.samples.count < 320)
        #expect((envelope.samples.first?.time ?? 0) > 3)
        envelope.clear()
        #expect(envelope.samples.isEmpty)
    }

    @Test func theVoiceWaveRisesFromTheMiddleOutward() {
        // a steady voice: the middle stands taller than the edges
        var middle = 0.0
        var edge = 0.0
        for step in 0..<200 {
            let time = Double(step) * 0.033
            middle += voiceBar(column: 20, of: 41, time: time) { _ in 0.8 }
            edge += voiceBar(column: 0, of: 41, time: time) { _ in 0.8 }
        }
        #expect(middle > edge * 1.5)
        // what is said now is in the middle now, and at the edge just under half a second later
        var asked: [Double] = []
        _ = voiceBar(column: 0, of: 41, time: 10) { time in
            asked.append(time)
            return 0
        }
        _ = voiceBar(column: 20, of: 41, time: 10) { time in
            asked.append(time)
            return 0
        }
        #expect(abs(asked[0] - 9.55) < 1e-9)
        #expect(abs(asked[1] - 10) < 1e-9)
        // silence still breathes, a little; and a column never stands taller than the strip
        for column in 0..<41 {
            for step in 0..<60 {
                let time = Double(step) * 0.1
                let quiet = voiceBar(column: column, of: 41, time: time) { _ in 0 }
                #expect(quiet > 0 && quiet < 0.15)
                let loud = voiceBar(column: column, of: 41, time: time) { _ in 1 }
                #expect(loud <= 1)
            }
        }
        #expect(voiceBar(column: 0, of: 0, time: 1, level: { _ in 1 }) == 0)
        // from frame to frame a column moves a little: no popping
        var before = voiceBar(column: 12, of: 41, time: 0) { voiceDemoLevel(at: $0) }
        var most = 0.0
        for step in 1..<300 {
            let now = voiceBar(column: 12, of: 41, time: Double(step) / 30) { voiceDemoLevel(at: $0) }
            most = max(most, abs(now - before))
            before = now
        }
        #expect(most < 0.2)

        // the middle row is always lit; a row above it comes in as the column passes it
        #expect(voiceCell(height: 0, row: 0, half: 3, threshold: 0.5) == 1)
        #expect(voiceCell(height: 0, row: 1, half: 3, threshold: 0.5) == 0)
        #expect(voiceCell(height: 1, row: 3, half: 3, threshold: 0.5) == 1)
        #expect(voiceCell(height: 0.5, row: 3, half: 3, threshold: 0.5) == 0)
        let coming = voiceCell(height: 0.5, row: 2, half: 3, threshold: 0.5)
        #expect(coming > 0 && coming < 1)
        // the dither threshold moves a cell's turn a little, so the top of the wave is soft
        #expect(voiceCell(height: 0.5, row: 2, half: 3, threshold: 0.1) > voiceCell(height: 0.5, row: 2, half: 3, threshold: 0.9))
        #expect(voiceCell(height: 1, row: 1, half: 0, threshold: 0.5) == 0)
        for step in 0..<100 {
            let level = voiceDemoLevel(at: Double(step) * 0.07)
            #expect(level >= 0 && level <= 1)
        }
    }

    // --- the text flight ----------------------------------------------------------------------

    /// A picture `width` by `height` with the given boxes (x, y, w, h) fully covered.
    private func drawn(_ width: Int, _ height: Int, _ boxes: [(Int, Int, Int, Int)]) -> [UInt8] {
        var out = [UInt8](repeating: 0, count: width * height)
        for (x, y, w, h) in boxes {
            for row in y..<(y + h) {
                for column in x..<(x + w) { out[row * width + column] = 255 }
            }
        }
        return out
    }

    @Test func aPictureOfTextIsReadAsCellsInReadingOrder() {
        // two lines of 10: a block on the right of the first, one on the left of the second
        let cells = TextFlight.cells(
            coverage: drawn(20, 20, [(12, 2, 4, 4), (2, 12, 4, 4)]), width: 20, height: 20, cell: 2, lineHeight: 10)
        #expect(cells.count == 8)
        #expect(cells.prefix(4).allSatisfy { $0.y < 10 && $0.x >= 12 })
        #expect(cells.suffix(4).allSatisfy { $0.y >= 10 && $0.x < 6 })
        #expect(cells[0].x <= cells[3].x)
        // a cell needs a third of its pixels covered: one of four is not enough, two are
        #expect(TextFlight.cells(coverage: drawn(4, 4, [(0, 0, 1, 1)]), width: 4, height: 4, cell: 2, lineHeight: 4).isEmpty)
        #expect(TextFlight.cells(coverage: drawn(4, 4, [(0, 0, 2, 1)]), width: 4, height: 4, cell: 2, lineHeight: 4).count == 1)
        #expect(TextFlight.cells(coverage: [], width: 0, height: 0, cell: 2, lineHeight: 10).isEmpty)
        #expect(TextFlight.cells(coverage: [1, 2], width: 4, height: 4, cell: 2, lineHeight: 10).isEmpty)
    }

    @Test func thePixelsOfTheTextFlyToTheSamePlaceInTheMessage() {
        #expect(TextFlight.target(of: 0, sources: 10, targets: 10) == 0)
        #expect(TextFlight.target(of: 9, sources: 10, targets: 10) == 9)
        #expect(TextFlight.target(of: 9, sources: 10, targets: 5) == 4)
        #expect(TextFlight.target(of: 9, sources: 10, targets: 40) == 38)
        #expect(TextFlight.target(of: 0, sources: 0, targets: 5) == nil)
        #expect(TextFlight.target(of: 0, sources: 5, targets: 0) == nil)
        for index in 1..<50 {
            let here = TextFlight.target(of: index, sources: 50, targets: 17) ?? -1
            let before = TextFlight.target(of: index - 1, sources: 50, targets: 17) ?? -1
            #expect(here >= before)
        }

        // they leave in reading order, all land, and none goes backwards or jumps
        let count = 200
        for index in 0..<count {
            #expect(TextFlight.travel(progress: 0, index: index, count: count) == 0)
            #expect(TextFlight.travel(progress: 1, index: index, count: count) == 1)
        }
        #expect(TextFlight.travel(progress: 0.4, index: 0, count: count) > TextFlight.travel(progress: 0.4, index: count - 1, count: count))
        #expect(TextFlight.travel(progress: TextFlight.spread * 0.5, index: count - 1, count: count) == 0)
        let step = 1.0 / 60 / TextFlight.duration
        for index in [0, 57, 199] {
            var before = 0.0
            var progress = 0.0
            while progress <= 1 {
                let now = TextFlight.travel(progress: progress, index: index, count: count)
                #expect(now >= before)
                #expect(now - before < 0.14)
                before = now
                progress += step
            }
        }

        // from the typed text to the message, straying only on the way
        let from = FlightCell(x: 100, y: 500)
        let to = FlightCell(x: 300, y: 120)
        for index in [0, 1, 99] {
            #expect(TextFlight.point(from: from, to: to, travel: 0, index: index) == from)
            let landed = TextFlight.point(from: from, to: to, travel: 1, index: index)
            #expect(abs(landed.x - to.x) < 1e-6 && abs(landed.y - to.y) < 1e-6)
            let middle = TextFlight.point(from: from, to: to, travel: 0.5, index: index)
            #expect(abs(middle.x - 200) <= TextFlight.scatter)
            #expect(abs(middle.y - 310) <= TextFlight.scatter / 2)
        }
        // warm in the air, the text's own colour at both ends
        #expect(TextFlight.warmth(travel: 0) == 0)
        #expect(TextFlight.warmth(travel: 0.5) == 1)
        #expect(TextFlight.warmth(travel: 1) < 1e-9)

        // never more in the air than may be
        let many = (0..<1000).map { FlightCell(x: Double($0), y: 0) }
        let few = TextFlight.thin(many, most: 100)
        #expect(few.count == 100)
        #expect(few[0].x == 0)
        for index in 1..<few.count { #expect(few[index].x > few[index - 1].x) }
        #expect(TextFlight.thin(many, most: 5000) == many)
    }
}
