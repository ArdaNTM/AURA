import Foundation

@main
struct MobileRequestScopeTests {
    static func main() {
        let first = UUID()
        let second = UUID()
        var scope = MobileRequestScope()
        let original = scope.begin(conversation: first, userTurn: UUID(), draft: " orijinal  ")!
        precondition(scope.accepts(original, conversation: first))
        precondition(scope.begin(conversation: first, userTurn: UUID(), draft: "duplicate") == nil)
        precondition(scope.recoveryDraft(for: original, conversation: first, replacing: "") == " orijinal  ")
        precondition(scope.recoveryDraft(for: original, conversation: first, replacing: "new draft") == nil)
        precondition(scope.recoveryDraft(for: original, conversation: second, replacing: "") == nil)
        scope.invalidate()
        precondition(!scope.accepts(original, conversation: first))
        let replacement = scope.begin(conversation: second, userTurn: UUID(), draft: "yenisi")!
        precondition(!scope.finish(original, conversation: second))
        precondition(scope.accepts(replacement, conversation: second))
        precondition(scope.finish(replacement, conversation: second))
        precondition(!scope.accepts(replacement, conversation: second))
        let afterExpiry = scope.begin(conversation: first, userTurn: UUID(), draft: "yeni oturum")!
        scope.invalidate()
        precondition(!scope.finish(afterExpiry, conversation: first))
        precondition(scope.recoveryDraft(for: afterExpiry, conversation: first, replacing: "") == nil)
        print("PASS: same-scope draft recovery; stale success/error/cancel cannot mutate a new turn")
    }
}
