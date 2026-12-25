import Foundation

struct PilotReply: Decodable {
    let assistant_reply: String
    let degraded: Bool
    var conversation_id: UUID? = nil
    private var model: String? = nil
    private var evidence: Evidence? = nil

    private struct Evidence: Decodable {
        let reply: String?
        let task: String?
        let research: String?
    }

    var presentation: ReplyPresentation? {
        guard !degraded else { return nil }
        if model == "core/decimal" {
            return .calculation
        }
        if model == "core/task-status", evidence?.reply == "verified_task_status",
           let status = VerifiedTaskStatus(rawValue: evidence?.task ?? "") {
            return .task(status)
        }
        return nil
    }

    // This is attribution, not an assurance that any claim was verified or
    // that the mobile pilot has access to a list of research sources.
    var hasUnverifiedResearchContext: Bool {
        !degraded && evidence?.research == "unverified_reference"
    }
}

enum ReplyPresentation: Equatable {
    case calculation
    case task(VerifiedTaskStatus)

    var label: String {
        switch self {
        case .calculation: return "AURA Decimal · yerel hesap"
        case .task(let status): return "Görev kaydı · " + status.label
        }
    }

    var icon: String {
        switch self {
        case .calculation: return "function"
        case .task: return "list.bullet.clipboard"
        }
    }
}

enum VerifiedTaskStatus: String {
    case pending, running, succeeded, failed, cancelled

    var label: String {
        switch self {
        case .pending: return "Bekliyor"
        case .running: return "Sürüyor"
        case .succeeded: return "Tamamlandı"
        case .failed: return "Başarısız"
        case .cancelled: return "İptal edildi"
        }
    }
}
