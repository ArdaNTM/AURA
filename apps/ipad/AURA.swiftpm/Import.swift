import SwiftUI
import UIKit
import UniformTypeIdentifiers
import Vision
import ImageIO
import PDFKit

struct SourceMaterial: Identifiable {
    let id = UUID()
    let file: URL?
    let photo: UIImage?
    init(file: URL) { self.file = file; self.photo = nil }
    init(photo: UIImage) { self.photo = photo; self.file = nil }
}

struct CameraSheet: UIViewControllerRepresentable {
    let finished: (UIImage?) -> Void
    func makeCoordinator() -> Coordinator { Coordinator(finished) }

    func makeUIViewController(context: Context) -> UIImagePickerController {
        let picker = UIImagePickerController()
        picker.sourceType = .camera
        picker.cameraCaptureMode = .photo
        picker.delegate = context.coordinator
        return picker
    }
    func updateUIViewController(_ controller: UIImagePickerController, context: Context) {}

    @MainActor
    final class Coordinator: NSObject, UIImagePickerControllerDelegate, UINavigationControllerDelegate {
        private let finished: (UIImage?) -> Void
        init(_ action: @escaping (UIImage?) -> Void) { finished = action }
        func imagePickerControllerDidCancel(_ picker: UIImagePickerController) { finished(nil) }
        func imagePickerController(_ picker: UIImagePickerController,
                                   didFinishPickingMediaWithInfo info: [UIImagePickerController.InfoKey: Any]) {
            finished(info[.originalImage] as? UIImage)
        }
    }
}

private enum MaterialError: LocalizedError {
    case large, unreadable, empty, notText
    var errorDescription: String? {
        switch self {
        case .large: return "Dosya sınırı 8 MB. Daha küçük bir dosya seçebilirsin."
        case .unreadable: return "Dosya okunamadı. Görsel, metin içeren PDF veya UTF-8 metin dosyası seçebilirsin."
        case .empty: return "Okunabilir metin bulunamadı. Daha net bir kare kullanabilirsin."
        case .notText: return "İlk 10 sayfada seçilebilir metin yok. Sayfanın ekran görüntüsünden metin tarayabilirsin."
        }
    }
}

private enum LocalSource {
    enum Content: Sendable { case text(String, Bool), image(Data) }

    static func load(_ file: URL) throws -> Content {
        let access = file.startAccessingSecurityScopedResource()
        defer { if access { file.stopAccessingSecurityScopedResource() } }
        let info = try file.resourceValues(forKeys: [.fileSizeKey, .contentTypeKey])
        guard let size = info.fileSize, size <= 8_000_000 else { throw MaterialError.large }
        let data = try Data(contentsOf: file)
        guard data.count <= 8_000_000 else { throw MaterialError.large }
        if info.contentType?.conforms(to: .pdf) == true || file.pathExtension.lowercased() == "pdf" {
            guard let doc = PDFDocument(data: data), !doc.isLocked else { throw MaterialError.unreadable }
            let pages = (0..<min(doc.pageCount, 10)).compactMap { doc.page(at: $0)?.string }
            let text = pages.joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
            guard !text.isEmpty else { throw MaterialError.notText }
            return .text(text, doc.pageCount > 10)
        }
        if let source = CGImageSourceCreateWithData(data as CFData, nil) {
            let options: [CFString: Any] = [
                kCGImageSourceCreateThumbnailFromImageAlways: true,
                kCGImageSourceCreateThumbnailWithTransform: true,
                kCGImageSourceThumbnailMaxPixelSize: 2200
            ]
            guard let image = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary),
                  let scaled = UIImage(cgImage: image).jpegData(compressionQuality: 0.94) else {
                throw MaterialError.unreadable
            }
            return .image(scaled)
        }
        guard let text = String(data: data, encoding: .utf8), !text.contains("\0") else { throw MaterialError.unreadable }
        return .text(text, false)
    }

    static func recognize(_ photo: Data) throws -> String {
        let request = VNRecognizeTextRequest()
        request.recognitionLevel = .accurate
        request.usesLanguageCorrection = true
        let available = (try? request.supportedRecognitionLanguages()) ?? []
        let wanted = ["tr-TR", "en-US"].filter { available.contains($0) }
        if wanted.isEmpty { request.automaticallyDetectsLanguage = true }
        else { request.recognitionLanguages = wanted }
        try VNImageRequestHandler(data: photo, options: [:]).perform([request])
        let lines = (request.results ?? []).compactMap { $0.topCandidates(1).first?.string }
        guard !lines.isEmpty else { throw MaterialError.empty }
        return lines.joined(separator: "\n")
    }
}

@MainActor
struct ImportSheet: View {
    let material: SourceMaterial
    let draft: String
    let insert: (String) -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var photo: UIImage?
    @State private var selected = ""
    @State private var loading = true
    @State private var scanned = false
    @State private var warning: String?
    @State private var failure: String?
    @State private var scanning = false
    @State private var scanJob: Task<Void, Never>?

