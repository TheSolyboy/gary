import AVFoundation
import AVKit
import Combine
import CoreMedia
import GaryKit
import QuickLook
import SwiftUI
import UIKit

/// Files the model sent to the chat (send_file), each shown the way it makes sense: an image as
/// wide as the answer (opening big on a tap), a video in a player, audio with play and pause,
/// anything else as a row that opens in Quick Look. Every one can be downloaded: the share sheet
/// saves it to Files, AirDrops it or (a video) saves it to Photos.
struct SentFilesView: View {
    let files: [AttachmentRef]
    let session: String?
    @State private var shown: AttachmentRef?

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            ForEach(files) { file in
                switch AttachKind(rawValue: file.kind) ?? .file {
                case .image:
                    Button {
                        shown = file
                    } label: {
                        SentImage(file: file, session: session)
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Image \(file.name) from Gary")
                    .modifier(PictureActions(file: file, session: session))
                case .video:
                    SentVideo(file: file, session: session)
                case .audio:
                    SentAudio(file: file, session: session)
                case .pdf, .text, .file:
                    SentFileRow(file: file, session: session)
                }
            }
        }
        .sheet(item: $shown) { file in
            ImageSheet(file: file, session: session)
        }
    }
}

// --- video -------------------------------------------------------------------------------------

