import Foundation

@main
struct ConversationLayoutTests {
    static func main() {
        let landscape = ConversationLayout(width: 1194, height: 834, accessibleText: false)
        precondition(!landscape.compact && !landscape.short && landscape.transcriptWidth == 752)
        let portrait = ConversationLayout(width: 834, height: 1194, accessibleText: false)
        precondition(!portrait.compact && portrait.composerMaxLines == 4)
        let split = ConversationLayout(width: 385, height: 834, accessibleText: false)
        precondition(split.compact && split.messageIndent == 10 && split.transcriptInset == 12)
        let slabWithKeyboard = ConversationLayout(width: 1024, height: 347, accessibleText: false)
        precondition(slabWithKeyboard.short && slabWithKeyboard.composerMaxLines == 2)
        let largeText = ConversationLayout(width: 1024, height: 768, accessibleText: true)
        precondition(largeText.compact)
        let phone = ConversationLayout(width: 402, height: 874, accessibleText: false, phone: true)
        precondition(phone.compact && !phone.actionsOnLeadingEdge && phone.composerMaxLines == 3)
        precondition(phone.composerEdgeInset == 8 && phone.messageIndent == 3)
        let phoneLeft = ConversationLayout(width: 874, height: 325, accessibleText: false,
                                           phone: true, leftHanded: true)
        precondition(phoneLeft.actionsOnLeadingEdge && phoneLeft.compact && phoneLeft.composerMaxLines == 2)
        let tabletLeft = ConversationLayout(width: 1024, height: 768, accessibleText: false, leftHanded: true)
        precondition(!tabletLeft.actionsOnLeadingEdge)
        var focus = ComposerFocusReturn()
        focus.begin(wasFocused: true)
        precondition(focus.finish(active: true, busy: false))
        precondition(!focus.finish(active: true, busy: false))
        focus.begin(wasFocused: false)
        precondition(!focus.finish(active: true, busy: false))
        focus.request()
        precondition(!focus.finish(active: false, busy: false))
        focus.request()
        precondition(!focus.finish(active: true, busy: true))
        print("PASS: tablet layouts, keyboard compression and one-shot focus restoration")
    }
}
