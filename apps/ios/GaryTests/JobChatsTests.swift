import Foundation
import GaryKit
import Testing

struct JobChatsTests {
    @Test func aJobSaysHowManyChatsItHas() throws {
        let job = { (json: String) in try JSONDecoder().decode(Job.self, from: Data(json.utf8)) }
        #expect(try job(#"{"id": "j", "chats": 3}"#).chats == 3)
        #expect(try job(#"{"id": "j"}"#).chats == nil)
    }

    @Test func whatIsSaidBeforeItGoes() {
        #expect(jobDeleteSays(nil) == "The job and its schedule go. Chats it delivered stay in the Inbox.")
        #expect(jobDeleteSays(0) == "The job and its schedule go. It has no chats.")
        #expect(jobDeleteSays(1).contains("keep its chat,"))
        #expect(jobDeleteSays(4).contains("keep its 4 chats,") && jobDeleteSays(4).contains("Chats without a job"))
    }
}
