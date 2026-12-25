import Foundation

struct ConversationLayout {
    let compact: Bool
    let short: Bool
    let phone: Bool
    let actionsOnLeadingEdge: Bool
    let transcriptInset: Double
    let transcriptWidth: Double

    init(width: Double, height: Double, accessibleText: Bool,
         phone: Bool = false, leftHanded: Bool = false) {
        self.phone = phone
        compact = phone || width < 630 || accessibleText
        short = height < 460
        actionsOnLeadingEdge = phone && leftHanded
        transcriptInset = phone ? 10 : compact ? 12 : 22
        transcriptWidth = compact ? 640 : 752
    }

    var messageIndent: Double { phone ? 3 : compact ? 10 : 32 }
    var composerMaxLines: Int { short ? 2 : phone ? 3 : 4 }
    var composerEdgeInset: Double { phone ? 8 : compact ? 12 : 32 }
}

struct ComposerFocusReturn {
    private var requested = false

    mutating func begin(wasFocused: Bool) { requested = wasFocused }
    mutating func request() { requested = true }

    mutating func finish(active: Bool, busy: Bool) -> Bool {
        defer { requested = false }
        return requested && active && !busy
    }
}
