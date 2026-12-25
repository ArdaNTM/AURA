import SwiftUI
import Foundation
import AVFoundation
import Speech

// This is an explicit, foreground-only window, not a system wake word.
enum WakePhrase {
    static func command(in text: String) -> String? {
        let pattern = #"^\s*(?:(?:merhaba|hey)[\s,.:;!?–—-]+)?aura(?=$|[\s,.:;!?–—-])[\s,.:;!?–—-]*"#
        guard let prefix = text.range(of: pattern, options: [.regularExpression, .caseInsensitive]) else { return nil }
        return String(text[prefix.upperBound...]).trimmingCharacters(in: .whitespacesAndNewlines)
    }
}

// Speech is opt-in. The recognition request is never allowed to leave this device.
@MainActor
final class LocalDictation: ObservableObject {
    @Published private(set) var listening = false
    @Published private(set) var requesting = false
    @Published var issue: String?
    var active: Bool { requesting || listening }
    private var current: UUID?
    private var engine: AVAudioEngine?
    private var request: SFSpeechAudioBufferRecognitionRequest?
    private var job: SFSpeechRecognitionTask?
    private var service: SFSpeechRecognizer?
    private var recordingSession = false
    private var timer: Task<Void, Never>?

    func begin(canRecord: @escaping @MainActor () -> Bool = { true },
               replace: @escaping @MainActor (String) -> Void) {
        guard !active else { return }
        let id = UUID()
        current = id
        issue = nil
        requesting = true
        Task {
            guard let recognizer = SFSpeechRecognizer(locale: Locale(identifier: "tr-TR")),
                  recognizer.supportsOnDeviceRecognition else {
                fail("Bu iPad’de cihaz içi Türkçe tanıma kullanılamıyor. Klavyeden yazabilir veya klavyenin dikte özelliğini kullanabilirsin.")
                return
            }
            let permission: SFSpeechRecognizerAuthorizationStatus = await withCheckedContinuation { continuation in
                SFSpeechRecognizer.requestAuthorization { status in
                    continuation.resume(returning: status)
                }
            }
            guard current == id else { return }
            guard permission == .authorized else {
                fail("Konuşma tanıma izni gerekiyor. Ayarlar’dan izin verebilir veya yazmaya devam edebilirsin.")
                return
            }
            let allowed = await AVAudioApplication.requestRecordPermission()
            guard current == id else { return }
            guard allowed else {
                fail("Mikrofon izni verilmedi. Ayarlar’dan izin verebilir veya yazmaya devam edebilirsin.")
                return
            }
            guard canRecord() else {
                fail("Dinlemek için AURA ekranı açık olmalı.")
                return
            }
            do {
                let session = AVAudioSession.sharedInstance()
                try session.setCategory(.playAndRecord, mode: .measurement, options: [.defaultToSpeaker])
                try session.setActive(true)
                recordingSession = true
                let mic = AVAudioEngine()
                let node = mic.inputNode
                let format = node.outputFormat(forBus: 0)
                guard format.sampleRate > 0, format.channelCount > 0, recognizer.isAvailable else {
                    fail("Mikrofon veya Türkçe konuşma tanıma şu anda kullanılamıyor.")
                    return
                }
                let buffer = SFSpeechAudioBufferRecognitionRequest()
                buffer.requiresOnDeviceRecognition = true
                buffer.shouldReportPartialResults = true
                Self.install(on: node, format: format, buffer: buffer)
                engine = mic
                request = buffer
                service = recognizer
                job = recognizer.recognitionTask(with: buffer) { [weak self] result, error in
                    let words = result?.bestTranscription.formattedString ?? ""
                    let done = result?.isFinal == true
                    let failed = error != nil
                    Task { @MainActor [weak self] in
                        guard let self, self.current == id else { return }
                        if !words.isEmpty { replace(words) }
                        if done { self.stop() }
                        else if failed { self.fail("Dikte durdu. Metni kontrol edip yeniden deneyebilirsin.") }
                    }
                }
                mic.prepare()
                try mic.start()
                requesting = false
                listening = true
                timer = Task { [weak self] in
                    try? await Task.sleep(nanoseconds: 45_000_000_000)
                    if !Task.isCancelled, self?.current == id { self?.stop() }
                }
            } catch {
                fail("Mikrofon açılamadı. Klavyeden yazabilirsin.")
            }
        }
    }

    // The tap runs on the audio thread, independently of the view.
    nonisolated private static func install(on node: AVAudioInputNode, format: AVAudioFormat,
                                            buffer: SFSpeechAudioBufferRecognitionRequest) {
        node.installTap(onBus: 0, bufferSize: 1024, format: format) { samples, _ in
            buffer.append(samples)
        }
    }

    private func fail(_ message: String) {
        stop()
        issue = message
    }

    func stop() {
        current = nil
        timer?.cancel()
        timer = nil
        if let mic = engine {
            mic.stop()
            mic.inputNode.removeTap(onBus: 0)
        }
        request?.endAudio()
        job?.cancel()
        engine = nil
        job = nil
        request = nil
        service = nil
        if recordingSession {
            let session = AVAudioSession.sharedInstance()
            try? session.setActive(false, options: .notifyOthersOnDeactivation)
            try? session.setCategory(.playback, mode: .default)
            recordingSession = false
        }
        requesting = false
        listening = false
    }
}

@MainActor
final class Readback: NSObject, ObservableObject, AVSpeechSynthesizerDelegate {
    private let synthesizer = AVSpeechSynthesizer()
    private var utterance: AVSpeechUtterance?
    private var selected: UUID?
    @Published private(set) var speaking: UUID?

    override init() {
        super.init()
        synthesizer.delegate = self
    }

    func toggle(_ text: String, id: UUID) {
        let wasSelected = selected == id
        stop()
        if wasSelected { return }
        let scalars = text.unicodeScalars.filter {
            !$0.properties.isEmojiPresentation && ![0xFE0F, 0x200D, 0x20E3].contains($0.value)
        }
        let spoken = String(String.UnicodeScalarView(scalars)).trimmingCharacters(in: .whitespacesAndNewlines)
        guard !spoken.isEmpty else { return }
        let phrase = AVSpeechUtterance(string: spoken)
        phrase.voice = AVSpeechSynthesisVoice(language: "tr-TR")
        utterance = phrase
        selected = id
        synthesizer.speak(phrase)
    }

    func stop() {
        selected = nil
        speaking = nil
        utterance = nil
        synthesizer.stopSpeaking(at: .immediate)
    }

    nonisolated func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didStart phrase: AVSpeechUtterance) {
        let identity = ObjectIdentifier(phrase)
        Task { @MainActor [weak self] in
            guard let self, let active = self.utterance, ObjectIdentifier(active) == identity else { return }
            self.speaking = self.selected
        }
    }
    nonisolated func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didFinish phrase: AVSpeechUtterance) {
        finished(ObjectIdentifier(phrase))
    }
    nonisolated func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didCancel phrase: AVSpeechUtterance) {
        finished(ObjectIdentifier(phrase))
    }
    nonisolated private func finished(_ identity: ObjectIdentifier) {
        Task { @MainActor [weak self] in
            guard let self, let active = self.utterance, ObjectIdentifier(active) == identity else { return }
            self.selected = nil
            self.speaking = nil
            self.utterance = nil
        }
    }
}
