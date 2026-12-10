import GaryKit
import SwiftUI
import UIKit
import WebKit

// Artifacts on the phone (API 15): the card an `artifact` call draws in the chat, the viewer
// (a sheet from the card, a pushed page from the Artifacts page) and the Artifacts page itself.
// The desktop's components/Artifact.tsx and screens/Artifacts.tsx are the reference.

/// The SF Symbol for an artifact's kind.
func artifactSymbol(_ kind: String) -> String {
    switch kind {
    case "html": "macwindow"
    case "svg": "photo"
    case "markdown": "doc.richtext"
    default: "chevron.left.forwardslash.chevron.right"
    }
}

/// An artifact's kind as a small tinted square.
struct ArtifactKindIcon: View {
    let kind: String
    var side: CGFloat = 34

    var body: some View {
        Image(systemName: artifactSymbol(kind))
            .font(.system(size: side * 0.42, weight: .medium))
            .foregroundStyle(Palette.orangeLight)
            .frame(width: side, height: side)
            .background(RoundedRectangle(cornerRadius: side * 0.28).fill(Palette.orange.opacity(0.14)))
            .overlay(RoundedRectangle(cornerRadius: side * 0.28).strokeBorder(Palette.orange.opacity(0.25), lineWidth: 1))
            .accessibilityHidden(true)
    }
}

/// The card an artifact call draws in the transcript: kind, title, version, a line of what it
/// holds; "writing…" while the model writes it. A tap opens it. No Quiff here: the live one
/// works under the answer.
struct ArtifactCardView: View {
    let card: ArtifactCard
    let onOpen: (ArtifactRef) -> Void

    private var busy: Bool { card.status == .writing || card.status == .running }

    private var title: String {
        if !card.title.isEmpty { return card.title }
        return card.action == "update" ? "Changing an artifact" : "A new artifact"
    }

    private var line: String {
        switch card.status {
        case .writing: return "writing…"
        case .running: return card.action == "update" ? "saving the new version…" : "saving…"
        case .error: return card.error ?? "It could not be made."
        case .ok: return card.excerpt ?? ""
        }
    }

    var body: some View {
        Button {
            if let id = card.id, card.canOpen { onOpen(ArtifactRef(id: id, version: card.version)) }
        } label: {
            HStack(alignment: .center, spacing: 12) {
                ArtifactKindIcon(kind: card.kind)
                VStack(alignment: .leading, spacing: 4) {
                    HStack(spacing: 6) {
                        Text(title)
                            .font(Typeface.sans(15, .semibold, relativeTo: .subheadline))
                            .lineLimit(1)
                        if let version = card.version {
                            Text("v\(version)").font(Typeface.chip).foregroundStyle(Palette.dim)
                        }
                    }
                    HStack(spacing: 6) {
                        if busy {
                            ProgressView().controlSize(.mini).tint(Palette.orange)
                        }
                        Text(line)
                            .font(card.status == .ok ? Typeface.small : Typeface.mono(12, relativeTo: .footnote))
                            .foregroundStyle(card.status == .error ? Palette.error : busy ? Palette.orangeLight : Palette.muted)
                            .lineLimit(2)
                    }
                }
                Spacer(minLength: 4)
                if !card.kindChip.isEmpty { Chip(text: card.kindChip) }
                if card.canOpen {
                    Image(systemName: "chevron.right")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(Palette.dim)
                }
            }
            .padding(12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .garyCard(14, selected: busy)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .combine)
        .accessibilityLabel("Artifact \(title), \(card.kindChip), \(line)")
        .accessibilityHint(card.canOpen ? "Opens it" : "")
        .accessibilityIdentifier("artifact-card")
    }
}

// --- the viewer ----------------------------------------------------------------------------------

/// One artifact at full size: the page or drawing (in a sandboxed web view), the document, or
/// the code; the version picker; Copy and Share. As a page (from the Artifacts page) it also has
/// Open chat, Rename, Pin and Delete.
struct ArtifactViewer: View {
    let ref: ArtifactRef
    /// Opened from a card in the chat (a sheet): no Open chat, it is that chat.
    var inChat = false

    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss
    @State private var detail: ArtifactDetail?
    /// The version asked for; nil is the newest.
    @State private var version: Int?
    @State private var started = false
    @State private var problem: String?
    @State private var loading = false
    @State private var source = false
    @State private var copied = 0
    @State private var shareFile: URL?
    @State private var renaming = false
    @State private var newTitle = ""
    @State private var deleting = false
    @State private var changeProblem: String?