/// A video Gary sent: a card with a play button. The first tap downloads it once (a spinner while
/// it comes) and plays it in the system player; it never starts on its own. A video this
/// iPhone cannot play opens in Quick Look instead.
struct SentVideo: View {
    let file: AttachmentRef
    let session: String?
    @Environment(AppModel.self) private var app
    @State private var player: AVPlayer?
    /// Width over height, once the video is known; 16:9 before.
    @State private var aspect: CGFloat = 16.0 / 9.0
    @State private var loading = false
    @State private var problem: String?
    @State private var note: String?
    @State private var preview: URL?

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            stage
            HStack(spacing: 8) {
                VStack(alignment: .leading, spacing: 1) {
                    Text(file.name)
                        .font(Typeface.sans(13, .medium, relativeTo: .footnote))
                        .lineLimit(1)
                        .truncationMode(.middle)
                    Text(note ?? (loading ? "downloading, \(sizeText(file.size))" : sizeText(file.size)))
                        .font(Typeface.chip)
                        .foregroundStyle(Palette.dim)
                }
                Spacer(minLength: 0)
                FileShareButton(file: file, session: session) { words in problem = words }
            }
            .padding(.leading, 4)
            if let problem { FileProblemLine(text: problem) { self.problem = nil } }
        }
        .contextMenu {
            Button {
                Task { await saveToPhotos() }
            } label: {
                Label("Save to Photos", systemImage: "square.and.arrow.down")
            }
            Button {
                Task {
                    if let words = await app.shareFile(file, session: session, afterMenu: true) { problem = words }
                }
            } label: {
                Label("Share", systemImage: "square.and.arrow.up")
            }
        }
        .quickLookPreview($preview)
        .onDisappear { player?.pause() }
    }

    private var stage: some View {
        ZStack {
            Color.black
            if let player {
                VideoPlayer(player: player)
            } else {
                Button {
                    Task { await start() }
                } label: {
                    ZStack {
                        Circle().fill(Color.black.opacity(0.45)).frame(width: 54, height: 54)
                        if loading {
                            ProgressView().tint(.white)
                        } else {
                            Image(systemName: "play.fill")
                                .font(.system(size: 20, weight: .semibold))
                                .foregroundStyle(.white)
                        }
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .disabled(loading)
                .accessibilityLabel(loading ? "Downloading \(file.name)" : "Play \(file.name)")
                .accessibilityIdentifier("play-video")
            }
        }
        .aspectRatio(aspect, contentMode: .fit)
        // a tall video is at most 420 points high
        .frame(maxWidth: aspect < 1 ? 420 * aspect : .infinity)
        .clipShape(RoundedRectangle(cornerRadius: Corners.of(14)))
        .overlay(RoundedRectangle(cornerRadius: Corners.of(14)).strokeBorder(Palette.line, lineWidth: 1))
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// Download (once), then play: the tap on play is what starts it.
    private func start() async {
        guard !loading, player == nil else { return }
        loading = true
        problem = nil
        defer { loading = false }
        let url: URL
        do {
            url = try await app.chatFile(file, session: session)
        } catch {
            problem = app.downloadProblem(error, file)
            return
        }
        let info = await VideoInfo.read(url)
        guard info.playable else {
            preview = url
            return
        }
        if let shape = info.aspect { aspect = shape }
        let next = AVPlayer(url: url)
        player = next
        MediaPlayback.begin()
        next.play()
    }

    private func saveToPhotos() async {
        let words = await app.saveVideo(file, session: session)
        guard words == "Saved" else {
            problem = words
            return
        }
        note = "Saved to Photos"
        try? await Task.sleep(for: .seconds(2))
        if note == "Saved to Photos" { note = nil }
    }
}

/// What the player needs to know about a downloaded video, read off the main thread.
enum VideoInfo {
    struct Info: Sendable {
        var playable: Bool
        var aspect: CGFloat?
    }

    static func read(_ url: URL) async -> Info {
        let asset = AVURLAsset(url: url)
        let playable = (try? await asset.load(.isPlayable)) ?? false
        var aspect: CGFloat?
        if playable, let track = try? await asset.loadTracks(withMediaType: .video).first {
            if let natural = try? await track.load(.naturalSize),
                let turn = try? await track.load(.preferredTransform)
            {
                let shown = natural.applying(turn)
                let width = abs(shown.width)
                let height = abs(shown.height)
                if width > 0, height > 0 { aspect = width / height }
            }
        }
        return Info(playable: playable, aspect: aspect)
    }
}

/// Sound from a sent video or audio file plays with the silent switch on, like any player.
@MainActor
enum MediaPlayback {
    static func begin() {
        let session = AVAudioSession.sharedInstance()
        try? session.setCategory(.playback)
        try? session.setActive(true)
    }
}

// --- audio -------------------------------------------------------------------------------------

/// An audio file Gary sent: play and pause, its name and size, and the download button. The
/// first play downloads it once.
struct SentAudio: View {
    let file: AttachmentRef
    let session: String?
    @Environment(AppModel.self) private var app
    @State private var player: AVPlayer?
    @State private var playing = false
    @State private var loading = false
    @State private var problem: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 10) {
                Button {
                    Task { await toggle() }
                } label: {
                    Group {
                        if loading {
                            ProgressView().controlSize(.small).tint(Palette.orange)
                        } else {
                            Image(systemName: playing ? "pause.fill" : "play.fill")
                                .font(.system(size: 15, weight: .semibold))
                                .foregroundStyle(Palette.orangeLight)
                        }
                    }
                    .frame(width: 34, height: 34)
                    .background(RoundedRectangle(cornerRadius: Corners.of(8)).fill(Palette.hi.opacity(0.06)))
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .disabled(loading)
                .accessibilityLabel(playing ? "Pause \(file.name)" : "Play \(file.name)")
                .accessibilityIdentifier("play-audio")
                FileTitle(file: file, detail: loading ? "downloading, \(sizeText(file.size))" : nil)
                Spacer(minLength: 0)
                FileShareButton(file: file, session: session) { words in problem = words }
            }
            .padding(8)
            .garyCard(12)
            if let problem { FileProblemLine(text: problem) { self.problem = nil } }
        }
        .contextMenu {
            Button {
                Task {
                    if let words = await app.shareFile(file, session: session, afterMenu: true) { problem = words }
                }
            } label: {
                Label("Share", systemImage: "square.and.arrow.up")
            }
        }
        .onReceive(NotificationCenter.default.publisher(for: AVPlayerItem.didPlayToEndTimeNotification)) { note in
            guard let item = note.object as? AVPlayerItem, let player, item === player.currentItem else { return }
            playing = false
            player.seek(to: CMTime.zero)
        }
        .onDisappear {
            player?.pause()
            playing = false
        }
    }

    private func toggle() async {
        if let player {
            if playing {
                player.pause()
                playing = false
            } else {
                MediaPlayback.begin()
                player.play()
                playing = true
            }
            return
        }
        guard !loading else { return }
        loading = true
        problem = nil
        defer { loading = false }
        do {
            let url = try await app.chatFile(file, session: session)
            let next = AVPlayer(url: url)
            player = next
            MediaPlayback.begin()
            next.play()
            playing = true
        } catch {
            problem = app.downloadProblem(error, file)
        }
    }
}

