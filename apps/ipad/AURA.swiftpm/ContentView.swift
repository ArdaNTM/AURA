import SwiftUI
import Foundation
import UniformTypeIdentifiers
import UIKit
import AVFoundation

private enum Appearance: String, CaseIterable, Identifiable {
    case system, light, dark
    var id: String { rawValue }
    var name: String {
        switch self { case .system: return "Sistem"; case .light: return "Açık"; case .dark: return "Koyu" }
    }
    var scheme: ColorScheme? {
        switch self { case .system: return nil; case .light: return .light; case .dark: return .dark }
    }
}


private final class NoRedirect: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

private enum PilotFailure: Error, Equatable { case unauthorized, transport, badReply }

private enum PilotClient {
    static func send(_ text: String, to pairing: Pairing, conversation: UUID?) async throws -> PilotReply {
        let request = try pairing.chatRequest(text, conversation: conversation)
        let data = try await fetch(request)
        let reply = try JSONDecoder().decode(PilotReply.self, from: data)
        guard !reply.assistant_reply.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
              reply.assistant_reply.utf16.count <= 24_000 else { throw PilotFailure.badReply }
        return reply
    }

    static func inspect(_ pairing: Pairing, task: String?) async throws -> ServerReadReply {
        let request = try pairing.serverRead(taskID: task)
        let data = try await fetch(request)
        return try JSONDecoder().decode(ServerReadReply.self, from: data)
    }

    private static func fetch(_ request: URLRequest) async throws -> Data {
        let session = URLSession(configuration: Pairing.networkConfiguration(),
                                 delegate: NoRedirect(), delegateQueue: nil)
        defer { session.invalidateAndCancel() }
        let (bytes, response) = try await session.bytes(for: request)
        guard let http = response as? HTTPURLResponse else { throw PilotFailure.badReply }
        if http.statusCode == 401 { throw PilotFailure.unauthorized }
        guard http.statusCode == 200 else { throw PilotFailure.transport }
        var data = Data()
        for try await byte in bytes {
            guard data.count < 96_000 else { throw PilotFailure.badReply }
            data.append(byte)
        }
        return data
    }
}

private struct ServerReadReply: Decodable {
    let chat: String?
    let server_task_status: Bool?
    let desktop_hardware: String?
    let state: String?
}

private enum ReplyRecovery {
    case unavailable, cancelled

    var status: String {
        switch self {
        case .unavailable: return "Yanıt alınamadı. Teslim durumu bilinmiyor."
        case .cancelled: return "Bekleme iptal edildi. Teslim durumu bilinmiyor."
        }
    }
}

private struct Turn: Identifiable {
    let id = UUID()
    let text: String
    let user: Bool
    var partial = false
    var recovery: ReplyRecovery? = nil
    var presentation: ReplyPresentation? = nil
    var unverifiedResearchContext = false
}
private enum ConnectionState: Equatable {
    case unpaired, configured, waiting, complete, partial, expired, failed, cancelled
    var title: String {
        switch self {
        case .unpaired: return "Bağlantı kurulmadı"
        case .configured: return "Oturum ayarlandı"
        case .waiting: return "AURA yanıtı bekleniyor"
        case .complete: return "AURA yanıtı alındı"
        case .partial: return "Yanıt tamamlanmadı"
        case .expired: return "Oturum geçersiz veya süresi doldu"
        case .failed: return "Yanıt alınamadı"
        case .cancelled: return "Bekleme iptal edildi"
        }
    }
}

private struct SessionChat: Identifiable {
    let id: UUID
    var turns: [Turn]
    var serverID: UUID?
    var name: String { turns.first(where: { $0.user })?.text ?? "Yeni sohbet" }
}


