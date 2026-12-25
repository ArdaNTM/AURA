import Foundation

struct MobileRequestScope {
    struct Pending: Equatable {
        fileprivate let epoch: UUID
        fileprivate let attempt: UUID
        let conversation: UUID
        let userTurn: UUID
        let draft: String
    }

    private var epoch = UUID()
    private(set) var pending: Pending?

    mutating func begin(conversation: UUID, userTurn: UUID, draft: String) -> Pending? {
        guard pending == nil else { return nil }
        let ticket = Pending(epoch: epoch, attempt: UUID(), conversation: conversation,
                             userTurn: userTurn, draft: draft)
        pending = ticket
        return ticket
    }

    func accepts(_ ticket: Pending, conversation: UUID) -> Bool {
        ticket.epoch == epoch && ticket.conversation == conversation && ticket == pending
    }

    mutating func finish(_ ticket: Pending, conversation: UUID) -> Bool {
        guard accepts(ticket, conversation: conversation) else { return false }
        pending = nil
        return true
    }

    mutating func invalidate() {
        pending = nil
        epoch = UUID()
    }

    func recoveryDraft(for ticket: Pending, conversation: UUID, replacing current: String) -> String? {
        guard current.isEmpty, accepts(ticket, conversation: conversation) else { return nil }
        return ticket.draft
    }
}
