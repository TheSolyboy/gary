import GaryKit
import SwiftUI
import UIKit
import UniformTypeIdentifiers

/// The share sheet's "Gary": share photos, a PDF, a link or text from another app into a new
/// chat. It reads the connection the app saved in the shared Keychain group, uploads the files,
/// starts the turn and closes; the turn runs in gary serve, and the chat is at the top of Chats.
final class ShareViewController: UIViewController {
    override func viewDidLoad() {
        super.viewDidLoad()
        let model = ShareModel(items: (extensionContext?.inputItems as? [NSExtensionItem]) ?? []) {
            [weak self] in
            self?.extensionContext?.completeRequest(returningItems: nil)
        }
        let host = UIHostingController(rootView: ShareView(model: model))
        addChild(host)
        host.view.frame = view.bounds
        host.view.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        view.addSubview(host.view)
        host.didMove(toParent: self)
        Task { await model.load() }
    }
}

struct SharedFile: Identifiable {
    let id = UUID()
    var file: PreparedFile
}

@MainActor
@Observable
final class ShareModel {
    enum Phase: Equatable {
        case reading, ready, sending, sent(String), failed(String)
    }

    var phase: Phase = .reading
    var text = ""
    var files: [SharedFile] = []
    var agents: [Agent] = []
    var agent = "gary"
    let connection: Connection?
    private let items: [NSExtensionItem]
    private let close: () -> Void

    init(items: [NSExtensionItem], close: @escaping () -> Void) {
        self.items = items
        self.close = close
        let group = Bundle.main.object(forInfoDictionaryKey: "GaryKeychainGroup") as? String
        connection = ConnectionStore(accessGroup: group).load()
    }

    func load() async {
        var texts: [String] = []
        for item in items {
            for provider in item.attachments ?? [] {
                if provider.hasItemConformingToTypeIdentifier(UTType.image.identifier) {
                    if let data = await load(Data.self, from: provider),
                        let file = ImagePrep.file(
                            data: data, name: provider.suggestedName.map { $0 + ".jpg" } ?? photoName(),
                            type: provider.registeredContentTypes.first(where: { $0.conforms(to: .image) }))
                    {
                        files.append(SharedFile(file: file))
                    }
                } else if provider.hasItemConformingToTypeIdentifier(UTType.url.identifier),
                    !provider.hasItemConformingToTypeIdentifier(UTType.fileURL.identifier)
                {
                    if let url = await load(URL.self, from: provider) { texts.append(url.absoluteString) }
                } else if provider.hasItemConformingToTypeIdentifier(UTType.plainText.identifier) {
                    if let shared = await load(String.self, from: provider) { texts.append(shared) }
                } else if let type = provider.registeredContentTypes.first,
                    let data = await load(Data.self, from: provider)
                {
                    let name = (provider.suggestedName ?? "file") + (type.preferredFilenameExtension.map { ".\($0)" } ?? "")
                    if let file = ImagePrep.file(data: data, name: name, type: type) {
                        files.append(SharedFile(file: file))
                    }
                }
            }
        }
        text = texts.joined(separator: "\n")
        phase = .ready
        if let connection, let client = try? GaryClient(connection: connection) {
            agents = (try? await client.agents()) ?? []
        }
    }

    private func load<T: Transferable & Sendable>(_ type: T.Type, from provider: NSItemProvider) async -> T? {
        await withCheckedContinuation { (done: CheckedContinuation<T?, Never>) in
            _ = provider.loadTransferable(type: type) { result in
                done.resume(returning: try? result.get())
            }
        }
    }

    var problem: String? {
        if connection == nil { return "Open Gary and connect it to your gary serve first." }
        for shared in files {
            if let why = refuseFile(
                name: shared.file.name, size: shared.file.data.count, type: shared.file.mediaType, count: 0)
            {
                return why
            }
        }
        if files.count > maxFiles { return "At most \(maxFiles) files per message." }
        return nil
    }

    func send() async {
        guard let connection, let client = try? GaryClient(connection: connection), problem == nil else { return }
        phase = .sending
        do {
            let session = try await client.createSession(agent: agent)
            var ids: [String] = []
            for shared in files {
                let ref = try await client.upload(
                    shared.file.data, name: shared.file.name, mediaType: shared.file.mediaType)
                ids.append(ref.id)
            }
            let prompt = text.trimmingCharacters(in: .whitespacesAndNewlines)
            // The turn belongs to gary serve: once it has started, this sheet may close.
            for try await _ in client.turn(session.id, text: prompt.isEmpty ? "Look at this." : prompt, attachments: ids) {
                break
            }
            phase = .sent(session.id)
            try? await Task.sleep(for: .seconds(1.2))
            close()
        } catch {
            phase = .failed((error as? ApiError)?.message ?? error.localizedDescription)
        }
    }

    func cancel() {
        close()
    }
}

struct ShareView: View {
    @Bindable var model: ShareModel

    var body: some View {
        NavigationStack {
            Form {
                if let problem = model.problem {
                    Section {
                        Label(problem, systemImage: "exclamationmark.triangle")
                            .foregroundStyle(Color(red: 0.94, green: 0.42, blue: 0.31))
                    }
                }
                Section("Message") {
                    TextField("What should Gary do with it?", text: $model.text, axis: .vertical)
                        .lineLimit(3...8)
                }
                if !model.files.isEmpty {
                    Section("Files") {
                        ForEach(model.files) { shared in
                            HStack {
                                if let thumbnail = shared.file.thumbnail {
                                    Image(uiImage: thumbnail).resizable().scaledToFill()
                                        .frame(width: 36, height: 36)
                                        .clipShape(RoundedRectangle(cornerRadius: 7))
                                } else {
                                    Image(systemName: "doc").frame(width: 36, height: 36)
                                }
                                Text(shared.file.name).lineLimit(1).truncationMode(.middle)
                                Spacer()
                                Text(sizeText(shared.file.data.count)).foregroundStyle(.secondary).font(.caption)
                            }
                        }
                    }
                }
                if model.agents.count > 1 {
                    Section("Who answers") {
                        Picker("Agent", selection: $model.agent) {
                            ForEach(model.agents) { agent in
                                Text(agent.name).tag(agent.id)
                            }
                        }
                    }
                }
                switch model.phase {
                case .reading:
                    Section { ProgressView("Reading what you shared") }
                case .sending:
                    Section { ProgressView("Sending to Gary") }
                case .sent:
                    Section { Label("Sent. The chat is at the top of Chats in Gary.", systemImage: "checkmark") }
                case .failed(let message):
                    Section { Label(message, systemImage: "xmark").foregroundStyle(.red) }
                case .ready:
                    EmptyView()
                }
            }
            .navigationTitle("New Gary chat")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { model.cancel() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Send") { Task { await model.send() } }
                        .disabled(model.phase != .ready && !isFailed || model.problem != nil)
                }
            }
        }
        .tint(Color(red: 0.95, green: 0.56, blue: 0.17))
        .preferredColorScheme(.dark)
    }

    private var isFailed: Bool {
        if case .failed = model.phase { return true }
        return false
    }
}
