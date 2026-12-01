import Foundation
import GaryKit
import Testing

/// Every memory of the bank (API 13): the compact graph answer, kept in Caches/ and asked for
/// again with If-None-Match.
@Suite("The whole bank's graph")
struct GraphStoreTests {
    private let compact = Data(
        #"{"bank":"gary","total":2,"shape":"compact","fields":["id","fact_type","saved","text","semantic","temporal","entity","causal"],"nodes":[["a","world",1795860000,"Ola keeps his bike in Bergen",1,0,1,0],["b","observation",null,"Ola likes bikes",1,0,0,0]],"edges":[[0,1,0.5,1]]}"#
            .utf8)

    @Test func theCompactShapeBecomesMemories() throws {
        let graph = try MemoryGraph(raw: compact)
        #expect(graph.bank == "gary")
        #expect(graph.total == 2)
        #expect(graph.ids == ["a", "b"])
        #expect(graph.nodes[0].text == "Ola keeps his bike in Bergen")
        #expect(graph.nodes[0].factType == "world")
        #expect(graph.nodes[0].mentionedAt?.hasPrefix("2026-11-28") == true)
        #expect(graph.nodes[1].date == nil)
        #expect(graph.kinds == ["world": 1, "observation": 1])
    }

    @Test func theFullShapeStillReads() throws {
        let full = Data(#"{"bank":"gary","total":1,"nodes":[{"id":"a","text":"x"}],"edges":[]}"#.utf8)
        #expect(try MemoryGraph(raw: full).ids == ["a"])
    }

    @Test func theEtagIsTheOneGaryGives() {
        // gary/memory/graphcache.py: the first 20 hex digits of the body's SHA-1, and the shape
        let tag = GraphStore.etag(of: Data("abc".utf8))
        #expect(tag == "\"a9993e364706816aba3e-compact\"")
    }

    @Test func aKeptGraphSurvivesAColdStartPerBankAndGoesOnClear() {
        let place = FileManager.default.temporaryDirectory
            .appendingPathComponent("graphs-\(UUID().uuidString)", isDirectory: true)
        defer { try? FileManager.default.removeItem(at: place) }
        GraphStore(folder: place).keep(compact, bank: nil)
        let again = GraphStore(folder: place)
        #expect(again.kept(bank: nil) == compact)
        #expect(again.kept(bank: "seneca") == nil)
        again.clear()
        #expect(GraphStore(folder: place).kept(bank: nil) == nil)
    }
}