    var body: some View {
        VStack(spacing: 0) {
            if let detail {
                header(detail)
                content(detail)
            } else if let problem {
                VStack(spacing: 12) {
                    NoteRow(icon: "exclamationmark.triangle", text: problem, error: true)
                    Button("Try again") { Task { await load() } }
                        .buttonStyle(GaryButtonStyle(kind: .quiet))
                        .accessibilityIdentifier("artifact-retry")
                }
                .padding(24)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                HStack(spacing: 8) {
                    ProgressView().tint(Palette.orange)
                    Text("Opening the artifact…").font(Typeface.small).foregroundStyle(Palette.muted)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .garyScreen()
        .navigationTitle(detail?.summary.title ?? "Artifact")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar { toolbar }
        .task(id: version) {
            if !started {
                started = true
                version = ref.version
                if ref.version != nil { return }  // the change of `version` loads it
            }
            await load()
        }
        // a chat changed this artifact: its newest version shows
        .onChange(of: app.artifactsMade) { _, _ in
            guard app.madeArtifact?.id == ref.id else { return }
            if version == nil {
                Task { await load() }
            } else {
                version = nil
            }
        }
        .alert("Rename", isPresented: $renaming) {
            TextField("Title", text: $newTitle)
            Button("Cancel", role: .cancel) {}
            Button("Rename") { Task { await rename() } }
        }
        .confirmationDialog("Delete this artifact?", isPresented: $deleting, titleVisibility: .visible) {
            Button("Delete", role: .destructive) { Task { await delete() } }
        } message: {
            Text("Every version of \"\(detail?.summary.title ?? "it")\" is removed. The chat that made it stays.")
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("artifact-viewer")
    }

    // --- the parts -----------------------------------------------------------------------------

    private func header(_ detail: ArtifactDetail) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                ArtifactKindIcon(kind: detail.summary.kind, side: 28)
                Chip(text: detail.summary.kindChip)
                if detail.summary.pinned { Chip(text: "pinned", tone: .running) }
                Spacer(minLength: 4)
                versionPicker(detail)
            }
            if detail.summary.kind != "code" {
                Picker("Show", selection: $source) {
                    Text("Preview").tag(false)
                    Text(detail.summary.kind == "markdown" ? "Text" : "Code").tag(true)
                }
                .pickerStyle(.segmented)
                .accessibilityIdentifier("artifact-source")
            }
            if !inChat {
                chatLine(detail)
            }
            if let changeProblem {
                NoteRow(icon: "exclamationmark.triangle", text: changeProblem, error: true)
                    .onTapGesture { self.changeProblem = nil }
            }
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 10)
    }

    private func versionPicker(_ detail: ArtifactDetail) -> some View {
        HStack(spacing: 4) {
            Button {
                if let previous = detail.previousVersion { version = previous }
            } label: {
                Image(systemName: "chevron.left").frame(width: 30, height: 30)
            }
            .disabled(detail.previousVersion == nil || loading)
            .accessibilityLabel("Older version")
            .accessibilityIdentifier("artifact-older")
            Text("v\(detail.shown) of \(detail.versionNumbers.count)")
                .font(Typeface.chip)
                .foregroundStyle(Palette.muted)
                .monospacedDigit()
                .accessibilityIdentifier("artifact-version")
            Button {
                if let next = detail.nextVersion { version = next == detail.summary.version ? nil : next }
            } label: {
                Image(systemName: "chevron.right").frame(width: 30, height: 30)
            }
            .disabled(detail.nextVersion == nil || loading)
            .accessibilityLabel("Newer version")
            .accessibilityIdentifier("artifact-newer")
        }
        .font(.system(size: 13, weight: .semibold))
        .padding(.horizontal, 4)
        .background(Capsule().fill(Palette.hi.opacity(0.06)))
    }

    @ViewBuilder
    private func chatLine(_ detail: ArtifactDetail) -> some View {
        if let session = detail.summary.sessionID, let title = detail.sessionTitle {
            Button {
                app.open(session: session)
            } label: {
                HStack(spacing: 6) {
                    Image(systemName: "bubble.left").font(.system(size: 12))
                    Text("Open chat").font(Typeface.sans(13, .semibold, relativeTo: .footnote))
                    Text(sessionTitle(title, id: session))
                        .font(Typeface.small)
                        .foregroundStyle(Palette.muted)
                        .lineLimit(1)
                    Spacer(minLength: 0)
                    Text(ago(detail.summary.updatedAt)).font(Typeface.chip).foregroundStyle(Palette.dim)
                }
                .foregroundStyle(Palette.orangeLight)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("artifact-open-chat")
        } else {
            HStack(spacing: 6) {
                Text(detail.chatDeleted ? "chat deleted" : "made outside a chat")
                    .font(Typeface.small)
                    .foregroundStyle(Palette.dim)
                Spacer(minLength: 0)
                Text(ago(detail.summary.updatedAt)).font(Typeface.chip).foregroundStyle(Palette.dim)
            }
        }
    }

    @ViewBuilder
    private func content(_ detail: ArtifactDetail) -> some View {
        let kind = detail.summary.kind
        if (kind == "html" || kind == "svg") && !source {
            if let client = app.client,
                let url = client.artifactURL(raw: detail.summary.raw, version: detail.shown, frame: kind == "svg")
            {
                ArtifactWebView(url: url)
                    .ignoresSafeArea(edges: .bottom)
            } else {
                NoteRow(icon: "exclamationmark.triangle", text: "This Gary sent no link to show it; update gary serve.", error: true)
                    .padding(24)
                Spacer()
            }
        } else if kind == "markdown" && !source {
            ScrollView {
                MarkdownView(source: detail.content)
                    .padding(16)
            }
        } else {
            ScrollView([.vertical, .horizontal]) {
                Text(detail.content)
                    .font(Typeface.code)
                    .foregroundStyle(Palette.text)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: true, vertical: false)
                    .padding(16)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            .background(Palette.lo.opacity(0.3))
            .accessibilityIdentifier("artifact-code")
        }
    }

    @ToolbarContentBuilder
    private var toolbar: some ToolbarContent {
        if inChat {
            ToolbarItem(placement: .cancellationAction) {
                Button("Done") { dismiss() }
            }
        }
        ToolbarItemGroup(placement: .topBarTrailing) {
            if let detail {
                Button {
                    UIPasteboard.general.string = detail.content
                    copied += 1
                } label: {
                    Image(systemName: copied > 0 ? "checkmark" : "doc.on.doc")
                }
                .sensoryFeedback(.success, trigger: copied)
                .accessibilityLabel("Copy")
                .accessibilityIdentifier("artifact-copy")
                if let shareFile {
                    ShareLink(item: shareFile) {
                        Image(systemName: "square.and.arrow.up")
                    }
                    .accessibilityLabel("Share as a file")
                    .accessibilityIdentifier("artifact-share")
                }
                if !inChat {
                    Menu {
                        Button {
                            newTitle = detail.summary.title
                            renaming = true
                        } label: {
                            Label("Rename", systemImage: "pencil")
                        }
                        Button {
                            Task { await pin(!detail.summary.pinned) }
                        } label: {
                            Label(detail.summary.pinned ? "Unpin" : "Pin", systemImage: detail.summary.pinned ? "pin.slash" : "pin")
                        }
                        Button(role: .destructive) {
                            deleting = true
                        } label: {
                            Label("Delete", systemImage: "trash")
                        }
                    } label: {
                        Image(systemName: "ellipsis.circle")
                    }
                    .accessibilityLabel("More")
                    .accessibilityIdentifier("artifact-more")
                }
            }
        }
    }

    // --- calls ---------------------------------------------------------------------------------

    private func load() async {
        // what this phone kept of it first (no wait), then Gary's
        if detail?.id != ref.id || detail?.shown != (version ?? detail?.summary.version),
            let kept = try? await app.kept?.artifact(ref.id, version: version)
        {
            show(kept)
        }
        guard let client = app.client else { return }
        loading = true
        defer { loading = false }
        do {
            let found = try await client.artifact(ref.id, version: version)
            show(found)
            problem = nil
        } catch {
            // a kept copy stays on screen when the refresh fails; with nothing to show, say why
            if detail == nil { problem = "Could not open the artifact: " + message(error) }
            app.noteFailure(error)
        }
    }

    private func show(_ found: ArtifactDetail) {
        detail = found
        shareFile = writeShareFile(found)
    }

    /// The shown version as a file in tmp/, named like gary serve names it, for Share.
    private func writeShareFile(_ found: ArtifactDetail) -> URL? {
        let folder = FileManager.default.temporaryDirectory
            .appendingPathComponent("artifacts", isDirectory: true)
            .appendingPathComponent("\(found.id)-v\(found.shown)", isDirectory: true)
        let file = folder.appendingPathComponent(found.fileName)
        do {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            try Data(found.content.utf8).write(to: file, options: .atomic)
            return file
        } catch {
            changeProblem = "Could not make a file to share: \(error.localizedDescription)"
            return nil
        }
    }

    private func rename() async {
        let title = newTitle.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let client = app.client, !title.isEmpty else { return }
        do {
            let summary = try await client.renameArtifact(ref.id, title: title)
            detail?.summary.title = summary.title
            changeProblem = nil
            app.artifactsChanged()
        } catch {
            changeProblem = "Could not rename it: " + message(error)
        }
    }

    private func pin(_ pinned: Bool) async {
        guard let client = app.client else { return }
        do {
            let summary = try await client.pinArtifact(ref.id, pinned: pinned)
            detail?.summary.pinned = summary.pinned
            changeProblem = nil
            app.artifactsChanged()
        } catch {
            changeProblem = "Could not \(pinned ? "pin" : "unpin") it: " + message(error)
        }
    }

    private func delete() async {
        guard let client = app.client else { return }
        do {
            try await client.deleteArtifact(ref.id)
            app.artifactsChanged()
            dismiss()
        } catch {
            changeProblem = "Could not delete it: " + message(error)
        }
    }

    private func message(_ error: any Error) -> String {
        (error as? ApiError)?.message ?? error.localizedDescription
    }
}

/// A page or drawing in a web view of its own: no stored data (a non-persistent store), the
/// signed `/raw` link (gary serve's CSP sandboxes it: no origin, no network), and every link
/// that leaves it opens in Safari instead of here.
struct ArtifactWebView: UIViewRepresentable {
    let url: URL
    /// The theme's paint, read where the view is made, so a new theme reaches the web view's ground.
    var look = Look.shared.stamp

    func makeCoordinator() -> ArtifactWebCoordinator { ArtifactWebCoordinator() }

    func makeUIView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.defaultWebpagePreferences.allowsContentJavaScript = true
        let web = WKWebView(frame: .zero, configuration: config)
        let ground = UIColor(Palette.artGround)
        web.isOpaque = false
        web.backgroundColor = ground
        web.scrollView.backgroundColor = ground
        web.allowsLinkPreview = false
        web.navigationDelegate = context.coordinator
        web.uiDelegate = context.coordinator
        web.accessibilityIdentifier = "artifact-web"
        context.coordinator.page = url
        web.load(URLRequest(url: url))
        return web
    }

    func updateUIView(_ web: WKWebView, context: Context) {
        let ground = UIColor(Palette.artGround)
        if web.backgroundColor != ground {
            web.backgroundColor = ground
            web.scrollView.backgroundColor = ground
        }
        guard context.coordinator.page != url else { return }
        context.coordinator.page = url
        web.load(URLRequest(url: url))
    }
}

@MainActor
final class ArtifactWebCoordinator: NSObject {
    /// The artifact's own address: the only page this view shows.
    var page: URL?

