import GaryKit
import Observation
import Photos
import PhotosUI
import SwiftUI
import UIKit
import UniformTypeIdentifiers

/// The paperclip: camera, photo library (pictures and videos), Files or a picture pasted from
/// the clipboard, several at once. Each file is checked, scaled when it is a photo, and uploaded
/// at once; the composer shows it as a chip. A video goes as it is.
struct AttachButton: View {
    let tray: any FileTray
    @State private var camera = false
    @State private var photos = false
    @State private var files = false
    @State private var picked: [PhotosPickerItem] = []

    var body: some View {
        Menu {
            if UIImagePickerController.isSourceTypeAvailable(.camera) {
                Button {
                    camera = true
                } label: {
                    Label("Take photo", systemImage: "camera")
                }
            }
            Button {
                photos = true
            } label: {
                Label("Photo library", systemImage: "photo.on.rectangle")
            }
            Button {
                files = true
            } label: {
                Label("Files", systemImage: "folder")
            }
            Button {
                paste()
            } label: {
                Label("Paste picture", systemImage: "doc.on.clipboard")
            }
        } label: {
            Image(systemName: "paperclip")
                .font(.system(size: 17, weight: .medium))
                .foregroundStyle(Palette.muted)
                .frame(width: 34, height: 38)
        }
        .accessibilityLabel("Attach")
        .disabled(tray.attachLocked)
        .photosPicker(
            isPresented: $photos, selection: $picked, maxSelectionCount: maxFiles,
            matching: .any(of: [.images, .videos]))
        .onChange(of: picked) { _, items in
            guard !items.isEmpty else { return }
            picked = []
            Task { await addPhotos(items) }
        }
        .fileImporter(isPresented: $files, allowedContentTypes: [.item], allowsMultipleSelection: true) { result in
            guard case .success(let urls) = result else { return }
            Task { await addFiles(urls) }
        }
        .fullScreenCover(isPresented: $camera) {
            CameraView { image in
                camera = false
                guard let image else { return }
                Task {
                    if let file = ImagePrep.photo(image) { add(file) }
                }
            }
            .ignoresSafeArea()
        }
    }

    private func addPhotos(_ items: [PhotosPickerItem]) async {
        for (index, item) in items.enumerated() {
            let types = item.supportedContentTypes
            if !types.contains(where: { $0.conforms(to: .image) }), types.contains(where: { $0.conforms(to: .movie) })
            {
                await addVideo(item)
                continue
            }
            guard let data = try? await item.loadTransferable(type: Data.self) else {
                tray.problem = "That photo could not be read."
                continue
            }
            let type = item.supportedContentTypes.first
            let name = photoName(type?.preferredFilenameExtension ?? "jpg", now: Date().addingTimeInterval(Double(index)))
            if let file = ImagePrep.file(data: data, name: name, type: type) { add(file) }
        }
    }

    /// A video from the library: copied out as a file, checked by its size before anything is
    /// read (at most 95 MB), then uploaded as it is with its media type.
    private func addVideo(_ item: PhotosPickerItem) async {
        guard let video = try? await item.loadTransferable(type: PickedVideo.self) else {
            tray.problem = "That video could not be read."
            return
        }
        defer { try? FileManager.default.removeItem(at: video.url.deletingLastPathComponent()) }
        let name = video.url.lastPathComponent
        let mediaType =
            videoMediaType(forName: name) ?? item.supportedContentTypes.first?.preferredMIMEType ?? "video/quicktime"
        let size = (try? video.url.resourceValues(forKeys: [.fileSizeKey]))?.fileSize ?? 0
        let count = tray.files.filter { $0.state != .failed }.count
        if let why = refuseFile(name: name, size: size, type: mediaType, count: count) {
            tray.refuse(name: name, size: size, kind: attachKind(name: name, type: mediaType), why: why)
            return
        }
        // mapped, not read into memory; the upload keeps the mapping after the file is removed
        guard let data = try? Data(contentsOf: video.url, options: .mappedIfSafe) else {
            tray.problem = "\(name) could not be read."
            return
        }
        tray.add(data: data, name: name, mediaType: mediaType)
    }

    private func addFiles(_ urls: [URL]) async {
        for url in urls {
            let scoped = url.startAccessingSecurityScopedResource()
            defer { if scoped { url.stopAccessingSecurityScopedResource() } }
            guard let data = try? Data(contentsOf: url) else {
                tray.problem = "\(url.lastPathComponent) could not be read."
                continue
            }
            let type = UTType(filenameExtension: url.pathExtension)
            if let file = ImagePrep.file(data: data, name: url.lastPathComponent, type: type) { add(file) }
        }
    }

