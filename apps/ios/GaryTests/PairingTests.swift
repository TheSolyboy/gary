import Foundation
import GaryKit
import Testing

// A connection that arrives from outside (a gary:// link, a scanned code, pasted text) is never used
// at once: it is parsed, named by its address, held in the PairingGate and handed on only when the
// person agrees.

private func link(_ url: String, token: String = "tok") -> URL {
    URL(string: "gary://connect?url=\(percentEncode(url))&token=\(percentEncode(token))")!
}

private let mine = Connection(url: "https://mine.example.com", token: "mine")

private struct NoOffer: Error {}

extension PairingGate {
    /// `receive`, failing the test when it made no offer.
    fileprivate mutating func got(_ connection: Connection, from source: PairingSource, current: Connection?) throws -> PairingOffer {
        guard let made = receive(connection, from: source, current: current) else { throw NoOffer() }
        return made
    }
}

@Suite("Pairing: reading a link")
struct PairingLinkTests {
    @Test func aConnectLinkIsAConnectionToOfferNotToUse() {
        #expect(parseGaryLink(link("https://gary.example.com:7317")) == .connect(Connection(url: "https://gary.example.com:7317", token: "tok")))
        #expect(parseGaryLink(URL(string: "GARY://CONNECT?url=https%3A%2F%2Fa.example&token=t")!) == .connect(Connection(url: "https://a.example", token: "t")))
        // the link the desktop app makes
        #expect(parseGaryLink(URL(string: pairingLink(mine))!) == .connect(mine))
    }

    @Test func aLinkWithoutBothPartsIsNothing() {
        #expect(parseGaryLink(URL(string: "gary://connect?url=https%3A%2F%2Fa.example")!) == .unknown)
        #expect(parseGaryLink(URL(string: "gary://connect?token=t")!) == .unknown)
        #expect(parseGaryLink(URL(string: "gary://connect")!) == .unknown)
    }

    @Test func onlyTheConnectHostIsAConnectLink() {
        #expect(parseGaryLink(URL(string: "gary://elsewhere/connect?url=https%3A%2F%2Fa.example&token=t")!) == .unknown)
        #expect(parseGaryLink(URL(string: "https://connect?url=https%3A%2F%2Fa.example&token=t")!) == .unknown)
        #expect(parseGaryLink(URL(string: "garyx://connect?url=https%3A%2F%2Fa.example&token=t")!) == .unknown)
    }

    @Test func aSessionLinkNamesNoServer() {
        #expect(parseGaryLink(URL(string: "gary://session/s-live")!) == .session("s-live"))
        #expect(parseGaryLink(URL(string: "gary://session/3f2a_9C-1")!) == .session("3f2a_9C-1"))
    }

    @Test func aSessionLinkCannotClimbOutOfThePathItIsPutInto() {
        for bad in ["..%2F..%2Fv1%2Fconfig", "a%2Fb", "..", "a.b", "a%20b", "", "x" + String(repeating: "y", count: 80)] {
            #expect(parseGaryLink(URL(string: "gary://session/\(bad)")!) == .unknown, "\(bad)")
        }
        #expect(!isSessionID("é"))
    }

    @Test func otherLinksAreNothing() {
        #expect(parseGaryLink(URL(string: "gary://settings")!) == .unknown)
        #expect(parseGaryLink(URL(string: "https://gary.example.com")!) == .unknown)
        #expect(parseGaryLink(URL(string: "gary://")!) == .unknown)
    }

    @Test func parsePairingTakesAScannedLinkOrPastedJSONAndNothingLoose() {
        #expect(parsePairing(#"{"url":"http://10.0.0.2:7317","token":"t"}"#) == Connection(url: "http://10.0.0.2:7317", token: "t"))
        #expect(parsePairing("  \(pairingLink(mine))\n") == mine)
        #expect(parsePairing("gary://x/connect?url=https%3A%2F%2Fa.example&token=t") == nil)
        #expect(parsePairing("connect") == nil)
    }
}

@Suite("Pairing: naming the server")
struct PairingAddressTests {
    @Test func namesTheAddressPlainly() throws {
        let a = try #require(serverAddress("https://Gary.Example.com:7317/"))
        #expect(a.text == "https://gary.example.com:7317")
        #expect(a.scheme == "https" && a.host == "gary.example.com" && a.port == 7317 && a.path == "")
        #expect(try #require(serverAddress("gary.example.com")).text == "https://gary.example.com")
        #expect(try #require(serverAddress("192.168.1.20:7317")).text == "http://192.168.1.20:7317")
        #expect(try #require(serverAddress("https://example.com/gary/")).text == "https://example.com/gary")
    }

    @Test func saysWhenTheTokenWouldTravelUnencrypted() throws {
        #expect(try #require(serverAddress("http://203.0.113.9:7317")).plainHTTP)
        #expect(try #require(serverAddress("http://192.168.1.20:7317")).local)
        #expect(!(try #require(serverAddress("http://203.0.113.9:7317")).local))
        #expect(!(try #require(serverAddress("https://gary.example.com")).plainHTTP))
    }

    @Test func flagsAnAddressThatMayLookLikeAnother() throws {
        #expect(try #require(serverAddress("https://xn--e1afmkfd.xn--p1ai")).unusualCharacters)
        // a Cyrillic a in the name: flagged, and never shown as the Latin name it imitates
        let written = try #require(serverAddress("https://g\u{430}ry.example.com"))
        #expect(written.unusualCharacters && written.host != "gary.example.com")
        #expect(!(try #require(serverAddress("https://gary.example.com")).unusualCharacters))
    }

