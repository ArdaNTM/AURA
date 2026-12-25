import Foundation

struct ConversationLayout {
    let compact: Bool
    let short: Bool
    let transcriptInset: Double
    let transcriptWidth: Double

    init(width: Double, height: Double, accessibleText: Bool) {
        compact = width < 630 || accessibleText
        short = height < 460
        transcriptInset = compact ? 12 : 22
        transcriptWidth = compact ? 640 : 752
    }

    var messageIndent: Double { compact ? 10 : 32 }
    var composerMaxLines: Int { short ? 2 : 4 }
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
