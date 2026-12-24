import GaryKit
import ImageIO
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
                        RoundedRectangle(cornerRadius: Corners.of(11))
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
                        .modifier(PictureActions(file: file, session: session))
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
            RoundedRectangle(cornerRadius: Corners.of(12)).fill(Palette.hi.opacity(0.06))
            if let image {
                Image(uiImage: image).resizable().scaledToFill()
            } else {
                Image(systemName: "photo").foregroundStyle(Palette.dim)
            }
        }
        .frame(width: side, height: side)
        .clipShape(RoundedRectangle(cornerRadius: Corners.of(12)))
        .overlay(RoundedRectangle(cornerRadius: Corners.of(12)).strokeBorder(Palette.line, lineWidth: 1))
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
    @Environment(\.garyMotion) private var motion
    @State private var image: UIImage?
    @State private var animated: UIImage?
    @State private var problem: String?

    var body: some View {
        NavigationStack {
            ZStack {
                Color.black.ignoresSafeArea()  // fixed: pictures sit on black
                if let animated {
                    AnimatedImageView(image: animated)
                        .aspectRatio(animated.size, contentMode: .fit)
                        .modifier(PictureActions(file: file, session: session))
                } else if let image {
                    Image(uiImage: image).resizable().scaledToFit()
                        .modifier(PictureActions(file: file, session: session))
                } else {
                    ProgressView().tint(Palette.orange)
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .overlay(alignment: .bottom) {
                if let problem {
                    HStack(alignment: .top, spacing: 6) {
                        Image(systemName: "exclamationmark.triangle").font(.system(size: 12))
                        Text(problem)
                            .font(Typeface.small)
                            .fixedSize(horizontal: false, vertical: true)
                        Spacer(minLength: 0)
                        Image(systemName: "xmark").font(.system(size: 10, weight: .bold))
                    }
                    .foregroundStyle(Palette.error)
                    .padding(8)
                    .background(RoundedRectangle(cornerRadius: Corners.of(9)).fill(Palette.error.opacity(0.1)))
                    .background(RoundedRectangle(cornerRadius: Corners.of(9)).fill(Color.black.opacity(0.6)))
                    .contentShape(Rectangle())
                    .onTapGesture { self.problem = nil }
                    .padding(12)
                }
            }
            .environment(\.pictureProblem, { words in problem = words })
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
            guard let data = await app.pictureData(file, session: session) else {
                problem = "Could not load \(file.name)."
                return
            }
            if motion, let moving = await AnimatedPicture.load(data, budget: 96 * 1024 * 1024) {
                animated = moving
                return
            }
            guard let full = UIImage(data: data) else { return }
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
        .background(RoundedRectangle(cornerRadius: Corners.of(8)).fill(Palette.hi.opacity(0.06)))
        .clipShape(RoundedRectangle(cornerRadius: Corners.of(8)))
        .accessibilityHidden(true)
    }

    private var symbol: String {
        switch kind {
        case .image: "photo"
        case .pdf: "doc.richtext"
        case .text: "doc.text"
        case .video: "film"
        case .audio: "waveform"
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

/// A picture the model sent, at its own shape, downloaded once with the token. An animated
/// GIF (or PNG) moves, unless Settings, Motion says nothing moves.
struct SentImage: View {
    let file: AttachmentRef
    let session: String?
    @Environment(AppModel.self) private var app
    @Environment(\.garyMotion) private var motion
    @Environment(\.pictureGrows) private var grows
    @State private var y: CGFloat = 0
    @State private var image: UIImage?
    @State private var animated: UIImage?

    var body: some View {
        Group {
            if let animated {
                AnimatedImageView(image: animated)
                    .aspectRatio(animated.size, contentMode: .fit)
            } else if let image {
                Image(uiImage: image).resizable().scaledToFit()
            } else {
                RoundedRectangle(cornerRadius: Corners.of(14)).fill(Palette.hi.opacity(0.06))
                    .frame(height: 180)
                    .overlay(ProgressView().tint(Palette.orange))
            }
        }
        .frame(maxWidth: .infinity, maxHeight: 420, alignment: .leading)
        .clipShape(RoundedRectangle(cornerRadius: Corners.of(14)))
        .overlay(RoundedRectangle(cornerRadius: Corners.of(14)).strokeBorder(Palette.line, lineWidth: 1))
        .onGeometryChange(for: CGFloat.self) { $0.frame(in: .global).minY } action: { y = $0 }
        .task(id: file.id) { await load() }
    }

    private func load() async {
        guard let data = await app.pictureData(file, session: session) else { return }
        if motion, let moving = await AnimatedPicture.load(data, budget: 40 * 1024 * 1024) {
            grows(y)
            animated = moving
            app.pictureLoaded()
            return
        }
        guard let full = UIImage(data: data) else { return }
        let ready = ImagePrep.thumbnail(full, side: 1600)
        grows(y)
        image = ready
        app.pictureLoaded()
    }
}

/// A picture with more than one frame (GIF, animated PNG) as an animated UIImage, its frames made
/// smaller so all of them fit in `budget` bytes. Off the main thread; nil for a still picture.
enum AnimatedPicture {
    /// At most this many frames are kept; a longer animation drops frames evenly.
    static let maxFrames = 240

    static func load(_ data: Data, budget: Int) async -> UIImage? {
        await Task.detached(priority: .userInitiated) { AnimatedPicture.make(data, budget: budget) }.value
    }

    static func make(_ data: Data, budget: Int) -> UIImage? {
        guard let source = CGImageSourceCreateWithData(data as CFData, nil) else { return nil }
        let count = CGImageSourceGetCount(source)
        guard count > 1 else { return nil }
        let step = max(1, Int((Double(count) / Double(maxFrames)).rounded(.up)))
        let picked = Array(stride(from: 0, to: count, by: step))

        var width = 1.0
        var height = 1.0
        if let first = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any] {
            width = max(1, (first[kCGImagePropertyPixelWidth] as? NSNumber)?.doubleValue ?? 1)
            height = max(1, (first[kCGImagePropertyPixelHeight] as? NSNumber)?.doubleValue ?? 1)
        }
        let longest = max(width, height)
        let ratio = max(0.05, min(width, height) / longest)
        // frames x longest side x shorter side x 4 bytes must fit in the budget
        let fits = (Double(budget) / (Double(picked.count) * 4 * ratio)).squareRoot()
        let side = Int(min(longest, 1200, max(120, fits)))
        let options: [CFString: Any] = [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceShouldCacheImmediately: true,
            kCGImageSourceThumbnailMaxPixelSize: side,
        ]

        var frames: [UIImage] = []
        var delays: [Double] = []
        for index in picked {
            guard let frame = CGImageSourceCreateThumbnailAtIndex(source, index, options as CFDictionary) else {
                continue
            }
            frames.append(UIImage(cgImage: frame))
            var delay = 0.0
            for skipped in index..<min(index + step, count) { delay += frameDelay(source, skipped) }
            delays.append(delay)
        }
        guard frames.count > 1 else { return nil }
        // UIImage plays every frame for as long: a longer frame is repeated
        let unit = max(0.02, delays.min() ?? 0.1)
        var sequence: [UIImage] = []
        for (frame, delay) in zip(frames, delays) {
            let repeats = min(50, max(1, Int((delay / unit).rounded())))
            sequence.append(contentsOf: repeatElement(frame, count: repeats))
        }
        return UIImage.animatedImage(with: sequence, duration: Double(sequence.count) * unit)
    }

    /// How long one frame shows; 0.1 s when it says nothing or less than 0.011 s, as browsers do.
    private static func frameDelay(_ source: CGImageSource, _ index: Int) -> Double {
        guard let properties = CGImageSourceCopyPropertiesAtIndex(source, index, nil) as? [CFString: Any] else {
            return 0.1
        }
        var value: NSNumber?
        if let gif = properties[kCGImagePropertyGIFDictionary] as? [CFString: Any] {
            value = (gif[kCGImagePropertyGIFUnclampedDelayTime] ?? gif[kCGImagePropertyGIFDelayTime]) as? NSNumber
        } else if let png = properties[kCGImagePropertyPNGDictionary] as? [CFString: Any] {
            value = (png[kCGImagePropertyAPNGUnclampedDelayTime] ?? png[kCGImagePropertyAPNGDelayTime]) as? NSNumber
        }
        let delay = value?.doubleValue ?? 0.1
        return delay < 0.011 ? 0.1 : delay
    }
}

/// An animated UIImage, played by a UIImageView (SwiftUI's Image shows only its first frame).
struct AnimatedImageView: UIViewRepresentable {
    let image: UIImage

    func makeUIView(context: Context) -> UIImageView {
        let view = UIImageView()
        view.contentMode = .scaleAspectFit
        view.clipsToBounds = true
        view.accessibilityIgnoresInvertColors = true
        view.setContentHuggingPriority(.defaultLow, for: .horizontal)
        view.setContentHuggingPriority(.defaultLow, for: .vertical)
        view.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        view.setContentCompressionResistancePriority(.defaultLow, for: .vertical)
        return view
    }

    func updateUIView(_ view: UIImageView, context: Context) {
        if view.image !== image { view.image = image }
    }

    func sizeThatFits(_ proposal: ProposedViewSize, uiView: UIImageView, context: Context) -> CGSize? {
        let natural = image.size
        guard natural.width > 0, natural.height > 0 else { return nil }
        let ratio = natural.height / natural.width
        var width = natural.width
        if let proposed = proposal.width, proposed.isFinite { width = proposed }
        var size = CGSize(width: width, height: width * ratio)
        if let proposed = proposal.height, proposed.isFinite, size.height > proposed {
            size = CGSize(width: proposed / ratio, height: proposed)
        }
        return size
    }
}

// --- files of a chat, saving and sharing -------------------------------------------------------

/// Files of a chat (pictures, videos, anything Gary sent) downloaded once into the temporary
/// folder, as temporaryDirectory/chat-files/<id>/<name>: what Save puts in Photos, what Share
/// hands on and what the players and Quick Look open. A file is downloaded once, however many
/// views ask for it at the same time; the system clears the folder.
@MainActor
@Observable
final class ChatFiles {
    private var urls: [String: URL] = [:]
    @ObservationIgnored private var running: [String: Task<URL, any Error>] = [:]

    /// The file kept for an attachment, when it was downloaded and is still there.
    func url(for file: AttachmentRef) -> URL? {
        guard let url = urls[file.id], FileManager.default.fileExists(atPath: url.path) else { return nil }
        return url
    }

    /// Where an attachment is kept: a folder of its own, so two files of one name do not meet.
    static func place(for file: AttachmentRef) -> URL {
        let folder = FileManager.default.temporaryDirectory
            .appendingPathComponent("chat-files", isDirectory: true)
            .appendingPathComponent(file.id.replacingOccurrences(of: "/", with: "_"), isDirectory: true)
        let name = (file.name as NSString).lastPathComponent
        let safe = name.isEmpty || name == "." || name == ".." ? "file" : name
        return folder.appendingPathComponent(safe)
    }

    /// The attachment as a file: kept, already there from before, or downloaded now.
    func download(_ file: AttachmentRef, session: String, client: GaryClient) async throws -> URL {
        if let known = url(for: file) { return known }
        let target = ChatFiles.place(for: file)
        // a download is moved in whole when it is done, so a file there is complete
        if FileManager.default.fileExists(atPath: target.path) {
            urls[file.id] = target
            return target
        }
        let task: Task<URL, any Error>
        if let started = running[file.id] {
            task = started
        } else {
            let id = file.id
            task = Task {
                try await client.downloadAttachment(session: session, id: id, to: target)
                return target
            }
            running[file.id] = task
        }
        do {
            let url = try await task.value
            urls[file.id] = url
            running[file.id] = nil
            return url
        } catch {
            running[file.id] = nil
            throw error
        }
    }
}

/// Photos, add-only: Gary may put pictures and videos in, never read them.
enum PhotoLibrary {
    /// Add a picture as it is (PNG, JPEG, GIF); nil when it went in, else why not.
    static func add(_ data: Data) async -> String? {
        if let refused = await mayAdd() { return refused }
        do {
            try await PHPhotoLibrary.shared().performChanges {
                PHAssetCreationRequest.forAsset().addResource(with: .photo, data: data, options: nil)
            }
            return nil
        } catch {
            return "Could not save to Photos: \(error.localizedDescription)"
        }
    }

    /// Add a video from its file; nil when it went in, else why not.
    static func addVideo(_ url: URL) async -> String? {
        if let refused = await mayAdd() { return refused }
        do {
            try await PHPhotoLibrary.shared().performChanges {
                PHAssetCreationRequest.forAsset().addResource(with: .video, fileURL: url, options: nil)
            }
            return nil
        } catch {
            return "Could not save the video to Photos: \(error.localizedDescription)"
        }
    }

    private static func mayAdd() async -> String? {
        let status = await PHPhotoLibrary.requestAuthorization(for: .addOnly)
        guard status == .authorized || status == .limited else {
            return "Gary may not add to Photos. Allow it in Settings, Privacy, Photos."
        }
        return nil
    }
}

/// The system share sheet for a file: Save to Files, AirDrop, Save Video and the rest. Shown over
/// whatever is on screen (the chat, or a sheet over it).
@MainActor
enum FileShare {
    static func present(_ url: URL) {
        let scenes = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
        let scene = scenes.first { $0.activationState == .foregroundActive } ?? scenes.first
        guard let root = scene?.keyWindow?.rootViewController ?? scene?.windows.first?.rootViewController else {
            return
        }
        var top = root
        while let next = top.presentedViewController, !next.isBeingDismissed { top = next }
        let sheet = UIActivityViewController(activityItems: [url], applicationActivities: nil)
        if let popover = sheet.popoverPresentationController {
            popover.sourceView = top.view
            popover.sourceRect = CGRect(x: top.view.bounds.midX, y: top.view.bounds.midY, width: 0, height: 0)
            popover.permittedArrowDirections = []
        }
        top.present(sheet, animated: true)
    }
}

extension AppModel {
    /// A chat's file as a file on this phone, downloaded once with the token.
    func chatFile(_ file: AttachmentRef, session: String?) async throws -> URL {
        if let url = chatFiles.url(for: file) { return url }
        guard let session, let client else { throw ApiError(.down, "Not connected to Gary.") }
        return try await chatFiles.download(file, session: session, client: client)
    }

    /// The words for a file that would not download.
    func downloadProblem(_ error: any Error, _ file: AttachmentRef) -> String {
        "Could not download \(file.name): \(ApiError.wrap(error).message)"
    }

    /// A chat's picture as Gary has it: from the file kept for it, else downloaded (and kept).
    func pictureData(_ file: AttachmentRef, session: String?) async -> Data? {
        guard let url = try? await chatFile(file, session: session) else { return nil }
        return try? Data(contentsOf: url, options: .mappedIfSafe)
    }

    /// Put a chat's picture in Photos; the words to show after: "Saved", or why not.
    func savePicture(_ file: AttachmentRef, session: String?) async -> String {
        guard let data = await pictureData(file, session: session) else { return "Could not load the picture." }
        return await PhotoLibrary.add(data) ?? "Saved"
    }

    /// Put a chat's video in Photos; the words to show after: "Saved", or why not.
    func saveVideo(_ file: AttachmentRef, session: String?) async -> String {
        do {
            let url = try await chatFile(file, session: session)
            return await PhotoLibrary.addVideo(url) ?? "Saved"
        } catch {
            return downloadProblem(error, file)
        }
    }

    /// Download a chat's file (once) and open the share sheet for it; nil when it opened, else
    /// why not. `afterMenu` waits for a context menu to close first.
    func shareFile(_ file: AttachmentRef, session: String?, afterMenu: Bool = false) async -> String? {
        do {
            let url = try await chatFile(file, session: session)
            if afterMenu { try? await Task.sleep(for: .milliseconds(400)) }
            FileShare.present(url)
            return nil
        } catch {
            return downloadProblem(error, file)
        }
    }
}

/// Where a picture's Save says why it did not work: the chat's problem line above the
/// composer, or the picture viewer's own.
private struct PictureProblemKey: EnvironmentKey {
    static var defaultValue: ((String) -> Void)? { nil }
}

extension EnvironmentValues {
    var pictureProblem: ((String) -> Void)? {
        get { self[PictureProblemKey.self] }
        set { self[PictureProblemKey.self] = newValue }
    }
}

/// Save to Photos for a picture of a chat: a small round button in its top-right corner, and
/// the same in its context menu (a long press), with Share (Save to Files, AirDrop) next to it.
/// After a save the arrow is a check for a moment; why a save failed goes where the screen shows
/// its problems.
struct PictureActions: ViewModifier {
    let file: AttachmentRef
    let session: String?
    @Environment(AppModel.self) private var app
    @Environment(\.pictureProblem) private var showProblem
    @State private var saving = false
    @State private var saved = false
    /// Why the last save failed, on the button itself where the screen has no problem line.
    @State private var failed: String?

    func body(content: Content) -> some View {
        content
            .contextMenu {
                Button {
                    save()
                } label: {
                    Label("Save to Photos", systemImage: "square.and.arrow.down")
                }
                Button {
                    share()
                } label: {
                    Label("Share", systemImage: "square.and.arrow.up")
                }
            }
            .overlay(alignment: .topTrailing) { button }
            .sensoryFeedback(.impact(weight: .light), trigger: saved) { _, new in new }
    }

    private var button: some View {
        Button {
            save()
        } label: {
            Group {
                if saving {
                    ProgressView().controlSize(.mini).tint(.white)
                } else if saved {
                    Image(systemName: "checkmark")
                } else if failed != nil {
                    Image(systemName: "exclamationmark")
                } else {
                    Image(systemName: "arrow.down.to.line")
                }
            }
            .font(.system(size: 13, weight: .semibold))
            .foregroundStyle(.white)
            .frame(width: 30, height: 30)
            .background(Circle().fill(Color.black.opacity(0.45)))
            .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .disabled(saving)
        .padding(8)
        .accessibilityLabel(saved ? "Saved" : failed ?? "Save \(file.name) to Photos")
        .accessibilityIdentifier("save-picture")
    }

    private func save() {
        guard !saving else { return }
        saving = true
        failed = nil
        Task {
            let words = await app.savePicture(file, session: session)
            saving = false
            guard words == "Saved" else {
                await report(words)
                return
            }
            saved = true
            try? await Task.sleep(for: .seconds(1.5))
            saved = false
        }
    }

    private func share() {
        Task {
            if let words = await app.shareFile(file, session: session, afterMenu: true) { await report(words) }
        }
    }

    private func report(_ words: String) async {
        if let showProblem {
            showProblem(words)
        } else {
            failed = words
            try? await Task.sleep(for: .seconds(4))
            if failed == words { failed = nil }
        }
    }
}