    private var combined: String {
        let text = selected.trimmingCharacters(in: .whitespacesAndNewlines)
        return draft.isEmpty ? text : draft + "\n" + text
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    if let file = material.file {
                        Label(file.lastPathComponent, systemImage: "doc").lineLimit(2)
                    }
                    if loading { ProgressView("Önizleme hazırlanıyor…") }
                    if let photo {
                        Image(uiImage: photo).resizable().scaledToFit()
                            .frame(maxWidth: .infinity, maxHeight: scanned ? 160 : 330)
                            .clipShape(RoundedRectangle(cornerRadius: 16))
                            .accessibilityLabel("Seçilen görsel")
                        if !scanned {
                            Button { scan(photo) } label: {
                                Label(scanning ? "Taranıyor…" : "Metni tara", systemImage: "text.viewfinder")
                                    .frame(maxWidth: .infinity, minHeight: 34)
                            }.buttonStyle(.bordered).disabled(scanning)
                        }
                    }
                    if let failure { Text(failure).foregroundStyle(.orange) }
                    if scanned {
                        if let warning { Text(warning).font(.footnote).foregroundStyle(.secondary) }
                        Text("Eklenecek metin").font(.headline)
                        TextEditor(text: $selected).scrollContentBackground(.hidden)
                            .frame(height: 200).padding(10)
                            .background(.primary.opacity(0.06), in: RoundedRectangle(cornerRadius: 15))
                            .accessibilityLabel("Eklenecek metin")
                        Text("Taslakla birlikte \(combined.utf16.count) / 1.600")
                            .font(.footnote)
                            .foregroundStyle(combined.utf16.count > 1600 ? Color.orange : Color.secondary)
                        Button {
                            insert(combined)
                            dismiss()
                        } label: {
                            Text("Taslağa ekle").fontWeight(.semibold).frame(maxWidth: .infinity, minHeight: 34)
                        }
                        .buttonStyle(.borderedProminent)
                        .tint(.indigo)
                        .disabled(selected.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || combined.utf16.count > 1600)
                    }
                    Text("Yalnızca seçtiğin metin taslağa eklenir. Göndermeden önce metni kontrol edebilirsin.")
                        .font(.footnote).foregroundStyle(.secondary)
                }.padding(22)
            }
            .navigationTitle("Metin önizlemesi")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Vazgeç") { dismiss() } } }
        }
        .task { await prepare() }
        .onDisappear { scanJob?.cancel() }
    }

    private func fill(_ text: String, limitedPages: Bool) {
        let cleaned = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if cleaned.isEmpty { failure = "Okunabilir metin bulunamadı."; return }
        selected = String(cleaned.prefix(6000))
        var notes = [String]()
        if limitedPages { notes.append("İlk 10 sayfa okundu.") }
        if selected != cleaned { notes.append("İlk 6.000 karakter gösteriliyor.") }
        if combined.utf16.count > 1600 { notes.append("Taslağa sığması için metni kısalt.") }
        warning = notes.isEmpty ? nil : notes.joined(separator: " ")
        scanned = true
    }

    private func prepare() async {
        defer { loading = false }
        if let image = material.photo { photo = image; return }
        guard let url = material.file else { return }
        do {
            let content = try await Task.detached(priority: .userInitiated) { try LocalSource.load(url) }.value
            guard !Task.isCancelled else { return }
            switch content {
            case let .text(value, limited): fill(value, limitedPages: limited)
            case let .image(data):
                guard let image = UIImage(data: data) else { throw MaterialError.unreadable }
                photo = image
            }
        } catch { failure = (error as? MaterialError)?.errorDescription ?? "Dosya açılamadı." }
    }

    private func scan(_ image: UIImage) {
        guard !scanning, image.size.width > 0, image.size.height > 0 else { return }
        scanning = true
        failure = nil
        scanJob = Task {
            defer { scanning = false }
            do {
                let ratio = min(1, 2000 / max(image.size.width, image.size.height))
                let size = CGSize(width: image.size.width * ratio, height: image.size.height * ratio)
                let format = UIGraphicsImageRendererFormat()
                format.scale = 1
                let renderer = UIGraphicsImageRenderer(size: size, format: format)
                let jpeg = renderer.jpegData(withCompressionQuality: 0.95) { _ in
                    image.draw(in: CGRect(origin: .zero, size: size))
                }
                let text = try await Task.detached(priority: .userInitiated) { try LocalSource.recognize(jpeg) }.value
                guard !Task.isCancelled else { return }
                fill(text, limitedPages: false)
            } catch { failure = "Metin okunamadı. Daha net bir görsel deneyebilirsin." }
        }
    }
}
