import Foundation

@main
struct PilotReplyTests {
    static func decode(_ fields: String = "") throws -> PilotReply {
        let body = "{\"assistant_reply\":\"Çıktı: 42\",\"degraded\":false" + fields + "}"
        return try JSONDecoder().decode(PilotReply.self, from: Data(body.utf8))
    }

    static func main() throws {
        let legacy = try decode()
        precondition(legacy.presentation == nil && !legacy.hasUnverifiedResearchContext)
        let modelOnly = try decode(",\"model\":\"core/task-status\"")
        precondition(modelOnly.presentation == nil)
        let unknownTask = try decode(",\"model\":\"core/task-status\",\"evidence\":{\"reply\":\"verified_task_status\",\"task\":\"unknown\"}")
        precondition(unknownTask.presentation == nil)
        let falseTask = try decode(",\"model\":\"ollama/local\",\"evidence\":{\"reply\":\"verified_task_status\",\"task\":\"succeeded\"}")
        precondition(falseTask.presentation == nil)
        let boundTask = try decode(",\"model\":\"core/task-status\",\"evidence\":{\"reply\":\"verified_task_status\",\"task\":\"succeeded\"}")
        precondition(boundTask.presentation == .task(.succeeded))
        let decimal = try decode(",\"model\":\"core/decimal\"")
        precondition(decimal.presentation == .calculation)
        let context = try decode(",\"evidence\":{\"research\":\"unverified_reference\"}")
        precondition(context.presentation == nil && context.hasUnverifiedResearchContext)
        let partial = try JSONDecoder().decode(PilotReply.self, from: Data("""
        {"assistant_reply":"Yarım", "degraded":true, "model":"core/decimal",
         "evidence":{"research":"unverified_reference"}}
        """.utf8))
        precondition(partial.presentation == nil && !partial.hasUnverifiedResearchContext)
        print("PASS: eight mobile reply presentation and compatibility cases")
    }
}
