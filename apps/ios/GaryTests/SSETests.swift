import Foundation
import GaryKit
import Testing

@Suite("SSE parser")
struct SSETests {
    @Test func readsWhatGaryServeSends() {
        var parser = SSEParser()
        let out = parser.push(
            "id: 1\nevent: text_delta\ndata: {\"type\": \"text_delta\", \"text\": \"Hi\"}\n\n"
                + ": keep-alive\n\n"
                + "id: 2\nevent: stream_end\ndata: {\"type\": \"stream_end\"}\n\n")
        #expect(
            out == [
                SSEMessage(id: "1", event: "text_delta", data: "{\"type\": \"text_delta\", \"text\": \"Hi\"}"),
                SSEMessage(id: "2", event: "stream_end", data: "{\"type\": \"stream_end\"}"),
            ])
    }

    @Test func joinsEventsAcrossAnyChunkBoundaryCRLFIncluded() {
        let bytes = Array("id: 7\r\nevent: x\r\ndata: one\r\ndata: two\r\n\r\nid: 8\rdata: three\r\r".utf8)
        for cut in 1..<bytes.count {
            var parser = SSEParser()
            let out = parser.push(bytes[..<cut]) + parser.push(bytes[cut...]) + parser.end()
            #expect(
                out == [
                    SSEMessage(id: "7", event: "x", data: "one\ntwo"),
                    SSEMessage(id: "8", event: "message", data: "three"),
                ], "cut at \(cut)")
        }
    }

    @Test func keepsTheLastIDAndIgnoresCommentsAndUnknownFields() {
        var parser = SSEParser()
        #expect(parser.push(": hi\nretry: 10\nfoo\n\n").isEmpty)
        #expect(parser.push("id: 3\n\ndata: a\n\n") == [SSEMessage(id: "3", event: "message", data: "a")])
    }

    @Test func handsOverALastEventThatLostItsBlankLine() {
        var parser = SSEParser()
        #expect(parser.push("data: tail").isEmpty)
        #expect(parser.end() == [SSEMessage(event: "message", data: "tail")])
    }

    @Test func decodesUTF8SplitBetweenChunks() {
        let bytes = Array("data: blåbær\n\n".utf8)
        for cut in 1..<bytes.count {
            var parser = SSEParser()
            let out = parser.push(bytes[..<cut]) + parser.push(bytes[cut...])
            #expect(out == [SSEMessage(event: "message", data: "blåbær")], "cut at \(cut)")
        }
    }

    @Test func turnsAMessageIntoAnEvent() {
        let event = WireEvent(
            message: SSEMessage(id: "12", event: "tool_finished", data: #"{"type":"tool_finished","id":"t1","is_error":false,"seconds":0.4}"#))
        #expect(event?.seq == 12)
        #expect(event?.type == "tool_finished")
        #expect(event?.string("id") == "t1")
        #expect(event?.double("seconds") == 0.4)
        #expect(event?.bool("is_error") == false)
        #expect(WireEvent(message: SSEMessage(event: "x", data: "not json")) == nil)
    }
}
