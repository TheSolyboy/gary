import GaryKit
import SwiftUI
import WebKit

/// Memory, from the chat's top-right button: the same 3D picture as the desktop's Memory page
/// and the web UI. It is the desktop's own engine (Stage, graph.ts, graph3d.ts, clusters.ts),
/// bundled into memory-stage.html by apps/ios/scripts/build-memory-stage.sh and shown in a
/// WKWebView; nothing here draws memories itself. Over it: the bank, a search that lights up
/// matches, the legend, and List for the plain list.
struct MemoryScreen: View {
    enum Mode: String, CaseIterable {
        case graph = "Graph"
        case list = "List"
    }

    @Environment(AppModel.self) private var app
    @Environment(\.garyMotion) private var motion
    @State private var stage: MemoryStage?
    @State private var banks: [MemoryBank] = []
    @State private var bank: String?
    @State private var graph: MemoryGraph?
    @State private var loading = false
    @State private var problem: String?
    @State private var query = ""
    @State private var matches: Int?
    @State private var mode: Mode = .graph
    @State private var open: Memory?
    @State private var legend: [StageLegendEntry] = []
    @State private var stageFailed = false
    @FocusState private var searching: Bool

    var body: some View {
        ZStack {
            if mode == .graph && !stageFailed {
                if let stage {
                    MemoryStageView(stage: stage)
                        // a new stage (another theme) is a new web view on screen
                        .id(ObjectIdentifier(stage))
                        .ignoresSafeArea(edges: [.bottom, .horizontal])
                        .accessibilityLabel("Memory picture: \(graph?.nodes.count ?? 0) memories")
                        .accessibilityHint("Tap a memory to read it")
                }
            } else {
                MemoryList(bank: bank, query: query)
                    .padding(.top, 118)
            }
            VStack(spacing: 0) {
                controls
                Spacer(minLength: 0)
                if mode == .graph && !stageFailed {
                    legendBar
                }
            }
            if mode == .graph, !stageFailed, graph != nil, graph?.nodes.isEmpty == true, problem == nil {
                Text("Nothing remembered here yet.")
                    .font(Typeface.callout)
                    .foregroundStyle(Palette.muted)
            }
        }
        .garyScreen(covered: open != nil)
        .navigationTitle("Memory")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                if mode == .graph && !stageFailed {
                    Button {
                        stage?.home()
                    } label: {
                        Image(systemName: "scope")
                    }
                    .accessibilityLabel("Show the whole cloud")
                }
            }
        }
        .sheet(item: $open, onDismiss: { stage?.select(nil) }) { memory in
            MemoryDetail(memory: memory, bank: bank)
                .presentationDetents([.medium, .large])
        }
        .onAppear {
            if app.launch.page == "memory-list" { mode = .list }
            if stage == nil { makeStage() }
            stage?.setMotion(motion)
        }
        .onChange(of: motion) { _, value in stage?.setMotion(value) }
        // another theme: the picture is made again in its colours (the desktop keys its stage
        // on the theme the same way)
        .onChange(of: Look.shared.stamp) { _, _ in
            makeStage()
            stage?.setMotion(motion)
            if let graph { stage?.show(graph) }
            Task { await search() }
        }
        .task(id: bank ?? "") { await load() }
        .task(id: query) { await search() }
    }

    // --- the parts -----------------------------------------------------------------------------

    /// A new picture in the theme the app wears now.
    private func makeStage() {
        let made = MemoryStage(theme: Look.shared.theme)
        made.onSelect = { id in
            guard let id, let node = graph?.nodes.first(where: { $0.id == id }) else { return }
            searching = false
            open = node
        }
        made.onFail = { stageFailed = true }
        made.onLegend = { legend = $0 }
        stage = made
    }

    private var controls: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                bankPicker
                Spacer(minLength: 4)
                Picker("View", selection: $mode) {
                    ForEach(Mode.allCases, id: \.self) { Text($0.rawValue).tag($0) }
                }
                .pickerStyle(.segmented)
                .fixedSize()
                .accessibilityIdentifier("memory-mode")
            }
            HStack(spacing: 8) {
                Image(systemName: "magnifyingglass").font(.system(size: 14)).foregroundStyle(Palette.dim)
                TextField("Search memory", text: $query)
                    .font(Typeface.callout)
                    .focused($searching)
                    .submitLabel(.search)
                    .autocorrectionDisabled()
                    .accessibilityIdentifier("memory-search")
                if let matches, !query.isEmpty, mode == .graph {
                    Text(matches == 1 ? "1 match" : "\(matches) matches")
                        .font(Typeface.chip)
                        .foregroundStyle(Palette.orangeLight)
                }
                if !query.isEmpty {
                    Button {
                        query = ""
                    } label: {
                        Image(systemName: "xmark.circle.fill").foregroundStyle(Palette.dim)
                    }
                    .accessibilityLabel("Clear search")
                }
            }
            .padding(.horizontal, 11)
            .padding(.vertical, 9)
            .background(RoundedRectangle(cornerRadius: Corners.of(11)).fill(Palette.hi.opacity(0.06)))
            if let problem {
                NoteRow(icon: "exclamationmark.triangle", text: problem, error: true)
            }
            if stageFailed && mode == .graph {
                NoteRow(icon: "info.circle", text: "The 3D picture could not start on this iPhone; here is the list.")
            }
        }
        .padding(12)
        .garyGlass(16)
        .padding(.horizontal, 12)
        .padding(.top, 6)
    }

    /// Always shown, also with one bank, so it is clear which bank this is.
    private var bankPicker: some View {
        Menu {
            ForEach(banks.isEmpty ? [MemoryBank(bank: currentBank, isDefault: true)] : banks) { option in
                Button {
                    bank = option.isDefault ? nil : option.bank
                } label: {
                    let who = option.agents.map { app.agent($0).name }.joined(separator: ", ")
                    if option.bank == currentBank {
                        Label(who.isEmpty ? option.bank : "\(option.bank) · \(who)", systemImage: "checkmark")
                    } else {
                        Text(who.isEmpty ? option.bank : "\(option.bank) · \(who)")
                    }
                }
            }
        } label: {
            HStack(spacing: 6) {
                Image(systemName: "externaldrive").font(.system(size: 12))
                Text(currentBank).font(Typeface.chip).lineLimit(1)
                Image(systemName: "chevron.down").font(.system(size: 9, weight: .bold))
            }
            .foregroundStyle(Palette.text)
            .padding(.horizontal, 10)
            .padding(.vertical, 7)
            .background(RoundedRectangle(cornerRadius: Corners.of(9)).fill(Palette.hi.opacity(0.07)))
        }
        .accessibilityLabel("Memory bank, \(currentBank)")
        .accessibilityIdentifier("memory-bank")
    }

    private var currentBank: String {
        bank ?? banks.first(where: \.isDefault)?.bank ?? graph?.bank ?? "gary"
    }

    private var legendBar: some View {
        let kinds = graph?.kinds ?? [:]
        return VStack(alignment: .leading, spacing: 8) {
            FlowLayout(spacing: 12) {
                ForEach(legend) { entry in
                    HStack(spacing: 6) {
                        Circle().fill(entry.fresh).frame(width: 9, height: 9)
                            .shadow(color: entry.fresh.opacity(0.8), radius: 4)
                        Text(entry.type).font(Typeface.chip)
                        Text(compactNumber(kinds[entry.type] ?? 0)).font(Typeface.chip).foregroundStyle(Palette.muted)
                    }
                }
            }
            HStack(spacing: 8) {
                Text("new").font(Typeface.chip).foregroundStyle(Palette.muted)
                LinearGradient(
                    colors: [legend.first?.fresh ?? Palette.orange, legend.first?.old ?? Palette.dim],
                    startPoint: .leading, endPoint: .trailing
                )
                .frame(width: 70, height: 5)
                .clipShape(Capsule())
                Text("old").font(Typeface.chip).foregroundStyle(Palette.muted)
                Spacer(minLength: 6)
                if let graph {
                    Text(
                        graph.total > graph.nodes.count
                            ? "\(graph.nodes.count) of \(compactNumber(graph.total))" : "\(graph.nodes.count) memories"
                    )
                    .font(Typeface.chip)
                    .foregroundStyle(Palette.dim)
                }
                if loading { ProgressView().controlSize(.mini).tint(Palette.orange) }
            }
        }
        .padding(12)
        .garyGlass(14)
        .padding(.horizontal, 12)
        .padding(.bottom, 10)
        .accessibilityElement(children: .combine)
    }

    // --- calls ---------------------------------------------------------------------------------

    private func load() async {
        guard let client = app.client else { return }
        // the banks and the picture as they were last time (the graph from Caches/, every
        // memory of the bank), at once and without a spinner; then Gary is asked whether the
        // picture changed (If-None-Match: a 304 sends nothing)
        if let kept = app.kept, banks.isEmpty, let found = try? await kept.memoryBanks() { banks = found }
        let keptGraph = app.graphs?.kept(bank: bank)
        if let keptGraph, keptGraph != graph?.raw, let found = try? MemoryGraph(raw: keptGraph) {
            graph = found
            stage?.show(found)
        }
        loading = graph == nil
        defer { loading = false }
        if let found = try? await client.memoryBanks() { banks = found }
        do {
            if (app.health?.api ?? 1) >= 13 {
                // every memory: the phone's GPU draws 22 000 points fine
                if let found = try await client.memoryGraphAll(bank: bank, kept: keptGraph) {
                    app.graphs?.keep(found.raw, bank: bank)
                    if found.raw != graph?.raw {
                        graph = found
                        stage?.show(found)
                    }
                }
            } else {
                // an older Gary: the newest 5000 at most
                let found = try await client.memoryGraph(limit: 5000, bank: bank)
                if found.raw != graph?.raw {
                    graph = found
                    stage?.show(found)
                }
            }
            problem = nil
            await search()
        } catch let error as ApiError where error.status == 503 {
            problem = "Memory is off or not running in this Gary. Turn it on in Settings on the desktop."
        } catch {
            // a kept picture stays without an error
            if graph == nil { problem = (error as? ApiError)?.message ?? error.localizedDescription }
            app.noteFailure(error)
        }
    }

    /// The memories that match the search, lit up in the picture (the same call as the
    /// desktop's search: the graph route with q and no links).
    private func search() async {
        let text = query.trimmingCharacters(in: .whitespaces)
        guard !text.isEmpty else {
            matches = nil
            stage?.match(nil)
            return
        }
        try? await Task.sleep(for: .milliseconds(280))
        guard !Task.isCancelled, let client = app.client else { return }
        do {
            let found = try await client.memoryGraph(limit: 1000, bank: bank, query: text, links: false)
            guard !Task.isCancelled else { return }
            matches = found.nodes.count
            stage?.match(found.ids)
        } catch {
            guard !Task.isCancelled else { return }
            problem = (error as? ApiError)?.message ?? error.localizedDescription
        }
    }
}

