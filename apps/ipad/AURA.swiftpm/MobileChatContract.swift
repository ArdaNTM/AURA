import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif

enum MobileFamily: String {
    case pad, phone
    var description: String { self == .phone ? "Bu iPhone" : "Bu iPad" }
}

struct Pairing {
    let identity = UUID()
    let family: MobileFamily
    let url: URL
    private let token: String

    init?(_ address: String, _ token: String, family: MobileFamily) {
        let key = token.trimmingCharacters(in: .whitespacesAndNewlines)
        guard key.utf8.count == 43,
              key.utf8.allSatisfy({ (65...90).contains($0) || (97...122).contains($0) ||
                                   (48...57).contains($0) || $0 == 45 || $0 == 95 }),
              let parts = URLComponents(string: address.trimmingCharacters(in: .whitespacesAndNewlines)),
              parts.scheme == "https",
              let host = parts.host?.lowercased(), host.hasSuffix(".ts.net"),
              parts.port == nil || parts.port == 443,
              parts.user == nil, parts.password == nil, parts.query == nil, parts.fragment == nil,
              parts.percentEncodedPath == "/device/v1/chat", let url = parts.url else { return nil }
        self.url = url
        self.family = family
        self.token = key
    }

    func chatRequest(_ text: String, conversation: UUID? = nil) throws -> URLRequest {
        struct ChatBody: Encodable { let message: String; let conversation_id: UUID? }
        var request = makeRequest(url, method: "POST")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(ChatBody(message: text, conversation_id: conversation))
        return request
    }

    private func makeRequest(_ url: URL, method: String) -> URLRequest {
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData)
        request.httpMethod = method
        request.httpShouldHandleCookies = false
        request.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
        return request
    }

    func serverRead(taskID: String? = nil) throws -> URLRequest {
        let path: String
        if let id = taskID {
            guard !id.isEmpty, id.utf8.count <= 128, id != ".", id != "..",
                  id.utf8.allSatisfy({ (65...90).contains($0) || (97...122).contains($0) ||
                                       (48...57).contains($0) || $0 == 45 || $0 == 95 || $0 == 46 })
            else { throw URLError(.badURL) }
            path = "/device/v1/tasks/" + id
        } else {
            path = "/device/v1/capabilities"
        }
        guard var parts = URLComponents(url: url, resolvingAgainstBaseURL: false) else { throw URLError(.badURL) }
        parts.percentEncodedPath = path
        guard let address = parts.url else { throw URLError(.badURL) }
        return makeRequest(address, method: "GET")
    }

    static func networkConfiguration() -> URLSessionConfiguration {
        let config = URLSessionConfiguration.ephemeral
        config.httpShouldSetCookies = false
        config.httpCookieStorage = nil
        config.urlCredentialStorage = nil
        config.urlCache = nil
        config.timeoutIntervalForRequest = 65
        config.timeoutIntervalForResource = 70
        return config
    }
}