    func stays(_ target: URL?) -> Bool {
        guard let target else { return false }
        if ["about", "blob", "data"].contains(target.scheme ?? "") { return true }
        return withoutFragment(target) == page.map(withoutFragment)
    }

    private func withoutFragment(_ url: URL) -> String {
        var parts = URLComponents(url: url, resolvingAgainstBaseURL: false)
        parts?.fragment = nil
        return parts?.string ?? url.absoluteString
    }

    func leave(_ target: URL?) {
        guard let target, let scheme = target.scheme?.lowercased(), ["http", "https", "mailto", "tel"].contains(scheme)
        else { return }
        UIApplication.shared.open(target)
    }
}

extension ArtifactWebCoordinator: @preconcurrency WKNavigationDelegate {
    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction) async
        -> WKNavigationActionPolicy
    {
        // frames inside the artifact may load what its CSP allows; the page itself never moves
        if navigationAction.targetFrame?.isMainFrame == false { return .allow }
        if stays(navigationAction.request.url) { return .allow }
        leave(navigationAction.request.url)
        return .cancel
    }
}

extension ArtifactWebCoordinator: @preconcurrency WKUIDelegate {
    /// window.open and target=_blank: to Safari, never a second web view here.
    func webView(
        _ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
        for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures
    ) -> WKWebView? {
        leave(navigationAction.request.url)
        return nil
    }
}

// --- the Artifacts page --------------------------------------------------------------------------

/// An artifact pushed from the Artifacts page.
struct ArtifactPageRoute: Hashable {
    let id: String
}

/// Everything Gary has made (from the side bar): search over title and content, a kind filter,
/// pinned ones on top, swipe to pin or delete; a tap opens the viewer.
struct ArtifactsView: View {
    @Environment(AppModel.self) private var app
    @State private var list: [ArtifactSummary]?
    @State private var total = 0
    @State private var query = ""
    @State private var kind: ArtifactKind?
    @State private var problem: String?
    @State private var deleting: ArtifactSummary?
    @State private var turningOn = false
    /// "Turn it on" asks first (while a theme's picture is worn).
    @State private var askingOn = false

