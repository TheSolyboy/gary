import Foundation
import GaryKit
import Testing

// The side bar's pages (round 3): config, features, skills, learning, the month strip, cron in
// words and the speech languages. The JSON is cut from a real gary serve (API 13).

private let realConfig = ##"""
{"model": "claude/claude-opus-5-5", "effort": "medium", "fallback": [], "efforts": ["low", "medium", "high"],
 "approval": {"mode": "ask"},
 "memory": {"enabled": true, "auto_retain": true, "bank": "gary", "running": true},
 "mcp_servers": [{"name": "laptop", "enabled": true, "transport": "http", "state": "down", "tools": 0,
                  "error": "no answer within 4 s"}],
 "learning": {"live": true, "dream": true, "dream_at": "03:30", "dream_model": null},
 "agents": [{"id": "gary", "name": "Gary", "colour": "#f2902b", "model": null, "effort": null, "bank": null,
             "prompt_text": ""}],
 "channels": [{"name": "telegram", "enabled": false, "allow": [], "agent": "gary", "token": false,
               "running": false, "connected": false, "bot": null, "last_error": null, "last_error_at": null}],
 "serve": {"web": true, "web_running": true}, "ui": {"mascot": true}, "artifacts": {"enabled": true},
 "secrets": {"ANTHROPIC_API_KEY": false, "OPENAI_API_KEY": true},
 "providers": {"list": [{"name": "claude", "type": "anthropic", "access": "subscription"}],
               "subscription": "claude", "claude_code_login": true},
 "restart": [], "path": "/home/alex/.gary/config.toml"}
"""##

private let realLearning = ##"""
{"agent": "gary", "agents": [{"id": "gary", "name": "Gary", "colour": "#f2902b"}],
 "lessons": [{"id": 3, "agent": "gary", "text": "Answer in English.", "kind": "rule", "source": "live",
              "session_id": "s1", "message_id": 4, "evidence": [], "created_at": 1, "updated_at": 2,
              "times_shown": 1, "times_used": 2, "last_used_at": null, "status": "active", "locked": false,
              "in_prompt": true, "session_title": "Hello"}],
 "cap": {"rules": 12, "chars": 2000},
 "log": [{"id": 9, "at": 1795750231.0, "agent": "gary", "source": "dreaming", "action": "memory_merged",
          "target": "98b1, 38b6",
          "before": {"bank": "gary", "items": [{"id": "98b1", "text": "Hue via Pip", "state": "valid"},
                                               {"id": "38b6", "text": "No Google Assistant", "state": "valid"}]},
          "after": {"bank": "gary", "items": [{"id": "98b1", "text": "Hue via Pip", "state": "valid"},
                                              {"id": "38b6", "text": "No Google Assistant", "state": "invalidated"}]},
          "session_id": null, "dream_id": 2, "note": "already in the fuller fact", "undo": "partial",
          "undone_at": null, "undone_by": null, "undo_note": "Undo makes the facts valid again",
          "session_title": null, "session_kind": null},
         {"id": 8, "at": 1795750000.0, "agent": "gary", "source": "live", "action": "lesson_added",
          "target": "#3", "before": null, "after": [{"id": 3, "text": "Answer in English.", "status": "active"}],
          "session_id": "s1", "dream_id": null, "note": "", "undo": "yes", "undone_at": null,
          "session_title": "Hello", "session_kind": "chat"}],
 "dreams": [{"id": 2, "agent": "gary", "started_at": 1795750000.0, "finished_at": 1795750100.0,
             "status": "done", "sessions": 3, "requests": 4, "tokens": 900, "session_id": "d2",
             "summary": "Merged two facts.", "error": null},
            {"id": 4, "agent": "gary", "started_at": 1795923048.6, "finished_at": 1795923048.6,
             "status": "skipped", "sessions": 0, "requests": 0, "tokens": 0, "session_id": null,
             "summary": "No new sessions.", "error": null}],
 "dreaming": false, "next_dream": 1796009400.0, "memory": true,
 "settings": {"live": true, "dream": true, "dream_at": "03:30", "dream_model": null}}