/// One line of the legend: a type and its colour, new and old, as the engine draws them.
struct StageLegendEntry: Identifiable, Equatable, Sendable {
    let type: String
    let fresh: Color
    let old: Color

    var id: String { type }
}

/// The web view with the bundled Stage. Swift hands it the graph and the search; it tells Swift
/// when it is ready (with the legend), when a memory is tapped, and when WebGL fails. The page
/// never sees the token.
@MainActor
final class MemoryStage {
    let web: WKWebView
    var onSelect: ((String?) -> Void)?
    var onFail: (() -> Void)?
    var onLegend: (([StageLegendEntry]) -> Void)?
    private var ready = false
    private var graph: Data?
    private var matched: [String]?
    private var motion = true
    private let messages: StageMessages

    /// `theme`: the look the picture is drawn in. Gary's own adds nothing to the page, so his
    /// picture is exactly the one it always was.
    init(theme: Theme = .gary) {
        let handler = StageMessages()
        let config = WKWebViewConfiguration()
        config.userContentController.add(handler, name: "gary")
        if !theme.looksLikeGary, let data = try? JSONEncoder().encode(theme.json),
            let json = String(data: data, encoding: .utf8)
        {
            // JSON is a JavaScript value; the two line separators JSON allows in a string are
            // escaped too. The page checks the theme again before it uses it.
            let literal = json.replacingOccurrences(of: "\u{2028}", with: "\\u2028")
                .replacingOccurrences(of: "\u{2029}", with: "\\u2029")
            config.userContentController.addUserScript(
                WKUserScript(
                    source: "window.garyTheme = \(literal);", injectionTime: .atDocumentStart, forMainFrameOnly: true))
        }
        config.suppressesIncrementalRendering = true
        web = WKWebView(frame: .zero, configuration: config)
        web.isOpaque = false
        web.backgroundColor = .clear
        web.scrollView.backgroundColor = .clear
        web.scrollView.isScrollEnabled = false
        web.scrollView.bounces = false
        web.scrollView.alwaysBounceVertical = false
        web.scrollView.contentInsetAdjustmentBehavior = .never
        web.scrollView.minimumZoomScale = 1
        web.scrollView.maximumZoomScale = 1
        web.allowsLinkPreview = false
        messages = handler
        handler.stage = self
        if let url = Bundle.main.url(forResource: "memory-stage", withExtension: "html") {
            web.loadFileURL(url, allowingReadAccessTo: url.deletingLastPathComponent())
        } else {
            Task { @MainActor in self.onFail?() }
        }
    }