    @Test func refusesWhatIsNotAnAddressTheAppCanUse() {
        for bad in ["", "ftp://example.com", "https://", "javascript:alert(1)", "https://user:pw@example.com", "https://trusted.example@evil.example", "file:///etc/passwd"] {
            #expect(serverAddress(bad) == nil, "\(bad)")
        }
    }

    @Test func writesAnIPv6HostInBrackets() throws {
        #expect(try #require(serverAddress("http://[::1]:7317")).text == "http://[::1]:7317")
    }
}

@Suite("Pairing: the gate")
struct PairingGateTests {
    private let stranger = Connection(url: "https://stranger.example.org", token: " tok\n")

    @Test func holdsAConnectionAndHandsItOnOnlyWhenAgreedTo() throws {
        var gate = PairingGate()
        #expect(gate.offer == nil)
        let offer = try gate.got(stranger, from: .link, current: nil)
        // nothing is handed on by receiving: the connection sits in the offer, in memory
        #expect(gate.offer == offer)
        #expect(offer.address.text == "https://stranger.example.org")
        let handedOn = gate.agree(offer.id)
        let agreed = try #require(handedOn)
        // the token is trimmed, the address written the way the client writes it
        #expect(agreed == Connection(url: "https://stranger.example.org", token: "tok"))
        #expect(gate.offer == nil)
        // once: a second agree for the same offer gives nothing
        #expect(gate.agree(offer.id) == nil)
    }

    @Test func decliningLeavesNothing() throws {
        var gate = PairingGate()
        let offer = try gate.got(stranger, from: .scan, current: mine)
        gate.decline(offer.id)
        #expect(gate.offer == nil)
        #expect(gate.agree(offer.id) == nil)
    }

    @Test func aNewerOfferTakesThePlaceOfTheOneWaitingAndTheOldOneCanNoLongerBeAgreedTo() throws {
        var gate = PairingGate()
        let first = try gate.got(stranger, from: .link, current: nil)
        let second = try gate.got(Connection(url: "https://other.example.org", token: "x"), from: .link, current: nil)
        #expect(gate.offer == second)
        #expect(gate.agree(first.id) == nil)
        #expect(gate.offer == second)  // the stale answer changed nothing
        gate.decline(first.id)
        #expect(gate.offer == second)
        #expect(gate.agree(second.id)?.url == "https://other.example.org")
    }

    @Test func somethingThatNamesNoUsableServerMakesNoOfferAndLeavesTheWaitingOne() throws {
        var gate = PairingGate()
        let waiting = try gate.got(stranger, from: .link, current: nil)
        #expect(gate.receive(Connection(url: "ftp://example.com", token: "t"), from: .paste, current: nil) == nil)
        #expect(gate.receive(Connection(url: "https://example.com", token: "  "), from: .paste, current: nil) == nil)
        #expect(gate.receive(Connection(url: "https://u:p@example.com", token: "t"), from: .link, current: nil) == nil)
        #expect(gate.offer == waiting)
    }

    @Test func declineWithoutAnIdAnswersWhateverWaits() throws {
        var gate = PairingGate()
        _ = try gate.got(stranger, from: .link, current: nil)
        gate.decline()
        #expect(gate.offer == nil)
    }
}

@Suite("Pairing: what the question says")
struct PairingQuestionTests {
    private func offer(_ url: String, from source: PairingSource = .link, current: Connection? = nil) throws -> PairingOffer {
        var gate = PairingGate()
        return try gate.got(Connection(url: url, token: "t"), from: source, current: current)
    }

    @Test func putsTheAddressFirstAndSaysWhatAgreeingDoes() throws {
        let text = try offer("https://stranger.example.org").message
        #expect(text.hasPrefix("https://stranger.example.org\n"))
        #expect(text.contains("sends the token from the link to that server"))
        #expect(text.contains("keeps it as your Gary connection"))
        #expect(text.contains("Only agree if you made this link yourself"))
        #expect(PairingOffer.title == "Connect to this server?")
    }

    @Test func saysWhichConnectionItReplaces() throws {
        #expect(try offer("https://stranger.example.org", current: mine).message.contains("It replaces your current connection to https://mine.example.com."))
        #expect(!(try offer("https://stranger.example.org").message.contains("replaces")))
        // the same server with another token is a replacement too
        #expect(try offer("https://mine.example.com", current: mine).message.contains("replaces the token saved for this server"))
    }

    @Test func warnsOfAnUnencryptedAddressExceptOnTheOwnNetwork() throws {
        #expect(try offer("http://203.0.113.9:7317").message.contains("without encryption"))
        #expect(!(try offer("http://192.168.1.20:7317").message.contains("without encryption")))
        #expect(!(try offer("https://gary.example.com").message.contains("without encryption")))
    }

    @Test func warnsOfLookAlikeAddresses() throws {
        #expect(try offer("https://xn--e1afmkfd.xn--p1ai").message.contains("unusual characters"))
        #expect(!(try offer("https://gary.example.com").message.contains("unusual characters")))
    }

    @Test func callsTheThingByWhatItIs() throws {
        #expect(try offer("https://a.example", from: .scan).message.contains("token from the code"))
        #expect(try offer("https://a.example", from: .paste).message.contains("token from the pasted text"))
    }
}