    /// The pictures on the clipboard (iOS asks once whether Gary may paste).
    private func paste() {
        let images = UIPasteboard.general.images ?? []
        guard !images.isEmpty else {
            tray.problem = "There is no picture to paste."
            return
        }
        tray.addPasted(images)
    }

    private func add(_ file: PreparedFile) {
        tray.add(data: file.data, name: file.name, mediaType: file.mediaType, preview: file.thumbnail)
    }
}

extension FileTray {
    /// Pasted pictures as pending files: PNG within 5 MB, else made smaller as JPEG. The
    /// paperclip's Paste and Paste in the text field both come here.
    func addPasted(_ images: [UIImage]) {
        guard !attachLocked else {
            problem = "Pictures can be added when the answer is done."
            return
        }
        for (index, image) in images.prefix(maxFiles).enumerated() {
            if let file = ImagePrep.pasted(image, now: Date().addingTimeInterval(Double(index))) {
                add(data: file.data, name: file.name, mediaType: file.mediaType, preview: file.thumbnail)
            }
        }
    }
}

/// A video picked in the photo library, as a movie file in a folder of its own in the
/// temporary folder (the picker's copy is gone once the import returns).
struct PickedVideo: Transferable, Sendable {
    let url: URL

    static var transferRepresentation: some TransferRepresentation {
        FileRepresentation(contentType: .movie) { video in
            SentTransferredFile(video.url)
        } importing: { received in
            let folder = FileManager.default.temporaryDirectory
                .appendingPathComponent("videos", isDirectory: true)
                .appendingPathComponent(UUID().uuidString, isDirectory: true)
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            let name = received.file.lastPathComponent
            let target = folder.appendingPathComponent(name.isEmpty ? "video.mov" : name)
            try FileManager.default.copyItem(at: received.file, to: target)
            return PickedVideo(url: target)
        }
    }
}

/// The files in the composer, before they go: a thumbnail or an icon, the name and size, how
/// the upload goes, and a button to take one out.
struct PendingFilesRow: View {
    let tray: any FileTray

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                ForEach(tray.files) { file in
                    HStack(spacing: 8) {
                        FileIcon(kind: file.kind, image: file.preview)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(file.name)
                                .font(Typeface.sans(13, .medium, relativeTo: .footnote))
                                .lineLimit(1)
                                .truncationMode(.middle)
                            Group {
                                switch file.state {
                                case .uploading: Text("uploading")
                                case .ready: Text(sizeText(file.size))
                                case .failed: Text(file.error ?? "failed").foregroundStyle(Palette.error)
                                }
                            }
                            .font(Typeface.chip)
                            .foregroundStyle(Palette.dim)
                            .lineLimit(1)
                        }
                        .frame(maxWidth: 150, alignment: .leading)
                        if file.state == .uploading {
                            ProgressView().controlSize(.mini).tint(Palette.orange)
                        }
                        Button {
                            tray.remove(file)
                        } label: {
                            Image(systemName: "xmark").font(.system(size: 11, weight: .bold))
                                .foregroundStyle(Palette.muted)
                        }
                        .accessibilityLabel("Remove \(file.name)")
                    }
                    .padding(8)
                    .garyCard(11)
                    .overlay(
                        RoundedRectangle(cornerRadius: 11)
                            .strokeBorder(file.state == .failed ? Palette.error.opacity(0.6) : .clear, lineWidth: 1))
                }
            }
        }
    }
}

/// The files sent with a message: pictures as thumbnails (tap to see them), others as chips.
struct AttachmentStrip: View {
    let files: [AttachmentRef]
    let session: String?
    @State private var shown: AttachmentRef?

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 6) {
                ForEach(files) { file in
                    if file.kind == "image" {
                        Button {
                            shown = file
                        } label: {
                            Thumbnail(file: file, session: session)
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel("Image \(file.name)")
                        .modifier(PictureActions(file: file, session: session, style: .badge))
                    } else {
                        HStack(spacing: 6) {
                            FileIcon(kind: AttachKind(rawValue: file.kind) ?? .file, image: nil)
                            VStack(alignment: .leading, spacing: 1) {
                                Text(file.name).font(Typeface.sans(13, .medium, relativeTo: .footnote)).lineLimit(1)
                                Text(sizeText(file.size)).font(Typeface.chip).foregroundStyle(Palette.dim)
                            }
                        }
                        .padding(8)
                        .garyCard(11)
                    }
                }
            }
        }
        .defaultScrollAnchor(.trailing)
        .sheet(item: $shown) { file in
            ImageSheet(file: file, session: session)
        }
    }
}

