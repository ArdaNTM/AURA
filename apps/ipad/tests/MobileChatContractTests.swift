import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif

@main
struct MobileChatContractTests {
    static func main() throws {
        let endpoint = "https://aura-test.example.ts.net/device/v1/chat"
        let padKey = String(repeating: "A", count: 43)
        let phoneKey = String(repeating: "B", count: 43)
        let pad = Pairing(endpoint, padKey, family: .pad)!
        let phone = Pairing(endpoint, phoneKey, family: .phone)!
        let padRequest = try pad.chatRequest("42 dakika")
        let phoneRequest = try phone.chatRequest("42 dakika")
        precondition(pad.identity != phone.identity && pad.family != phone.family)
        precondition(padRequest.url == phoneRequest.url && phoneRequest.httpMethod == "POST")
        precondition(padRequest.httpBody == phoneRequest.httpBody)
        let body = try JSONSerialization.jsonObject(with: padRequest.httpBody!) as? [String: String]
        precondition(body == ["message": "42 dakika"])
        precondition(padRequest.value(forHTTPHeaderField: "Authorization") == "Bearer " + padKey)
        precondition(phoneRequest.value(forHTTPHeaderField: "Authorization") == "Bearer " + phoneKey)
        precondition(!padRequest.httpShouldHandleCookies && !phoneRequest.httpShouldHandleCookies)
        let config = Pairing.networkConfiguration()
        precondition(config.httpCookieStorage == nil && config.urlCredentialStorage == nil && config.urlCache == nil)
        for invalid in [endpoint.replacingOccurrences(of: "https:", with: "http:"),
                        endpoint + "?x=y", endpoint + "#fragment",
                        "https://aura.example.org/device/v1/chat",
                        "https://aura-test.example.ts.net:8080/device/v1/chat",
                        "https://aura-test.example.ts.net/api/tasks"] {
            precondition(Pairing(invalid, padKey, family: .pad) == nil)
        }
        precondition(Pairing(endpoint, "short", family: .phone) == nil)
        print("PASS: common mobile request contract and separate device session identities")
    }
}