// --- documents and other files -----------------------------------------------------------------

/// A PDF, a text file or any other file Gary sent: icon, name and size. A tap downloads it once
/// and opens it in Quick Look (which shows what it can); the button on the right downloads it.
struct SentFileRow: View {
    let file: AttachmentRef
    let session: String?
    @Environment(AppModel.self) private var app
    @State private var loading = false
    @State private var problem: String?
    @State private var preview: URL?

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 10) {
                Button {
                    Task { await open() }
                } label: {
                    HStack(spacing: 10) {
                        FileIcon(kind: AttachKind(rawValue: file.kind) ?? .file, image: nil)
                            .overlay {
                                if loading { ProgressView().controlSize(.small).tint(Palette.orange) }
                            }
                        FileTitle(file: file, detail: loading ? "downloading, \(sizeText(file.size))" : nil)
                        Spacer(minLength: 0)
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .disabled(loading)
                .accessibilityLabel("Open \(file.name), \(sizeText(file.size))")
                .accessibilityIdentifier("open-file")
                FileShareButton(file: file, session: session) { words in problem = words }
            }
            .padding(8)
            .garyCard(12)
            if let problem { FileProblemLine(text: problem) { self.problem = nil } }
        }
        .contextMenu {
            Button {
                Task { await open() }
            } label: {
                Label("Open", systemImage: "eye")
            }
            Button {
                Task {
                    if let words = await app.shareFile(file, session: session, afterMenu: true) { problem = words }
                }
            } label: {
                Label("Share", systemImage: "square.and.arrow.up")
            }
        }
        .quickLookPreview($preview)
    }

    private func open() async {
        guard !loading else { return }
        loading = true
        problem = nil
        defer { loading = false }
        do {
            preview = try await app.chatFile(file, session: session)
        } catch {
            problem = app.downloadProblem(error, file)
        }
    }
}

// --- the parts ---------------------------------------------------------------------------------

/// A file's name and, under it, its size (or what is happening to it).
struct FileTitle: View {
    let file: AttachmentRef
    var detail: String? = nil

    var body: some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(file.name)
                .font(Typeface.sans(13, .medium, relativeTo: .footnote))
                .foregroundStyle(Palette.text)
                .lineLimit(1)
                .truncationMode(.middle)
            Text(detail ?? sizeText(file.size))
                .font(Typeface.chip)
                .foregroundStyle(Palette.dim)
                .lineLimit(1)
        }
    }
}

/// Download: fetches the file once (a spinner while it comes), then opens the share sheet, where
/// Save to Files, AirDrop and Save Video are. Why it failed goes to `onProblem`.
struct FileShareButton: View {
    let file: AttachmentRef
    let session: String?
    let onProblem: (String) -> Void
    @Environment(AppModel.self) private var app
    @State private var loading = false

    var body: some View {
        Button {
            guard !loading else { return }
            loading = true
            Task {
                let words = await app.shareFile(file, session: session)
                loading = false
                if let words { onProblem(words) }
            }
        } label: {
            Group {
                if loading {
                    ProgressView().controlSize(.small).tint(Palette.orange)
                } else {
                    Image(systemName: "arrow.down.circle")
                        .font(.system(size: 19, weight: .regular))
                        .foregroundStyle(Palette.muted)
                }
            }
            .frame(width: 36, height: 36)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(loading)
        .accessibilityLabel(loading ? "Downloading \(file.name)" : "Download \(file.name)")
        .accessibilityIdentifier("download-file")
    }
}

/// Why a file did not download or save, under it; a tap clears it.
struct FileProblemLine: View {
    let text: String
    let onClear: () -> Void

    var body: some View {
        HStack(alignment: .top, spacing: 6) {
            Image(systemName: "exclamationmark.triangle").font(.system(size: 12))
            Text(text)
                .font(Typeface.small)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            Image(systemName: "xmark").font(.system(size: 10, weight: .bold))
        }
        .foregroundStyle(Palette.error)
        .padding(8)
        .background(RoundedRectangle(cornerRadius: Corners.of(9)).fill(Palette.error.opacity(0.1)))
        .contentShape(Rectangle())
        .onTapGesture { onClear() }
        .accessibilityAddTraits(.isButton)
        .accessibilityHint("Clears the message")
    }
}