/// A sent picture: from this phone's cache, or downloaded once with the token.
struct Thumbnail: View {
    let file: AttachmentRef
    let session: String?
    var side: CGFloat = 72
    @Environment(AppModel.self) private var app
    @State private var image: UIImage?

    var body: some View {
        ZStack {
            RoundedRectangle(cornerRadius: 12).fill(Color.white.opacity(0.06))
            if let image {
                Image(uiImage: image).resizable().scaledToFill()
            } else {
                Image(systemName: "photo").foregroundStyle(Palette.dim)
            }
        }
        .frame(width: side, height: side)
        .clipShape(RoundedRectangle(cornerRadius: 12))
        .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(Palette.line, lineWidth: 1))
        .task(id: file.id) { await load() }
    }

    private func load() async {
        if let cached = app.thumbnails.image(for: file.id) {
            image = cached
            return
        }
        guard let data = await app.pictureData(file, session: session), let full = UIImage(data: data) else { return }
        let small = ImagePrep.thumbnail(full, side: 240)
        app.thumbnails.keep(small, for: file.id)
        image = small
    }
}

struct ImageSheet: View {
    let file: AttachmentRef
    let session: String?
    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss
    @State private var image: UIImage?

    var body: some View {
        NavigationStack {
            ZStack {
                Color.black.ignoresSafeArea()
                if let image {
                    Image(uiImage: image).resizable().scaledToFit()
                } else {
                    ProgressView().tint(Palette.orange)
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .modifier(PictureActions(file: file, session: session, style: .row))
            .padding(.bottom, 8)
            .background(Color.black.ignoresSafeArea())
            .navigationTitle(file.name)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") { dismiss() }
                }
            }
        }
        .task {
            image = app.thumbnails.image(for: file.id)
            guard let data = await app.pictureData(file, session: session), let full = UIImage(data: data) else { return }
            image = full
        }
    }
}

struct FileIcon: View {
    let kind: AttachKind
    let image: UIImage?

    var body: some View {
        Group {
            if let image {
                Image(uiImage: image).resizable().scaledToFill()
            } else {
                Image(systemName: symbol)
                    .font(.system(size: 15))
                    .foregroundStyle(kind == .pdf ? Palette.error : Palette.orangeLight)
            }
        }
        .frame(width: 34, height: 34)
        .background(RoundedRectangle(cornerRadius: 8).fill(Color.white.opacity(0.06)))
        .clipShape(RoundedRectangle(cornerRadius: 8))
        .accessibilityHidden(true)
    }

    private var symbol: String {
        switch kind {
        case .image: "photo"
        case .pdf: "doc.richtext"
        case .text: "doc.text"
        case .video: "film"
        case .file: "doc"
        }
    }
}

/// The camera, for one photo.
struct CameraView: UIViewControllerRepresentable {
    let onImage: (UIImage?) -> Void

    func makeUIViewController(context: Context) -> UIImagePickerController {
        let picker = UIImagePickerController()
        picker.sourceType = .camera
        picker.delegate = context.coordinator
        return picker
    }

    func updateUIViewController(_ controller: UIImagePickerController, context: Context) {}

    func makeCoordinator() -> Coordinator { Coordinator(onImage: onImage) }

    final class Coordinator: NSObject, UIImagePickerControllerDelegate, UINavigationControllerDelegate {
        let onImage: (UIImage?) -> Void

        init(onImage: @escaping (UIImage?) -> Void) {
            self.onImage = onImage
        }

        func imagePickerController(
            _ picker: UIImagePickerController, didFinishPickingMediaWithInfo info: [UIImagePickerController.InfoKey: Any]
        ) {
            onImage(info[.originalImage] as? UIImage)
        }

        func imagePickerControllerDidCancel(_ picker: UIImagePickerController) {
            onImage(nil)
        }
    }
}

/// Pictures for the CI screenshots of the composer, drawn so no photo has to be committed.
@MainActor
enum DemoImages {
    static let receipt: UIImage? = draw(size: CGSize(width: 120, height: 160)) { context, size in
        UIColor(white: 0.96, alpha: 1).setFill()
        context.fill(CGRect(origin: .zero, size: size))
        UIColor(white: 0.55, alpha: 1).setFill()
        for row in 0..<9 {
            let width = row % 3 == 0 ? size.width * 0.7 : size.width * 0.5
            context.fill(CGRect(x: 14, y: 18 + CGFloat(row) * 14, width: width, height: 5))
        }
    }