    func show(_ graph: MemoryGraph) {
        self.graph = graph.raw
        send()
    }

    func match(_ ids: [String]?) {
        matched = ids
        guard ready else { return }
        if let ids {
            run("window.gary.setMatched(JSON.parse(ids))", ["ids": json(ids)])
        } else {
            run("window.gary.setMatched(null)", [:])
        }
    }

    func select(_ id: String?) {
        guard ready else { return }
        if let id {
            run("window.gary.setSelected(id)", ["id": id])
        } else {
            run("window.gary.setSelected(null)", [:])
        }
    }

    func setMotion(_ value: Bool) {
        motion = value
        guard ready else { return }
        run("window.gary.setMotion(on)", ["on": value])
    }

    func home() {
        guard ready else { return }
        run("window.gary.home()", [:])
    }

    fileprivate func received(_ type: String, id: String?, legend: [StageLegendEntry]) {
        switch type {
        case "ready":
            ready = true
            if !legend.isEmpty { onLegend?(legend) }
            run("window.gary.setMotion(on)", ["on": motion])
            send()
        case "select":
            onSelect?(id)
        case "fail":
            onFail?()
        default:
            break
        }
    }

    private func send() {
        guard ready, let graph, let text = String(data: graph, encoding: .utf8) else { return }
        run("window.gary.setGraph(JSON.parse(graph))", ["graph": text])
        if let matched {
            run("window.gary.setMatched(JSON.parse(ids))", ["ids": json(matched)])
        }
    }