"""##

private func decode<T: Decodable>(_ json: String, as type: T.Type = T.self) throws -> T {
    try JSONDecoder().decode(T.self, from: Data(json.utf8))
}

@Suite("Settings, Skills and Learning")
struct PagesTests {
    @Test func readsTheWholeConfig() throws {
        let config: ConfigState = try decode(realConfig)
        #expect(config.model == "claude/claude-opus-5-5")
        #expect(config.memory?.bank == "gary" && config.memory?.running == true)
        #expect(config.learning?.dreamAt == "03:30")
        #expect(config.mcpServers.first?.error == "no answer within 4 s")
        #expect(config.agents?.first?.model == nil)
        #expect(config.channel("telegram")?.enabled == false)
        #expect(config.serve?.web == true && config.ui?.mascot == true)
        #expect(config.secrets["OPENAI_API_KEY"] == true)
        #expect(config.providers?.subscription == "claude")
        #expect(config.path.hasSuffix("config.toml"))
    }

    @Test func anOldConfigStillDecodes() throws {
        let config: ConfigState = try decode(#"{"model": "m", "efforts": [], "restart": []}"#)
        #expect(config.learning == nil && config.mcpServers.isEmpty && config.secrets.isEmpty)
    }

    @Test func everyFeatureReadsARealConfig() throws {
        let config: ConfigState = try decode(realConfig)
        let shown = features.filter { $0.read(config) != nil }.map(\.id)
        // Discord is not in this config's channels, so its row is left out, as on the desktop
        #expect(shown == ["memory", "auto_retain", "learning", "dreaming", "artifacts", "telegram", "web", "mascot"])
        #expect(
            features.map(\.id) == [
                "memory", "auto_retain", "learning", "dreaming", "artifacts", "review", "suggestions", "orchestrator", "telegram",
                "discord", "themes_market", "voice", "web", "mascot",
            ])
        let memory = features[0]
        #expect(memory.patch(false) == ["memory": .object(["enabled": .bool(false)])])
        #expect(memory.whenItApplies == "takes effect after restart")
        let telegram = try #require(features.first { $0.id == "telegram" })
        #expect(telegram.patch(true) == ["channels": .object(["telegram": .object(["enabled": .bool(true)])])])
        #expect(features[4].patch(false) == ["artifacts": .object(["enabled": .bool(false)])])
    }

    /// API 20 adds review after build and next steps as buttons (the real daemon's keys).
    @Test func reviewAndNextStepsAreFeaturesWhenGaryHasThem() throws {
        let json = realConfig.replacingOccurrences(
            of: #""artifacts": {"enabled": true},"#,
            with: #""artifacts": {"enabled": true}, "review": {"enabled": false, "max_rounds": 2, "model": ""}, "suggestions": {"enabled": true},"#
        )
        let config: ConfigState = try decode(json)
        #expect(config.review?.enabled == false && config.review?.maxRounds == 2 && config.review?.model == "")
        #expect(config.suggestions?.enabled == true)
        let review = try #require(features.first { $0.id == "review" })
        let steps = try #require(features.first { $0.id == "suggestions" })
        #expect(review.read(config) == false && steps.read(config) == true)
        #expect(review.name == "Review after build" && review.section == .tools)
        #expect(steps.name == "Next steps as buttons" && steps.section == nil)
        #expect(review.patch(true) == ["review": .object(["enabled": .bool(true)])])
        #expect(steps.patch(false) == ["suggestions": .object(["enabled": .bool(false)])])
        #expect(review.restart == nil && steps.restart == nil)
    }

    @Test func savingNeedsMemory() throws {
        let off: ConfigState = try decode(
            #"{"model": "m", "efforts": [], "restart": [], "memory": {"enabled": false, "auto_retain": true, "bank": "gary", "running": false}}"#)
        let auto = features.first { $0.id == "auto_retain" }!
        #expect(blockedBy(auto, off)?.id == "memory")
        #expect(blockedBy(auto, try decode(realConfig)) == nil)
    }

    @Test func settingsHasTheDesktopGroups() {
        #expect(SettingsPage.groups.map(\.title) == ["Gary", "Capabilities", "App"])
        #expect(SettingsPage.groups[0].pages == [.general, .features, .agents, .providers])
        #expect(SettingsPage.groups[1].pages == [.memory, .learning, .tools, .channels])
        #expect(SettingsPage.groups.flatMap(\.pages).count == SettingsPage.allCases.count)
    }

    @Test func agentIDs() {
        #expect(agentSlug("Mr. Merlin") == "mr-merlin")
        #expect(agentSlug("Søster Ål") == "soster-al" || agentSlug("Søster Ål") == "s-ster-al")
        #expect(isAgentID("merlin_2"))
        #expect(!isAgentID("-x") && !isAgentID("") && !isAgentID("Merlin"))
    }

    @Test func groupsSkills() throws {
        let list: SkillList = try decode(
            ##"{"root": "/home/alex/.gary/skills", "skills": [{"name": "b", "description": "Bee", "path": "/x", "category": "media"}, {"name": "a", "description": "Ant", "path": "/y", "category": null}, {"name": "c", "description": "Cat", "path": "/z", "category": "media"}]}"##)
        let groups = groupSkills(list.skills, query: "")
        #expect(groups.map(\.category) == ["", "media"])
        #expect(groups[1].skills.map(\.name) == ["b", "c"])
        #expect(groupSkills(list.skills, query: "cat").flatMap(\.skills).map(\.name) == ["c"])
        #expect(homePath(list.root) == "~/.gary/skills")
    }

    @Test func readsASkill() throws {
        let skill: SkillDetail = try decode(
            ##"{"name": "x", "description": "d", "path": "/p", "category": null, "meta": {"name": "x", "description": "d", "tags": ["a", "b"], "version": "1.0"}, "body": "# X", "files": ["references/a.md"]}"##)
        #expect(skill.extraMeta.map(\.key) == ["tags", "version"])
        #expect(skill.extraMeta[0].value == "a, b")
        #expect(skill.files == ["references/a.md"])
    }

    @Test func readsLearning() throws {
        let learning: LearningState = try decode(realLearning)
        #expect(learning.capLine == "1 of 12 rules, 21 of 2000 characters")
        #expect(learning.lessons[0].meta == "used 2 · shown in 1 session")
        let merged = learning.log[0]
        #expect(merged.title == "Merged memories 98b1, 38b6")
        #expect(merged.change.after.contains("No Google Assistant (invalidated)"))
        #expect(merged.undoState.can && merged.undoState.note == "Undo makes the facts valid again")
        let added = learning.log[1]
        #expect(added.change.before.isEmpty && added.change.after == ["Answer in English."])
        #expect(learning.dreams[0].line(changes: learning.changes(of: learning.dreams[0])) == "Read 3 sessions, 1 change")
        #expect(learning.dreams[1].line(changes: 0) == "Nothing new to dream about")
    }

    @Test func learningCallsTheRightRoutes() async throws {
        let transport = FakeTransport()
        transport.answer("GET /v1/learning?agent=merlin", json: realLearning)
        transport.answer("PATCH /v1/learning/lessons/3", json: realLearning)
        transport.answer("POST /v1/learning/log/9/undo", json: realLearning)
        transport.answer("POST /v1/learning/dream", json: realLearning)
        let client = makeClient(transport)
        _ = try await client.learning(agent: "merlin")
        _ = try await client.changeLesson(3, status: "retired")
        _ = try await client.undoEntry(9)
        _ = try await client.dreamNow(agent: "gary")
        let bodies = transport.requests.compactMap { $0.httpBody.map { String(decoding: $0, as: UTF8.self) } }
        #expect(bodies.contains(#"{"status":"retired"}"#))
        #expect(bodies.contains(#"{"agent":"gary"}"#))
    }

    @Test func secretsAreWriteOnly() async throws {
        let transport = FakeTransport()
        transport.answer("PUT /v1/config/secrets/OPENAI_API_KEY", json: realConfig)
        transport.answer("DELETE /v1/config/secrets/OPENAI_API_KEY", json: realConfig)
        let client = makeClient(transport)
        let config = try await client.setSecret("OPENAI_API_KEY", value: "sk-x")
        #expect(config.secrets["OPENAI_API_KEY"] == true)
        _ = try await client.setSecret("OPENAI_API_KEY", value: nil)
        #expect(transport.requests.map { $0.httpMethod } == ["PUT", "DELETE"])
    }

    @Test func jobsAreMadeAndChanged() async throws {
        let job = #"{"id": "j1", "name": "Morning", "schedule": "0 7 * * *", "prompt": "p", "model": null, "cwd": "", "enabled": true}"#
        let transport = FakeTransport()
        transport.answer("POST /v1/jobs", json: job)
        transport.answer("PATCH /v1/jobs/j1", json: job)
        transport.answer("DELETE /v1/jobs/j1", json: #"{"removed": "j1"}"#)
        let client = makeClient(transport)
        let made = try await client.createJob(name: "Morning", schedule: "0 7 * * *", prompt: "p", model: nil, cwd: "")
        #expect(made.id == "j1" && made.cwd == "")
        _ = try await client.updateJob("j1", name: "Morning", schedule: "0 8 * * *", prompt: "p", model: "claude/x", cwd: "~")
        try await client.deleteJob("j1")
        let body = try #require(transport.requests[1].httpBody)
        let sent = try JSONDecoder().decode(JSONValue.self, from: body)
        #expect(sent["model"] == .string("claude/x") && sent["schedule"] == .string("0 8 * * *"))
    }
}

@Suite("Words for the pages")
struct PageWordsTests {
    @Test func cronInWords() {
        #expect(describeCron("0 7 * * *") == "every day at 07:00")
        #expect(describeCron("30 7 * * 1-5") == "weekdays at 07:30")
        #expect(describeCron("*/15 * * * *") == "every 15 minutes")
        #expect(describeCron("0 * * * *") == "every hour")
        #expect(describeCron("0 9 * * 1") == "Mondays at 09:00")
        #expect(describeCron("0 9 1 * *") == "day 1 of every month at 09:00")
        #expect(describeCron("0 9 1 6 *") == "0 9 1 6 *")
        #expect(!looksLikeCron("every day"))
    }

    @Test func theMonthStrip() {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "UTC")!
        let today = calendar.date(from: DateComponents(year: 2026, month: 11, day: 29, hour: 12))!
        let daily = [
            Usage.Day(day: "2026-11-02", totalTokens: 100),
            Usage.Day(day: "2026-11-10", totalTokens: 400),
            Usage.Day(day: "2026-11-28", totalTokens: 9000),
        ]
        let grid = monthGrid(daily, today: today, calendar: calendar)
        #expect(grid.days.count == 30)
        #expect(grid.total == 9500 && grid.used == 3)
        #expect(grid.peak?.date == 28 && grid.days[27].level == 4)
        #expect(grid.days[0].level == 0 && grid.days[1].level == 1)
        #expect(grid.days[28].today && grid.days[29].future && !grid.days[28].future)
    }

    @Test func speechLanguagesPutNorwegianFirst() {
        let choices = speechChoices(["fr-FR", "en_US", "nb-NO", "de-DE", "en-GB", "nb-NO"])
        #expect(choices.map(\.id) == ["", "nb-NO", "en-US", "en-GB", "fr-FR", "de-DE"] || choices.map(\.id) == ["", "nb-NO", "en-US", "en-GB", "de-DE", "fr-FR"])
        #expect(choices[0].name == "Automatic")
        #expect(choices[1].name.contains("Norwegian"))
        #expect(speechLocale("nb-NO").identifier == "nb-NO")
        // Automatic is the phone's first language, not the app's (English only)
        #expect(speechLocale("", phone: ["nb-NO", "en-GB"], current: Locale(identifier: "en_NO")).identifier == "nb-NO")
        #expect(speechLocale("", phone: [], current: Locale(identifier: "en_GB")).identifier == "en_GB")
        #expect(speechLocale("en-US", phone: ["nb-NO"]).identifier == "en-US")
        // the recogniser's own spelling of a language, or the same language somewhere else
        #expect(speechMatch("nb_NO", supported: ["en-US", "nb-NO"]) == "nb-NO")
        #expect(speechMatch("nb", supported: ["en_US", "nb_NO"]) == "nb-NO")
        #expect(speechMatch("en-NO", supported: ["en-AU", "en-GB", "en-US", "nb-NO"]) == "en-US")
        #expect(speechMatch("fr-CH", supported: ["fr-FR", "fr-CA"]) == "fr-CA")
        #expect(speechMatch("fi-FI", supported: ["en-US", "nb-NO"]) == nil)
    }
}