    static let photo: UIImage? = draw(size: CGSize(width: 160, height: 120)) { context, size in
        let colours = [UIColor(red: 0.95, green: 0.56, blue: 0.17, alpha: 1).cgColor,
                       UIColor(red: 0.2, green: 0.1, blue: 0.06, alpha: 1).cgColor]
        if let gradient = CGGradient(colorsSpace: nil, colors: colours as CFArray, locations: [0, 1]) {
            context.cgContext.drawLinearGradient(
                gradient, start: .zero, end: CGPoint(x: size.width, y: size.height), options: [])
        }
    }

    private static func draw(size: CGSize, _ body: (UIGraphicsImageRendererContext, CGSize) -> Void) -> UIImage {
        UIGraphicsImageRenderer(size: size).image { context in body(context, size) }
    }
}

/// Files the model sent to the chat (send_file): an image as wide as the answer, opening big on
/// a tap; any other file as a chip.
struct SentFilesView: View {
    let files: [AttachmentRef]
    let session: String?
    @State private var shown: AttachmentRef?

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            ForEach(files) { file in
                if file.kind == "image" {
                    Button {
                        shown = file
                    } label: {
                        SentImage(file: file, session: session)
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Image \(file.name) from Gary")
                    .modifier(PictureActions(file: file, session: session, style: .row))
                } else {
                    AttachmentStrip(files: [file], session: session)
                }
            }
        }
        .sheet(item: $shown) { file in
            ImageSheet(file: file, session: session)
        }
    }
}

/// A picture the model sent, at its own shape, downloaded once with the token.
struct SentImage: View {
    let file: AttachmentRef
    let session: String?
    @Environment(AppModel.self) private var app
    @State private var image: UIImage?

    var body: some View {
        Group {
            if let image {
                Image(uiImage: image).resizable().scaledToFit()
            } else {
                RoundedRectangle(cornerRadius: 14).fill(Color.white.opacity(0.06))
                    .frame(height: 180)
                    .overlay(ProgressView().tint(Palette.orange))
            }
        }
        .frame(maxWidth: .infinity, maxHeight: 420, alignment: .leading)
        .clipShape(RoundedRectangle(cornerRadius: 14))
        .overlay(RoundedRectangle(cornerRadius: 14).strokeBorder(Palette.line, lineWidth: 1))
        .task(id: file.id) { await load() }
    }

    private func load() async {
        guard let data = await app.pictureData(file, session: session), let full = UIImage(data: data) else { return }
        image = ImagePrep.thumbnail(full, side: 1600)
        app.pictureLoaded()
    }
}

// --- saving and sharing pictures ---------------------------------------------------------------

/// Pictures of a chat as files in the temporary folder, under their own names: what Share hands
/// on and Save puts in Photos, so both get the picture as Gary has it, not a smaller copy.
/// Downloaded once per picture; the system clears the folder.
@MainActor
@Observable
final class PictureFiles {
    private var urls: [String: URL] = [:]

    func url(for file: AttachmentRef) -> URL? { urls[file.id] }

    /// Keep a downloaded picture as a file; nil when it could not be written.
    @discardableResult
    func keep(_ data: Data, for file: AttachmentRef) -> URL? {
        if let known = urls[file.id] { return known }
        let folder = FileManager.default.temporaryDirectory
            .appendingPathComponent("pictures", isDirectory: true)
            .appendingPathComponent(file.id.replacingOccurrences(of: "/", with: "_"), isDirectory: true)
        let name = (file.name as NSString).lastPathComponent
        let url = folder.appendingPathComponent(name.isEmpty ? "picture" : name)
        do {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            try data.write(to: url, options: .atomic)
        } catch {
            return nil
        }
        urls[file.id] = url
        return url
    }
}

/// Photos, add-only: Gary may put pictures in, never read them.
enum PhotoLibrary {
    /// Add a picture as it is (PNG, JPEG, GIF); nil when it went in, else why not.
    static func add(_ data: Data) async -> String? {
        let status = await PHPhotoLibrary.requestAuthorization(for: .addOnly)
        guard status == .authorized || status == .limited else {
            return "Gary may not add to Photos. Allow it in Settings, Privacy, Photos."
        }
        do {
            try await PHPhotoLibrary.shared().performChanges {
                PHAssetCreationRequest.forAsset().addResource(with: .photo, data: data, options: nil)
            }
            return nil
        } catch {
            return "Could not save to Photos: \(error.localizedDescription)"
        }
    }
}