    private func json(_ ids: [String]) -> String {
        (try? String(data: JSONEncoder().encode(ids), encoding: .utf8)) ?? "[]"
    }

    /// WebKit's own method, not Swift's wrapper around it (`callAsyncJavaScript(_:arguments:in:in:`):
    /// the wrapper lives in a library iOS 18 does not have, and an app that links it does not open
    /// there. The wrapper does nothing but call this one.
    private func run(_ body: String, _ arguments: [String: Any]) {
        web.__callAsyncJavaScript(body, arguments: arguments, inFrame: nil, in: .page, completionHandler: nil)
    }
}

/// Receives the page's messages; holds the stage weakly, so the web view (which keeps its
/// handlers) does not keep the stage alive.
@MainActor
private final class StageMessages: NSObject {
    weak var stage: MemoryStage?
}

extension StageMessages: @preconcurrency WKScriptMessageHandler {
    func userContentController(
        _ userContentController: WKUserContentController, didReceive message: WKScriptMessage
    ) {
        guard let body = message.body as? [String: Any], let type = body["type"] as? String else { return }
        let id = body["id"] as? String
        var legend: [StageLegendEntry] = []
        for entry in body["legend"] as? [[String: Any]] ?? [] {
            guard let kind = entry["type"] as? String else { continue }
            legend.append(
                StageLegendEntry(
                    type: kind, fresh: cssColour(entry["fresh"] as? String), old: cssColour(entry["old"] as? String)))
        }
        stage?.received(type, id: id, legend: legend)
    }
}

/// "rgb(242, 144, 43)" (graph.ts memoryCss) as a Color.
func cssColour(_ css: String?) -> Color {
    guard let css else { return Palette.dim }
    let numbers = css.split(whereSeparator: { !"0123456789.".contains($0) }).compactMap { Double($0) }
    guard numbers.count >= 3 else { return Palette.dim }
    return Color(red: numbers[0] / 255, green: numbers[1] / 255, blue: numbers[2] / 255)
}

struct MemoryStageView: UIViewRepresentable {
    let stage: MemoryStage

    func makeUIView(context: Context) -> WKWebView { stage.web }
    func updateUIView(_ view: WKWebView, context: Context) {}
}
