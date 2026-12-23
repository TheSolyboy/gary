import Foundation
import GaryKit
import Testing

@Suite("The Grok subscription (API 43)")
struct GrokTests {
    func state(url: String?, state: String = "waiting", signedIn: Bool = false) throws -> GrokState {
        let link = url.map { "\"\($0)\"" } ?? "null"
        let json = """
            {"installed": true, "install": "curl x", "signed_in": \(signedIn), "enabled": \(signedIn),
             "login": {"state": "\(state)", "url": \(link), "code": "AB12-CD34", "error": null}}
            """
        return try JSONDecoder().decode(GrokState.self, from: Data(json.utf8))
    }

    @Test func readsTheLinkAndTheCode() throws {
        let waiting = try state(url: "https://accounts.x.ai/oauth2/device?user_code=AB12-CD34")
        #expect(waiting.signingIn)
        #expect(waiting.link?.host() == "accounts.x.ai")
        #expect(waiting.login.code == "AB12-CD34")
        #expect(try !state(url: nil, state: "idle").signingIn)
    }

    @Test func opensOnlyPagesOfXai() throws {
        for bad in ["http://x.ai/device", "https://x.ai.evil.com/", "https://notx.ai/"] {
            #expect(try state(url: bad).link == nil)
        }
        #expect(try state(url: nil).link == nil)
    }

    @Test func usageHasTheGrokPlanBesideClaudes() throws {
        let json = """
            {"daily": [], "plan": null, "grok_plan": {"tier": "SuperGrok", "windows": [
              {"key": "grok_week", "label": "week", "percent": 42.5, "left": 57.5, "resets_at": null}]}}
            """
        let usage = try JSONDecoder().decode(Usage.self, from: Data(json.utf8))
        #expect(usage.plan == nil)
        #expect(usage.grokPlan?.windows.first?.percent == 42.5)
    }
}