extension AppModel {
    /// A chat's picture as Gary has it: from the file kept for it, else downloaded (and kept).
    func pictureData(_ file: AttachmentRef, session: String?) async -> Data? {
        if let url = pictures.url(for: file), let data = try? Data(contentsOf: url) { return data }
        guard let session, let client,
            let data = try? await client.attachment(session: session, id: file.id)
        else { return nil }
        pictures.keep(data, for: file)
        return data
    }

    /// Put a chat's picture in Photos; the words to show after: "Saved", or why not.
    func savePicture(_ file: AttachmentRef, session: String?) async -> String {
        guard let data = await pictureData(file, session: session) else { return "Could not load the picture." }
        return await PhotoLibrary.add(data) ?? "Saved"
    }
}

/// Save to Photos and Share for a picture of a chat: in its context menu (a long press), and
/// as visible buttons, a row under the picture or a small badge on a thumbnail. "Saved" shows
/// for a moment after a save.
struct PictureActions: ViewModifier {
    enum Style {
        case row, badge
    }

    let file: AttachmentRef
    let session: String?
    var style: Style = .row
    @Environment(AppModel.self) private var app
    @State private var note: String?
    @State private var saving = false

    func body(content: Content) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            content
                .contextMenu {
                    Button {
                        save()
                    } label: {
                        Label("Save to Photos", systemImage: "square.and.arrow.down")
                    }
                    if let url = app.pictures.url(for: file) {
                        ShareLink(item: url) {
                            Label("Share", systemImage: "square.and.arrow.up")
                        }
                    }
                }
                .overlay(alignment: .bottomTrailing) {
                    if style == .badge { badge }
                }
            if style == .row { row }
        }
        .sensoryFeedback(.success, trigger: note) { _, new in new == "Saved" }
    }

    private var row: some View {
        HStack(spacing: 8) {
            Button {
                save()
            } label: {
                Label("Save", systemImage: "square.and.arrow.down")
                    .labelStyle(.titleAndIcon)
                    .padding(.horizontal, 11)
                    .padding(.vertical, 6)
                    .garyCard(10)
            }
            .buttonStyle(.plain)
            .disabled(saving)
            .accessibilityLabel("Save \(file.name) to Photos")
            if let url = app.pictures.url(for: file) {
                ShareLink(item: url) {
                    Label("Share", systemImage: "square.and.arrow.up")
                        .labelStyle(.titleAndIcon)
                        .padding(.horizontal, 11)
                        .padding(.vertical, 6)
                        .garyCard(10)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Share \(file.name)")
            }
            if saving {
                ProgressView().controlSize(.small).tint(Palette.orange)
            }
            if let note {
                Text(note)
                    .foregroundStyle(note == "Saved" ? Palette.ok : Palette.error)
                    .lineLimit(2)
                    .transition(.opacity)
            }
        }
        .font(Typeface.small)
        .foregroundStyle(Palette.muted)
    }

    private var badge: some View {
        Button {
            save()
        } label: {
            Group {
                if note == "Saved" {
                    Image(systemName: "checkmark")
                } else if saving {
                    ProgressView().controlSize(.mini).tint(Palette.orange)
                } else {
                    Image(systemName: "square.and.arrow.down")
                }
            }
            .font(.system(size: 10, weight: .bold))
            .foregroundStyle(.white)
            .frame(width: 22, height: 22)
            .background(Circle().fill(Color.black.opacity(0.6)))
            .padding(4)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(saving)
        .accessibilityLabel(note == "Saved" ? "Saved" : "Save \(file.name) to Photos")
        .overlay(alignment: .topTrailing) {
            if let note, note != "Saved" {
                Image(systemName: "exclamationmark.triangle.fill")
                    .font(.system(size: 9))
                    .foregroundStyle(Palette.error)
                    .accessibilityLabel(note)
            }
        }
    }

    private func save() {
        guard !saving else { return }
        saving = true
        Task {
            let words = await app.savePicture(file, session: session)
            saving = false
            note = words
            try? await Task.sleep(for: .seconds(words == "Saved" ? 1.6 : 4))
            if note == words { note = nil }
        }
    }
}