    private var pinned: [ArtifactSummary] { (list ?? []).filter(\.pinned) }
    private var others: [ArtifactSummary] { (list ?? []).filter { !$0.pinned } }

    var body: some View {
        List {
            if app.config?.artifacts?.enabled == false {
                offBar
            }
            filter
            if let problem {
                VStack(alignment: .leading, spacing: 8) {
                    NoteRow(icon: "exclamationmark.triangle", text: problem, error: true)
                    Button("Try again") { Task { await load() } }
                        .font(Typeface.sans(14, .semibold, relativeTo: .subheadline))
                        .accessibilityIdentifier("artifacts-retry")
                }
                .listRowBackground(Color.clear)
            }
            if let list {
                if list.isEmpty {
                    Text(emptyText)
                        .font(Typeface.small)
                        .foregroundStyle(Palette.muted)
                        .listRowBackground(Color.clear)
                }
                if !pinned.isEmpty {
                    Section {
                        ForEach(pinned) { row($0) }
                    } header: {
                        Text("Pinned").font(Typeface.label).foregroundStyle(Palette.dim)
                    }
                }
                if !others.isEmpty {
                    Section {
                        ForEach(others) { row($0) }
                    } header: {
                        Text(pinned.isEmpty ? "Newest first" : "Everything else")
                            .font(Typeface.label)
                            .foregroundStyle(Palette.dim)
                    }
                }
            } else if problem == nil {
                HStack(spacing: 8) {
                    ProgressView().tint(Palette.orange)
                    Text("Reading the artifacts…").font(Typeface.small).foregroundStyle(Palette.muted)
                }
                .listRowBackground(Color.clear)
            }
        }
        .listStyle(.insetGrouped)
        .searchable(text: $query, placement: .navigationBarDrawer(displayMode: .always), prompt: "Search artifacts")
        .garyScreen()
        .navigationTitle("Artifacts")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if list != nil {
                ToolbarItem(placement: .topBarTrailing) {
                    Text("\(total)").font(Typeface.chip).foregroundStyle(Palette.muted)
                }
            }
        }
        .task(id: "\(query)|\(kind?.rawValue ?? "")|\(app.artifactsVersion)") {
            if !query.isEmpty { try? await Task.sleep(for: .milliseconds(300)) }
            guard !Task.isCancelled else { return }
            await load()
        }
        .task { await app.loadConfig() }
        .refreshable { await load() }
        .confirmationDialog(
            "Delete this artifact?", isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } }),
            titleVisibility: .visible, presenting: deleting
        ) { artifact in
            Button("Delete", role: .destructive) { Task { await delete(artifact) } }
        } message: { artifact in
            Text("Every version of \"\(artifact.title)\" is removed. The chat that made it stays.")
        }
    }

    private var emptyText: String {
        if !query.isEmpty { return "Nothing matches \"\(query)\"." }
        if let kind { return "No \(kind.label.lowercased()) yet." }
        return "Nothing yet. Ask Gary for a page, a drawing, a document or a script, and it lands here."
    }

    private func turnOn() {
        Task {
            turningOn = true
            await app.changeConfig(["artifacts": .object(["enabled": .bool(true)])])
            turningOn = false
        }
    }

    private var offBar: some View {
        VStack(alignment: .leading, spacing: 8) {
            Label("Artifacts are off", systemImage: "power")
                .font(Typeface.sans(15, .semibold, relativeTo: .headline))
            Text("Gary makes no new ones. The ones it made stay here.")
                .font(Typeface.small)
                .foregroundStyle(Palette.muted)
            Button {
                // Gary makes artifacts again: with a theme's picture under the app, iOS asks first
                if Look.shared.asksFirst { askingOn = true } else { turnOn() }
            } label: {
                Text(turningOn ? "Turning on…" : "Turn it on")
            }
            .buttonStyle(GaryButtonStyle(kind: .orange))
            .disabled(turningOn)
            .accessibilityIdentifier("artifacts-turn-on")
            .confirmationDialog("Turn artifacts on?", isPresented: $askingOn, titleVisibility: .visible) {
                Button("Turn them on") { turnOn() }
            } message: {
                Text("Gary makes artifacts again.")
            }
            if let failed = app.configProblem {
                NoteRow(icon: "exclamationmark.triangle", text: failed, error: true)
            }
        }
        .padding(.vertical, 4)
        .listRowBackground(Palette.orange.opacity(0.08))
    }

    private var filter: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                kindButton(nil, "All")
                ForEach(ArtifactKind.allCases, id: \.self) { kind in
                    kindButton(kind, kind.label)
                }
            }
            .padding(.vertical, 2)
        }
        .listRowBackground(Color.clear)
        .listRowInsets(EdgeInsets(top: 0, leading: 16, bottom: 0, trailing: 16))
    }

    private func kindButton(_ value: ArtifactKind?, _ title: String) -> some View {
        let on = kind == value
        return Button {
            kind = value
        } label: {
            HStack(spacing: 5) {
                if let value { Image(systemName: artifactSymbol(value.rawValue)).font(.system(size: 11)) }
                Text(title).font(Typeface.sans(13, on ? .semibold : .medium, relativeTo: .footnote))
            }
            .padding(.horizontal, 11)
            .padding(.vertical, 7)
            .garyCard(10, selected: on)
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(on ? .isSelected : [])
        .accessibilityIdentifier("artifacts-kind-\(value?.rawValue ?? "all")")
    }

    private func row(_ artifact: ArtifactSummary) -> some View {
        let agent = app.agent(artifact.agent)
        return NavigationLink(value: ArtifactPageRoute(id: artifact.id)) {
            HStack(alignment: .top, spacing: 12) {
                ArtifactKindIcon(kind: artifact.kind)
                VStack(alignment: .leading, spacing: 4) {
                    Text(artifact.title.isEmpty ? "Untitled" : artifact.title)
                        .font(Typeface.sans(15, .semibold, relativeTo: .body))
                        .lineLimit(2)
                    if !artifact.excerpt.isEmpty {
                        Text(artifact.excerpt)
                            .font(artifact.kind == "code" ? Typeface.mono(12, relativeTo: .footnote) : Typeface.small)
                            .foregroundStyle(Palette.muted)
                            .lineLimit(2)
                    }
                    HStack(spacing: 6) {
                        Chip(text: artifact.kindChip)
                        Circle().fill(Palette.agent(agent)).frame(width: 6, height: 6)
                        Text(agent.name).font(Typeface.chip).foregroundStyle(Palette.muted).lineLimit(1)
                        if artifact.versions > 1 {
                            Text("v\(artifact.versions)").font(Typeface.chip).foregroundStyle(Palette.dim)
                        }
                        Spacer(minLength: 0)
                        Text(ago(artifact.updatedAt)).font(Typeface.chip).foregroundStyle(Palette.dim)
                    }
                }
            }
            .padding(.vertical, 4)
        }
        .listRowBackground(Palette.hi.opacity(0.04))
        .swipeActions(edge: .trailing, allowsFullSwipe: false) {
            Button(role: .destructive) {
                deleting = artifact
            } label: {
                Label("Delete", systemImage: "trash")
            }
        }
        .swipeActions(edge: .leading) {
            Button {
                Task { await pin(artifact, !artifact.pinned) }
            } label: {
                Label(artifact.pinned ? "Unpin" : "Pin", systemImage: artifact.pinned ? "pin.slash" : "pin")
            }
            .tint(Palette.orange)
        }
        .contextMenu {
            Button {
                Task { await pin(artifact, !artifact.pinned) }
            } label: {
                Label(artifact.pinned ? "Unpin" : "Pin", systemImage: artifact.pinned ? "pin.slash" : "pin")
            }
            Button(role: .destructive) {
                deleting = artifact
            } label: {
                Label("Delete", systemImage: "trash")
            }
        }
        .accessibilityIdentifier("artifact-\(artifact.id)")
    }

    // --- calls ---------------------------------------------------------------------------------

    private func load() async {
        // the list as it was last time first (no wait, no empty page), then a fresh one
        if list == nil, let kept = try? await app.kept?.artifacts(query: query, kind: kind?.rawValue) {
            list = sortArtifacts(kept.artifacts)
            total = kept.total
        }
        guard let client = app.client else { return }
        do {
            let found = try await client.artifacts(query: query, kind: kind?.rawValue)
            list = sortArtifacts(found.artifacts)
            total = found.total
            problem = nil
            app.online = true
        } catch {
            if (error as? ApiError)?.status == 404 {
                problem = "This Gary has no artifacts yet: update gary serve (API 15)."
            } else if list == nil {
                problem = "Could not read the artifacts: " + ((error as? ApiError)?.message ?? error.localizedDescription)
            }
            app.noteFailure(error)
        }
    }

    private func pin(_ artifact: ArtifactSummary, _ pinned: Bool) async {
        guard let client = app.client else { return }
        do {
            let changed = try await client.pinArtifact(artifact.id, pinned: pinned)
            if var current = list, let index = current.firstIndex(where: { $0.id == artifact.id }) {
                current[index].pinned = changed.pinned
                list = sortArtifacts(current)
            }
            problem = nil
            app.artifactsChanged()
        } catch {
            problem = "Could not \(pinned ? "pin" : "unpin") it: " + ((error as? ApiError)?.message ?? error.localizedDescription)
        }
    }

    private func delete(_ artifact: ArtifactSummary) async {
        deleting = nil
        guard let client = app.client else { return }
        do {
            try await client.deleteArtifact(artifact.id)
            list?.removeAll { $0.id == artifact.id }
            total = max(0, total - 1)
            problem = nil
            app.artifactsChanged()
        } catch {
            problem = "Could not delete it: " + ((error as? ApiError)?.message ?? error.localizedDescription)
        }
    }
}