@MainActor
struct ContentView: View {
    @Environment(\.colorScheme) private var scheme
    @Environment(\.scenePhase) private var scene
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.dynamicTypeSize) private var typeSize
    @AppStorage("aura.appearance") private var theme: Appearance = .dark
    @AppStorage("aura.greeting") private var displayName = ""
    @AppStorage("aura.read.aloud") private var autoRead = false
    @AppStorage("aura.phone.left-handed") private var leftHanded = false
    @FocusState private var composerFocused: Bool
    @AccessibilityFocusState private var spokenComposerFocus: Bool
    @State private var returnFocus = ComposerFocusReturn()
    @State private var pairing: Pairing?
    @State private var address = ""
    @State private var token = ""
    @State private var pairingError = false
    @State private var draft = ""
    @State private var wakeWindow = false
    @State private var wakeCommand: String?
    @State private var turns: [Turn] = []
    @State private var conversationID = UUID()
    @State private var serverConversationID: UUID?
    @State private var serverInspection = ""
    @State private var serverTaskID = ""
    @State private var serverInspectionID: UUID?
    @State private var archived = [SessionChat]()
    @State private var state: ConnectionState = .unpaired
    @State private var request: Task<Void, Never>?
    @State private var replyScope = MobileRequestScope()
    @State private var personalizeFirst = false
    @State private var settings = false
    @State private var history = false
    @State private var fileSheet = false
    @State private var camera = false
    @State private var captured: UIImage?
    @State private var material: SourceMaterial?
    @State private var notice: String?
    @StateObject private var dictation = LocalDictation()
    @StateObject private var readback = Readback()

    private var isPhone: Bool { UIDevice.current.userInterfaceIdiom == .phone }
    private var dark: Bool { scheme == .dark }
    private var accent: Color { dark ? Color(red: 0.74, green: 0.70, blue: 1) : Color(red: 0.28, green: 0.21, blue: 0.73) }
    private var sub: Color { dark ? Color(red: 0.72, green: 0.75, blue: 0.85) : Color(red: 0.30, green: 0.31, blue: 0.42) }
    private var connectionLabel: String {
        if pairing == nil { return state == .expired ? "Yeniden bağlan" : "Core’a bağlan" }
        switch state {
        case .configured: return "Oturum ayarlandı"
        case .complete, .partial: return "Yanıt alındı"
        case .failed: return "Bağlantıyı denetle"
        case .waiting: return "Yanıt bekleniyor"
        default: return "Oturum ayarlı"
        }
    }
    private var phase: MotionPhase {
        if dictation.listening { return .hearing }
        if state == .waiting { return .waiting }
        if readback.speaking != nil { return .reading }
        return .calm
    }
    private var canSend: Bool { !normalized.isEmpty && normalized.utf16.count <= 1600 }
    private var greeting: String { String(displayName.trimmingCharacters(in: .whitespacesAndNewlines).prefix(22)) }
    private var normalized: String { draft.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var busy: Bool { state == .waiting || dictation.active }

    var body: some View {
        GeometryReader { geo in
            let layout = ConversationLayout(width: Double(geo.size.width), height: Double(geo.size.height),
                                            accessibleText: typeSize.isAccessibilitySize, phone: isPhone,
                                            leftHanded: leftHanded)
            VStack(spacing: 0) {
                header(compact: layout.compact)
                if turns.isEmpty {
                    welcome(compact: layout.compact)
                        .frame(maxHeight: .infinity)
                        .layoutPriority(1)
                } else {
                    transcript(layout: layout)
                        .frame(maxHeight: .infinity)
                        .layoutPriority(1)
                }
                composer(layout: layout)
            }
            .animation(reduceMotion ? nil : .easeInOut(duration: 0.26), value: turns.isEmpty)
            .frame(width: geo.size.width, height: geo.size.height)
        }
        .background { backdrop.ignoresSafeArea() }
        .preferredColorScheme(theme.scheme)
        .tint(accent)
        .sheet(isPresented: $settings, onDismiss: restoreComposerFocus) { settingsSheet }
        .sheet(isPresented: $history, onDismiss: restoreComposerFocus) { historySheet }
        .sheet(item: $material, onDismiss: restoreComposerFocus) { item in
            ImportSheet(material: item, draft: draft) { value in
                draft = value
                returnFocus.request()
            }
        }
        .fileImporter(isPresented: $fileSheet, allowedContentTypes: [.plainText, .pdf, .image], allowsMultipleSelection: false) { result in
            do {
                if let url = try result.get().first { material = SourceMaterial(file: url) }
            } catch { notice = "Dosya açılamadı. Başka bir dosya seçebilirsin." }
        }
        .toolbar {
            ToolbarItemGroup(placement: .keyboard) {
                Spacer()
                Button("Klavyeyi kapat") { composerFocused = false }
            }
        }
        .fullScreenCover(isPresented: $camera, onDismiss: {
            if let image = captured { material = SourceMaterial(photo: image) }
            captured = nil
        }) {
            CameraSheet { image in
                captured = image
                camera = false
            }.ignoresSafeArea()
        }
        .onChange(of: scene) { _, value in
            if value == .background || (value != .active && wakeWindow) {
                discardWakeWindow()
                dictation.stop()
                readback.stop()
            }
        }
        .onChange(of: dictation.active) { _, value in
            guard !value, wakeWindow else { return }
            if scene == .active, let command = wakeCommand, !command.isEmpty {
                let separator = draft.isEmpty || draft.last?.isWhitespace == true ? "" : " "
                draft += separator + command
            }
            discardWakeWindow()
        }
        .onChange(of: dictation.issue) { _, value in
            if let value { notice = value }
        }
        .alert("AURA", isPresented: Binding(get: { notice != nil }, set: { if !$0 { notice = nil } })) {
            Button("Tamam") { notice = nil }
        } message: { Text(notice ?? "") }
    }

    private var backdrop: some View {
        GeometryReader { g in
            ZStack {
                LinearGradient(colors: dark ? [Color(red: 0.043, green: 0.055, blue: 0.118), Color(red: 0.027, green: 0.035, blue: 0.078)]
                               : [Color(red: 0.95, green: 0.965, blue: 1), .white], startPoint: .top, endPoint: .bottom)
                RadialGradient(colors: [.indigo.opacity(dark ? 0.13 : 0.09), .clear],
                               center: UnitPoint(x: 0.5, y: 0.4), startRadius: 0, endRadius: max(g.size.width,g.size.height) * 0.53)
            }
        }
    }

    private func header(compact: Bool) -> some View {
        HStack(spacing: compact ? 3 : 14) {
            HStack(spacing: compact ? 6 : 10) {
                Brand(size: compact ? 25 : 32)
                Text("AURA").font(.system(size: compact ? 16 : 20, weight: .bold)).tracking(compact ? 3 : 5)
                    .accessibilityAddTraits(.isHeader)
            }
            Spacer(minLength: 2)
            if composerFocused {
                Button { composerFocused = false } label: {
                    Image(systemName: "keyboard.chevron.compact.down").frame(width: 44, height: 44)
                }
                .accessibilityLabel("Klavyeyi kapat")
                .keyboardShortcut(.cancelAction)
            }
            Button { openSettings() } label: {
                HStack(spacing: 9) {
                    Image(systemName: pairing == nil ? "link" : "lock.shield")
                        .font(.system(size: 17, weight: .medium)).foregroundStyle(accent)
                    if !compact && !typeSize.isAccessibilitySize {
                        Text(connectionLabel).font(.subheadline.weight(.medium))
                    }
                }
                .padding(.horizontal, compact ? 12 : 16)
                .frame(minWidth: 44, minHeight: 44)
                .background(.primary.opacity(0.048), in: Capsule())
                .overlay { Capsule().strokeBorder(.primary.opacity(0.12), lineWidth: 0.8) }
            }
            .accessibilityLabel(connectionLabel)
            .accessibilityIdentifier("aura.connection")
            Button { rememberComposerFocus(); endInput(); history = true } label: {
                Image(systemName: "clock.arrow.circlepath").font(.title3).frame(width: 44, height: 44)
            }.accessibilityLabel("Sohbetler ve yeni sohbet")
            Button { openSettings(personalize: true) } label: {
                Image(systemName: "slider.horizontal.3").font(.title3).frame(width: 44, height: 44)
            }.accessibilityLabel("Ayarlar")
        }
        .buttonStyle(.plain)
        .foregroundStyle(.primary)
        .padding(.horizontal, compact ? 14 : 34)
        .padding(.vertical, compact ? 6 : 12)
    }

    private func welcome(compact: Bool) -> some View {
        GeometryReader { g in
            let minimal = g.size.height < 270
            let side = min(384, g.size.width * (compact ? 0.64 : 0.42), max(64, (g.size.height - 65) * 0.59))
            let waveWidth = max(g.size.width, side * 2.45)
            VStack(spacing: 0) {
                Spacer(minLength: 0)
                if g.size.height > 100 {
                    Orbit(diameter: minimal ? min(94, side) : side, phase: phase)
                        .background {
                            Image("Waves", bundle: AuraArtwork.bundle)
                                .resizable().scaledToFit()
                                .frame(width: waveWidth, height: waveWidth / 3)
                                .opacity(dark ? 0.62 : 0.36)
                                .accessibilityHidden(true)
                        }
                        .padding(.bottom, minimal ? 0 : (compact ? 16 : 26))
                }
                if !minimal {
                    Text(greeting.isEmpty ? "Merhaba" : "Merhaba, " + greeting)
                        .font(.system(size: compact ? 33 : 42, weight: .bold))
                        .tracking(-1.1)
                        .foregroundStyle(greetingStyle)
                        .lineLimit(1).minimumScaleFactor(0.58)
                        .accessibilityAddTraits(.isHeader)
                        .padding(.horizontal, 12)
                    Text(dictation.listening ? "Dinliyorum…" : "Nasıl yardımcı olabilirim?")
                        .font(.system(size: compact ? 19 : 23))
                        .foregroundStyle(sub)
                        .padding(.top, 8)
                        .multilineTextAlignment(.center)
                    if compact && pairing == nil {
                        Button(connectionLabel) { openSettings() }
                            .font(.subheadline.weight(.medium)).frame(minHeight: 44).padding(.top, 6)
                    }
                }
                Spacer(minLength: 0)
            }
            .padding(.bottom, minimal ? 0 : 20)
            .frame(width: g.size.width, height: g.size.height)
        }
        .clipped()
        .contentShape(Rectangle())
        .onTapGesture { composerFocused = false }
    }

    private var greetingStyle: LinearGradient {
        let start = greeting.isEmpty ? 1.0 : 9.0 / (9.0 + Double(greeting.count))
        return LinearGradient(stops: [
            .init(color: .primary, location: 0),
            .init(color: .primary, location: CGFloat(max(0, start - 0.03))),
            .init(color: dark ? Color(red: 0.56, green: 0.89, blue: 1) : .blue, location: CGFloat(start)),
            .init(color: dark ? accent : .indigo, location: CGFloat((start + 1)/2)),
            .init(color: dark ? Color(red: 0.95, green: 0.68, blue: 0.87) : .purple, location: 1)
        ], startPoint: .leading, endPoint: .trailing)
    }

    private func transcript(layout: ConversationLayout) -> some View {
        ScrollViewReader { reader in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 22) {
                    ForEach(turns) { turn in bubble(turn, indent: CGFloat(layout.messageIndent)).id(turn.id) }
                    if state == .waiting {
                        HStack(spacing: 10) {
                            Orbit(diameter: 44, phase: .waiting)
                            Text("Yanıt bekleniyor…").font(.subheadline).foregroundStyle(sub)
                        }
                        .accessibilityIdentifier("aura.waiting")
                    }
                    Color.clear.frame(height: 1).id("end").accessibilityHidden(true)
                }
                .padding(.vertical, 16)
                .frame(maxWidth: CGFloat(layout.transcriptWidth))
                .frame(maxWidth: .infinity)
                .padding(.horizontal, CGFloat(layout.transcriptInset))
            }
            .scrollDismissesKeyboard(.interactively)
            .accessibilityIdentifier("aura.transcript")
            .onAppear { reader.scrollTo("end", anchor: .bottom) }
            .onChange(of: turns.last?.id) { _, _ in
                guard let last = turns.last else { return }
                withAnimation(reduceMotion ? nil : .easeOut(duration: 0.22)) {
                    if last.user { reader.scrollTo("end", anchor: .bottom) }
                    else { reader.scrollTo(last.id, anchor: .top) }
                }
            }
        }
    }

    @ViewBuilder
    private func bubble(_ turn: Turn, indent: CGFloat) -> some View {
        if turn.user {
            VStack(alignment: .trailing, spacing: 6) {
                Text(verbatim: turn.text)
                    .textSelection(.enabled).lineSpacing(3)
                    .padding(.horizontal, 18).padding(.vertical, 13)
                    .background(accent.opacity(dark ? 0.14 : 0.085), in: RoundedRectangle(cornerRadius: 22))
                    .accessibilityLabel("Sen, " + turn.text)
                if let recovery = turn.recovery {
                    Text(recovery.status).font(.footnote).foregroundStyle(sub)
                        .multilineTextAlignment(.trailing)
                    if pairing != nil {
                        if draft.isEmpty {
                            Button("Taslağa geri al") { restoreToDraft(turn.id) }
                                .buttonStyle(.bordered)
                                .disabled(busy)
                                .accessibilityIdentifier("aura.restoreMessage")
                        } else {
                            Text("Açık taslak ve bu sohbet kaydı korunuyor.")
                                .font(.footnote).foregroundStyle(sub).multilineTextAlignment(.trailing)
                        }
                    }
                }
            }
            .frame(maxWidth: 580, alignment: .trailing)
            .frame(maxWidth: .infinity, alignment: .trailing)
            .padding(.leading, indent)
        } else {
            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: 8) {
                    if readback.speaking == turn.id { Orbit(diameter: 32, phase: .reading) }
                    else { Brand(size: 23) }
                    Text("AURA").font(.footnote.weight(.bold)).tracking(1.7)
                    if turn.partial {
                        Label("Eksik yanıt", systemImage: "exclamationmark.triangle")
                            .font(.footnote).foregroundStyle(.orange)
                    }
                }
                if let presentation = turn.presentation {
                    Label(presentation.label, systemImage: presentation.icon)
                        .font(.footnote.weight(.semibold))
                        .padding(.horizontal, 10).padding(.vertical, 6)
                        .background(accent.opacity(0.13), in: Capsule())
                        .accessibilityIdentifier("aura.replyPresentation")
                }
                if turn.unverifiedResearchContext {
                    Label("Araştırma bağlamı · doğrulanmadı", systemImage: "doc.text.magnifyingglass")
                        .font(.footnote).foregroundStyle(sub)
                }
                Text(verbatim: turn.text)
                    .lineSpacing(5).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                HStack(spacing: 4) {
                    Button { UIPasteboard.general.string = turn.text } label: {
                        Image(systemName: "doc.on.doc").frame(width: 44, height: 44)
                    }.accessibilityLabel("Yanıtı kopyala")
                    if !turn.partial {
                        if turn.text.utf16.count <= 1600 {
                            Button {
                                guard !busy, request == nil, draft.isEmpty else { return }
                                endInput()
                                draft = turn.text
                                composerFocused = true
                            } label: {
                                Image(systemName: "square.and.pencil").frame(width: 44, height: 44)
                            }
                            .disabled(busy || !draft.isEmpty)
                            .accessibilityLabel("Yanıtı gönderilmemiş taslağa al")
                            .accessibilityIdentifier("aura.replyToDraft")
                        }
                        Button { readback.toggle(turn.text, id: turn.id) } label: {
                            Image(systemName: readback.speaking == turn.id ? "stop.circle" : "speaker.wave.2")
                                .frame(width: 44, height: 44)
                        }
                        .disabled(busy)
                        .accessibilityLabel(readback.speaking == turn.id ? "Seslendirmeyi durdur" : "Yanıtı seslendir")
                    }
                }.buttonStyle(.plain).foregroundStyle(sub)
            }
            .padding(.trailing, indent)
            .accessibilityElement(children: .contain)
        }
    }

    @ViewBuilder
    private var composerStatus: some View {
        if dictation.active {
            let text = !dictation.listening ? "Mikrofon hazırlanıyor…" :
                wakeWindow && wakeCommand == nil ? "“AURA” de, ardından isteğini söyle." :
                "Dinliyorum… Durdurup metni kontrol edebilirsin."
            Label(text,
                  systemImage: "mic.fill")
                .foregroundStyle(accent)
        } else if normalized.utf16.count > 1600 {
            Text("Mesajı 1.600 karaktere kısalt.").foregroundStyle(.orange)
        } else if [.expired, .failed, .cancelled, .partial].contains(state) {
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 12) { composerConnectionStatus }
                VStack(alignment: .leading, spacing: 4) { composerConnectionStatus }
            }
        }
    }

    @ViewBuilder
    private var composerConnectionStatus: some View {
        Text(state.title).foregroundStyle(sub)
        if state == .expired {
            Button("Yeniden bağlan") { openSettings() }.frame(minHeight: 44)
        }
    }

    private func composer(layout: ConversationLayout) -> some View {
        let compact = layout.compact
        return VStack(spacing: 6) {
            composerStatus.font(.footnote)
            Button {
                if wakeWindow && dictation.active { dictation.stop() }
                else { startWakeWindow() }
            } label: {
                Label(wakeWindow && dictation.active ? "AURA dinlemeyi durdur" : "AURA’yı dinlemeye al",
                      systemImage: wakeWindow && dictation.active ? "stop.circle" : "ear")
                    .font(.footnote)
                    .frame(minHeight: 44)
            }
            .buttonStyle(.plain)
            .foregroundStyle(accent)
            .disabled(busy && !(wakeWindow && dictation.active))
            .accessibilityHint("Bu ekran açıkken en fazla 45 saniye dinler. Mesajı göndermez.")
            .accessibilityIdentifier("aura.wake.control")
            HStack(spacing: compact ? 1 : 3) {
                if layout.actionsOnLeadingEdge {
                    actionButton(compact: compact)
                } else {
                    composerTools(compact: compact)
                }
                TextField("AURA’ya bir şey sor…", text: $draft, axis: .vertical)
                    .font(.body)
                    .lineLimit(1...layout.composerMaxLines)
                    .focused($composerFocused)
                    .accessibilityFocused($spokenComposerFocus)
                    .disabled(busy)
                    .accessibilityIdentifier("aura.composer")
                    .accessibilityLabel("AURA’ya mesaj yaz")
                    .padding(.vertical, 8)
                    .frame(maxWidth: .infinity)
                if !compact && !normalized.isEmpty && !busy {
                    Button { startVoice() } label: {
                        Image(systemName: "mic").frame(width: 44, height: 44)
                    }.accessibilityLabel("Dikte et")
                }
                if layout.actionsOnLeadingEdge {
                    composerTools(compact: compact)
                } else {
                    actionButton(compact: compact)
                }
            }
            .font(.title3)
            .foregroundStyle(.primary)
            .buttonStyle(.plain)
            .padding(.leading, compact ? 5 : 18)
            .padding(.trailing, compact ? 7 : 12)
            .padding(.vertical, compact ? 7 : 11)
            .background { composerSurface(compact: compact) }
        }
        .frame(maxWidth: 780)
        .padding(.horizontal, CGFloat(layout.composerEdgeInset))
        .padding(.top, 6)
        .padding(.bottom, compact ? 8 : 18)
    }

    @ViewBuilder
    private func composerTools(compact: Bool) -> some View {
        if compact {
            Menu {
                Button { chooseFile() } label: { Label("Dosyadan metin al", systemImage: "paperclip") }
                Button { openCamera() } label: { Label("Kamerayla metin tara", systemImage: "camera") }
                Button { startVoice() } label: { Label("Dikte et", systemImage: "mic") }
            } label: {
                Image(systemName: "plus").font(.title3).frame(width: 44, height: 44)
            }
            .disabled(busy)
            .accessibilityLabel("Mesaj araçları")
        } else {
            Button { chooseFile() } label: {
                Image(systemName: "paperclip").frame(width: 44, height: 44)
            }.accessibilityLabel("Dosyadan metin al").disabled(busy)
            Button { openCamera() } label: {
                Image(systemName: "camera").frame(width: 44, height: 44)
            }.accessibilityLabel("Kamerayla metin tara").disabled(busy)
            Divider().frame(height: 23).padding(.leading, 6).padding(.trailing, 15)
        }
    }

    private func composerSurface(compact: Bool) -> some View {
        let shape = RoundedRectangle(cornerRadius: compact ? 29 : 38, style: .continuous)
        let shades: [Color] = dark
            ? [Color(red: 0.098, green: 0.12, blue: 0.196), Color(red: 0.114, green: 0.106, blue: 0.196)]
            : [.white, Color(red: 0.98, green: 0.979, blue: 1)]
        return shape.fill(LinearGradient(colors: shades, startPoint: .leading, endPoint: .trailing))
            .overlay { shape.strokeBorder(accent.opacity(composerFocused ? 0.78 : (dark ? 0.38 : 0.21)), lineWidth: 1) }
            .shadow(color: .black.opacity(dark ? 0.23 : 0.06), radius: 16, y: 7)
            .shadow(color: .indigo.opacity(0.10), radius: 20)
    }

    private func actionButton(compact: Bool) -> some View {
        let voice = normalized.isEmpty
        let label = state == .waiting ? "Beklemeyi iptal et" : dictation.active ? "Dikteyi durdur" :
            voice ? "Dikteyi başlat" : (pairing == nil ? "Önce Core’a bağlan" : "Gönder")
        let colors: [Color] = busy
            ? [.pink, Color(red: 0.76, green: 0.20, blue: 0.47)]
            : [Color(red: 0.38, green: 0.62, blue: 1), Color(red: 0.49, green: 0.38, blue: 0.95),
               Color(red: 0.71, green: 0.49, blue: 0.98)]
        return Button {
            if state == .waiting { cancel() }
            else if dictation.active { dictation.stop() }
            else if voice { startVoice() }
            else if pairing == nil { openSettings() }
            else { submit() }
        } label: {
            Image(systemName: busy ? "stop.fill" : (voice ? "waveform" : "arrow.up"))
                .font(.system(size: busy ? 17 : 23, weight: .semibold))
                .foregroundStyle(.white)
                .frame(width: compact ? 46 : 54, height: compact ? 46 : 54)
                .background(LinearGradient(colors: colors, startPoint: .topLeading, endPoint: .bottomTrailing), in: Circle())
                .overlay { Circle().strokeBorder(.white.opacity(0.28)) }
                .shadow(color: .indigo.opacity(0.40), radius: 12)
        }
        .disabled(!busy && !voice && !canSend)
        .accessibilityLabel(label)
        .accessibilityIdentifier(busy ? "aura.stop" : (voice ? "aura.dictation" : "aura.send"))
    }


    private var appearanceOptions: some View {
        Section("Kişiselleştir") {
            HStack {
                Text("Hitap")
                TextField("Adın", text: $displayName).multilineTextAlignment(.trailing)
                    .onChange(of: displayName) { _, value in
                        if value.count > 22 { displayName = String(value.prefix(22)) }
                    }
            }
            Picker("Tema", selection: $theme) {
                ForEach(Appearance.allCases) { Text($0.name).tag($0) }
            }
            Toggle("Tam yanıtları seslendir", isOn: $autoRead)
            if isPhone {
                Toggle("Ana düğmeyi sola al", isOn: $leftHanded)
                    .accessibilityHint("Gönderme, durdurma ve dikte düğmesini sol başparmağa yaklaştırır.")
            }
        }
    }

    private var settingsSheet: some View {
        NavigationStack {
            Form {
                if personalizeFirst { appearanceOptions }
                Section {
                    Label(state.title, systemImage: pairing == nil ? "link" : "lock.shield")
                    if let pairing {
                        Text(pairing.family.description + " · ayrı geçici oturum")
                            .font(.footnote).foregroundStyle(.secondary)
                    }
                    TextField("Özel HTTPS adresi", text: $address)
                        .textInputAutocapitalization(.never).autocorrectionDisabled().keyboardType(.URL)
                    SecureField("Süreli oturum anahtarı", text: $token)
                        .textInputAutocapitalization(.never).autocorrectionDisabled()
                    if pairingError {
                        Text("Özel sohbet adresini ve oturum anahtarını kontrol et.").foregroundStyle(.orange)
                    }
                    Button(pairing == nil ? "Core’a bağlan" : "Oturumu değiştir") {
                        guard let verified = Pairing(address, token, family: isPhone ? .phone : .pad) else { pairingError = true; return }
                        if pairing != nil || !turns.isEmpty || !archived.isEmpty {
                            clearSession()
                        } else {
                            invalidateRequest()
                        }
                        pairingError = false
                        pairing = verified
                        state = .configured
                        token = ""
                        settings = false
                    }
                    .disabled(busy || token.isEmpty || address.isEmpty)
                    if pairing != nil || state == .expired {
                        Button("Oturumu ve geçmişi kaldır", role: .destructive) {
                            clearSession()
                            address = ""
                            token = ""
                            pairingError = false
                        }.disabled(busy)
                    }
                } header: {
                    Text("Özel bağlantı")
                } footer: {
                    Text("Bağlantı ilk mesajla sınanır. Bu cihaz için ayrı bir süreli anahtar kullan. Anahtar diğer cihazlarla eşitlenmez. Oturum değişince önceki sohbetler ve taslaklar silinir.")
                }
                if let pairing {
                    Section("Bu cihazdan sunucu erişimi") {
                        Button("Desteklenen özellikleri denetle") { inspectServer(pairing, task: nil) }
                            .disabled(serverInspectionID != nil)
                        TextField("Sunucu görev kimliği", text: $serverTaskID)
                            .textInputAutocapitalization(.never).autocorrectionDisabled()
                        Button("Görev durumuna bak") { inspectServer(pairing, task: serverTaskID) }
                            .disabled(serverInspectionID != nil || serverTaskID.isEmpty)
                        if !serverInspection.isEmpty {
                            Text(verbatim: serverInspection).font(.footnote)
                                .accessibilityIdentifier("aura.serverAvailability")
                        }
                    }
                }
                if !personalizeFirst { appearanceOptions }
                Section {
                    Text("Dikte ve kamera yalnızca düğmelerine dokunduğunda açılır. Dosya, fotoğraf ve ses kayıtları Core’a gönderilmez. Mesajı göndermeden önce metni düzenleyebilirsin.")
                        .font(.footnote).foregroundStyle(.secondary)
                } footer: { Text("AURA 0.3.4") }
            }
            .navigationTitle("AURA ayarları")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Bitti") { settings = false } } }
        }
        .onDisappear { token = ""; address = ""; pairingError = false; serverInspectionID = nil }
    }

    private func inspectServer(_ pair: Pairing, task: String?) {
        guard serverInspectionID == nil else { return }
        let id = UUID()
        serverInspectionID = id
        serverInspection = "Sunucu denetleniyor…"
        Task {
            defer { if serverInspectionID == id { serverInspectionID = nil } }
            do {
                let info = try await PilotClient.inspect(pair, task: task)
                guard serverInspectionID == id, pairing?.identity == pair.identity else { return }
                if let state = info.state {
                    let labels = ["pending": "Bekliyor", "running": "Sürüyor", "succeeded": "Tamamlandı",
                                  "failed": "Başarısız", "cancelled": "İptal edildi"]
                    serverInspection = "Sunucu görevi: " + (labels[state] ?? "Durum doğrulanamadı")
                } else {
                    let desktop = info.desktop_hardware == "not_connected"
                        ? " Masaüstü bu sunucuya bağlı değil." : ""
                    serverInspection = (info.chat == "available" ? "Sunucuda sohbet kullanılabilir." : "Sohbet doğrulanamadı.")
                        + (info.server_task_status == true ? " Görev durumu okunabilir." : "") + desktop
                }
            } catch {
                guard serverInspectionID == id, pairing?.identity == pair.identity else { return }
                serverInspection = "Sunucu bilgisi doğrulanamadı. Masaüstü işlemi başlatılmadı."
            }
        }
    }

    private var historySheet: some View {
        NavigationStack {
            List {
                Section {
                    Button { switchChat(nil) } label: { Label("Yeni sohbet", systemImage: "square.and.pencil") }
                        .disabled(busy || turns.isEmpty || !draft.isEmpty)
                } footer: {
                    if busy { Text("Önce devam eden yanıtı tamamla veya iptal et.") }
                    else if !draft.isEmpty { Text("Sohbet değiştirmeden önce taslağını gönder veya temizle.") }
                }
                Section {
                    HStack {
                        Image(systemName: "checkmark.circle.fill").foregroundStyle(accent)
                        Text(verbatim: turns.first(where: { $0.user })?.text ?? "Yeni sohbet").lineLimit(2)
                    }.accessibilityValue("Açık sohbet")
                    ForEach(archived) { chat in
                        Button { switchChat(chat) } label: {
                            Label { Text(verbatim: chat.name).lineLimit(2) } icon: { Image(systemName: "bubble.left") }
                        }
                        .disabled(busy || !draft.isEmpty)
                    }
                    .onDelete { indices in archived.remove(atOffsets: indices) }
                } header: {
                    Text("Bu oturum")
                } footer: {
                    Text("Burada önceki sekiz sohbeti görebilirsin. Uygulama yeniden başlatıldığında geçmiş silinir. Core’a yalnızca gönderdiğin yeni mesaj iletilir.")
                }
            }
            .navigationTitle("Sohbetler")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Bitti") { history = false } } }
        }
    }

    private func switchChat(_ next: SessionChat?) {
        guard !busy, draft.isEmpty else { return }
        invalidateRequest()
        endInput()
        if let next { archived.removeAll(where: { $0.id == next.id }) }
        if !turns.isEmpty { archived.insert(SessionChat(id: conversationID, turns: turns, serverID: serverConversationID), at: 0) }
        archived = Array(archived.prefix(8))
        conversationID = next?.id ?? UUID()
        serverConversationID = next?.serverID
        turns = next?.turns ?? []
        if state != .expired { state = pairing == nil ? .unpaired : .configured }
        history = false
    }

    private func clearSession() {
        invalidateRequest()
        endInput()
        pairing = nil
        state = .unpaired
        conversationID = UUID()
        serverConversationID = nil
        serverInspectionID = nil
        serverInspection = ""
        serverTaskID = ""
        archived.removeAll()
        turns.removeAll()
        draft = ""
    }

    private func endInput() {
        discardWakeWindow()
        composerFocused = false
        if dictation.active { dictation.stop() }
        readback.stop()
    }

    private func rememberComposerFocus() { returnFocus.begin(wasFocused: composerFocused) }

    private func restoreComposerFocus() {
        if returnFocus.finish(active: scene == .active, busy: busy) {
            composerFocused = true
            spokenComposerFocus = true
        }
    }

    private func openSettings(personalize: Bool = false) {
        rememberComposerFocus()
        personalizeFirst = personalize
        endInput()
        address = pairing?.url.absoluteString ?? ""
        token = ""
        settings = true
    }

    private func startVoice() {
        guard !busy else { return }
        endInput()
        let prefix = draft.isEmpty || draft.last?.isWhitespace == true ? draft : draft + " "
        dictation.begin { words in draft = prefix + words }
    }

    private func discardWakeWindow() {
        wakeWindow = false
        wakeCommand = nil
    }

    private func startWakeWindow() {
        guard scene == .active, !busy else { return }
        endInput()
        wakeWindow = true
        dictation.begin(canRecord: { UIApplication.shared.applicationState == .active }) { words in
            guard scene == .active, wakeWindow else { return }
            wakeCommand = WakePhrase.command(in: words)
        }
    }

    private func chooseFile() {
        endInput()
        fileSheet = true
    }

    private func openCamera() {
        endInput()
        guard UIImagePickerController.isSourceTypeAvailable(.camera) else {
            notice = "Kamera kullanılamıyor. Dosyalar’dan bir görsel seçebilirsin."
            return
        }
        Task {
            let allowed = await AVCaptureDevice.requestAccess(for: .video)
            guard allowed else {
                notice = "Kamera izni verilmedi. Ayarlar’dan kamera erişimini açabilirsin."
                return
            }
            if scene != .background && !busy { camera = true }
        }
    }

    private func append(_ turn: Turn) {
        turns.append(turn)
        if turns.count > 80 { turns.removeFirst(turns.count - 80) }
    }
    private func noteRecovery(_ reason: ReplyRecovery, for ticket: MobileRequestScope.Pending) {
        guard pairing?.identity == ticket.pairingID, replyScope.accepts(ticket, conversation: conversationID),
              let index = turns.firstIndex(where: { $0.id == ticket.userTurn && $0.user }) else { return }
        turns[index].recovery = reason
        if let restored = replyScope.recoveryDraft(for: ticket, conversation: conversationID, replacing: draft) {
            draft = restored
        }
    }

    private func restoreToDraft(_ id: UUID) {
        guard !busy, request == nil, pairing != nil, draft.isEmpty,
              let turn = turns.first(where: { $0.id == id && $0.user && $0.recovery != nil }) else { return }
        endInput()
        draft = turn.text
        composerFocused = true
    }

    private func submit() {
        guard request == nil, let pairing, !normalized.isEmpty, normalized.utf16.count <= 1600 else { return }
        endInput()
        let text = normalized
        let sentTurn = Turn(text: text, user: true)
        guard let ticket = replyScope.begin(conversation: conversationID, userTurn: sentTurn.id, draft: draft, pairingID: pairing.identity) else { return }
        state = .waiting
        composerFocused = false
        append(sentTurn)
        draft = ""
        request = Task {
            defer {
                if self.pairing?.identity == ticket.pairingID,
                   replyScope.finish(ticket, conversation: conversationID) { request = nil }
            }
            do {
                let reply = try await PilotClient.send(text, to: pairing, conversation: serverConversationID)
                guard self.pairing?.identity == ticket.pairingID,
                      replyScope.accepts(ticket, conversation: conversationID), !Task.isCancelled else { return }
                if let serverID = reply.conversation_id { serverConversationID = serverID }
                let answer = Turn(text: reply.assistant_reply, user: false, partial: reply.degraded,
                                  presentation: reply.presentation,
                                  unverifiedResearchContext: reply.hasUnverifiedResearchContext)
                append(answer)
                state = reply.degraded ? .partial : .complete
                if autoRead && !answer.partial && scene == .active && !history && !settings {
                    readback.toggle(answer.text, id: answer.id)
                }
            } catch {
                guard self.pairing?.identity == ticket.pairingID,
                      replyScope.accepts(ticket, conversation: conversationID), !Task.isCancelled else { return }
                if (error as? PilotFailure) == .unauthorized {
                    self.pairing = nil
                    token = ""
                    invalidateRequest()
                    state = .expired
                } else {
                    noteRecovery(.unavailable, for: ticket)
                    state = .failed
                }
            }
        }
    }
    private func invalidateRequest() {
        replyScope.invalidate()
        let previous = request
        request = nil
        previous?.cancel()
    }

    private func cancel() {
        if let ticket = replyScope.pending { noteRecovery(.cancelled, for: ticket) }
        invalidateRequest()
        state = .cancelled
    }
}
