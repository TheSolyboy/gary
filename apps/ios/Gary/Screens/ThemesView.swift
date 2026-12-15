import GaryKit
import SwiftUI

/// Themes (from the side bar, API 24): the ones installed on Gary (its own first) and the
/// marketplace (the website's list, through Gary, which checks every theme again). Each card
/// shows a live preview drawn from that theme's own values. Use wears a theme at once; Preview
/// dresses the whole app in it until Keep or Back (the bar at the bottom, on every page);
/// Install, Update and Remove change what is installed. The same screen as the desktop's
/// (apps/desktop/src/screens/Themes.tsx), the logic in GaryKit's Themes.swift and
/// ThemePackage.swift. See docs/themes.md. A theme package (API 27) is worn with what the phone can
/// show: its colours, fonts, corners, background picture and choices; a stylesheet ("layout") is
/// for the desktop and the web, and the page says so once.
struct ThemesView: View {
    @Environment(AppModel.self) private var app
    @Environment(\.openURL) private var openURL
    @State private var query = ""
    @State private var sort = "new"
    @State private var market: MarketList?
    @State private var marketProblem: String?
    @State private var marketLoading = false
    /// The theme an action runs for (its button spins, the others wait).
    @State private var busy: String?
    /// What went wrong per theme, shown in its card.
    @State private var problems: [String: ThemeProblem] = [:]
    /// The card asking "Remove ...?".
    @State private var asking: String?
    /// A theme just installed (not used yet): its card says so.
    @State private var installed: String?
    @State private var demoDone = false

    var body: some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 12) {
                if !app.canTheme {
                    NoteRow(icon: "paintpalette", text: "This Gary is too old for themes. Update gary serve to use them.")
                        .padding(14)
                        .garyCard(14)
                } else {
                    if hasThemeFiles(app.health?.api) {
                        reach
                    }
                    if let problem = Look.shared.pictureProblem {
                        NoteRow(icon: "photo", text: "The theme's background picture could not be worn: \(problem)", error: true)
                            .fixedSize(horizontal: false, vertical: true)
                            .accessibilityIdentifier("theme-look-error")
                    }
                    installedSection
                    marketSection
                    makeYourOwn
                }
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 12)
        }
        .scrollDismissesKeyboard(.immediately)
        .garyScreen()
        .navigationTitle("Themes")
        .navigationBarTitleDisplayMode(.inline)
        .refreshable {
            await app.refreshThemes()
            await loadMarket()
        }
        .task { await app.refreshThemes() }
        .task(id: "\(sort) \(query)") {
            // the search waits for a pause in typing
            if !query.isEmpty { try? await Task.sleep(for: .milliseconds(250)) }
            guard !Task.isCancelled else { return }
            await loadMarket()
        }
        .accessibilityIdentifier("themes")
    }

    /// What a theme can change on this phone, in one line.
    private var reach: some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: "iphone").font(.system(size: 12)).foregroundStyle(Palette.dim).padding(.top, 2)
            Text(phoneThemeReach).font(Typeface.small).foregroundStyle(Palette.muted)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
        }
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("themes-reach")
    }

    // --- installed ----------------------------------------------------------------------------

    private var installedThemes: [ThemeEntry] { orderInstalled(app.themeList?.themes ?? []) }

    @ViewBuilder
    private var installedSection: some View {
        HStack(alignment: .firstTextBaseline) {
            SectionLabel(text: "Installed")
            if app.themeList != nil {
                Text("\(installedThemes.count)").font(Typeface.dot(13, relativeTo: .caption)).foregroundStyle(Palette.dim)
            }
        }
        if app.themeList == nil {
            if let problem = app.themesProblem {
                NoteRow(icon: "exclamationmark.triangle", text: problem, error: true)
            } else {
                HStack(spacing: 8) {
                    ProgressView().tint(Palette.orange)
                    Text("Loading the themes…").font(Typeface.small).foregroundStyle(Palette.muted)
                }
            }
        }
        ForEach(installedThemes) { entry in
            installedCard(entry)
        }
    }

    private func installedCard(_ entry: ThemeEntry) -> some View {
        let theme = entry.usable
        let active = app.themeList?.active == entry.id
        let previewed = Look.shared.previewing == entry.id
        let link = entry.source == "market" ? repoLink(entry.repo, path: entry.path, sha: entry.sha) : nil
        let own = entry.id == defaultThemeID
        // Gary's own look is named by the app; every theme by its name in quotes, with its id
        let shown = own ? ownLookName : quotedThemeName(entry.usable?.name)
        return VStack(alignment: .leading, spacing: 8) {
            ThemePreviewView(theme: theme, name: shown)
            HStack(spacing: 8) {
                Text(shown).font(Typeface.headline).lineLimit(1)
                    .accessibilityIdentifier("theme-name")
                if active { Chip(text: "active", tone: .ok).accessibilityIdentifier("theme-active") }
                if previewed { Chip(text: "previewing", tone: .running) }
                if restyles(theme) { layoutChip.accessibilityIdentifier("theme-restyles") }
                Spacer(minLength: 0)
            }
            if !own {
                Text(printableThemeText(entry.id)).font(Typeface.mono(12)).foregroundStyle(Palette.dim)
                    .lineLimit(1).truncationMode(.middle)
                    .accessibilityIdentifier("theme-id")
            }
            if let theme {
                Text("by \(own ? theme.author : quotedThemeName(theme.author)) · v\(theme.version) · \(theme.scheme)")
                    .font(Typeface.small).foregroundStyle(Palette.muted)
                if !theme.description.isEmpty {
                    Text(theme.description).font(Typeface.small).foregroundStyle(Palette.text)
                        .fixedSize(horizontal: false, vertical: true)
                }
                choices(theme)
            }
            sourceLine(themeSourceLine(entry), link: link, label: repoLabel(entry.repo, entry.path))
            if let problem = entry.problem {
                NoteRow(icon: "exclamationmark.triangle", text: "Can't be used: \(problem)", error: true)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("theme-problem")
            }
            CardProblem(problem: problems[entry.id])
            if asking == entry.id {
                removeAsk(entry)
            } else {
                HStack(spacing: 8) {
                    if theme != nil && !active {
                        actionButton("Use", id: entry.id, main: true, identifier: "theme-use") { await use(entry.id) }
                    }
                    if let theme, !active, !previewed {
                        Button("Preview") {
                            Task {
                                // another theme tried from the marketplace goes first
                                await app.dropTried(except: entry.id)
                                // an installed theme: Keep uses it as it is installed
                                app.previewSha = nil
                                Look.shared.preview(entry.id, theme, rev: entry.rev)
                            }
                        }
                            .buttonStyle(SmallButtonStyle())
                            .accessibilityIdentifier("theme-preview-button")
                    }
                    if entry.source != "builtin" {
                        Button("Remove", role: .destructive) { asking = entry.id }
                            .buttonStyle(SmallButtonStyle(danger: true))
                            .disabled(busy != nil)
                            .accessibilityIdentifier("theme-remove")
                    }
                    Spacer(minLength: 0)
                }
            }
        }
        .padding(12)
        .garyCard(14, selected: active)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("theme-card-\(entry.id)")
    }

    /// Gary's question before a theme is removed (a file theme's files go for good): in the ink
    /// of Gary's own cards (Look.card), on an opaque ground of its own in any theme but his.
    private func removeAsk(_ entry: ThemeEntry) -> some View {
        let ink = Look.shared.card
        return VStack(alignment: .leading, spacing: 8) {
            Text("Remove the theme \(themeLabel(name: entry.usable?.name, id: entry.id)) from Gary?").font(Typeface.callout)
                .foregroundStyle(ink.paint.text)
                .fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 8) {
                Button {
                    Task { await remove(entry.id) }
                } label: {
                    HStack(spacing: 6) {
                        if busy == entry.id { ProgressView().controlSize(.mini).tint(ink.paint.orange) }
                        Text("Remove")
                    }
                }
                .buttonStyle(CardButtonStyle(paint: ink.paint, part: .danger, small: true))
                .disabled(busy != nil)
                .accessibilityIdentifier("theme-remove-yes")
                Button("Cancel") { asking = nil }
                    .buttonStyle(CardButtonStyle(paint: ink.paint, small: true))
                Spacer(minLength: 0)
            }
        }
        .padding(10)
        .background(RoundedRectangle(cornerRadius: Corners.of(10)).fill(ink.paint.error.opacity(0.08)))
        .background {
            if !ink.glass { RoundedRectangle(cornerRadius: Corners.of(10)).fill(ink.ground) }
        }
        .overlay(RoundedRectangle(cornerRadius: Corners.of(10)).strokeBorder(ink.paint.error.opacity(0.3), lineWidth: 1))
        .environment(\.colorScheme, ink.scheme)
        .accessibilityIdentifier("theme-remove-ask")
    }

    // --- the marketplace ----------------------------------------------------------------------

    @ViewBuilder
    private var marketSection: some View {
        SectionLabel(text: "Marketplace")
            .padding(.top, 10)
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                Image(systemName: "magnifyingglass").font(.system(size: 14)).foregroundStyle(Palette.dim)
                TextField("Search the marketplace", text: $query)
                    .font(Typeface.callout)
                    .submitLabel(.search)
                    .autocorrectionDisabled()
                    .textInputAutocapitalization(.never)
                    .disabled(market?.off == true)
                    .accessibilityIdentifier("theme-search")
                if !query.isEmpty {
                    Button {
                        query = ""
                    } label: {
                        Image(systemName: "xmark.circle.fill").foregroundStyle(Palette.dim)
                    }
                    .accessibilityLabel("Clear search")
                }
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 10)
            .background(RoundedRectangle(cornerRadius: Corners.of(12)).fill(Palette.hi.opacity(0.06)))
            .overlay(RoundedRectangle(cornerRadius: Corners.of(12)).strokeBorder(Palette.line, lineWidth: 1))
            Picker("Order", selection: $sort) {
                Text("New").tag("new")
                Text("Most installed").tag("top")
            }
            .pickerStyle(.segmented)
            .disabled(market?.off == true)
            .accessibilityIdentifier("theme-sort")
        }
        marketState
        if let market, !market.off {
            ForEach(market.themes) { theme in
                marketCard(theme)
            }
        }
    }

    /// Loading, switched off, the website down (with the list from before, or without), nothing
    /// found.
    @ViewBuilder
    private var marketState: some View {
        if market == nil {
            if let marketProblem {
                note("globe", marketProblem, error: true).accessibilityIdentifier("market-error")
            } else {
                HStack(spacing: 8) {
                    ProgressView().tint(Palette.orange)
                    Text("Asking the marketplace…").font(Typeface.small).foregroundStyle(Palette.muted)
                }
                .accessibilityIdentifier("market-loading")
            }
        } else if let market {
            if market.off {
                note(
                    "globe",
                    "The marketplace is switched off on this Gary. Settings > Features turns it on; the installed themes keep working."
                )
                .accessibilityIdentifier("market-off")
            } else {
                if market.stale {
                    note("clock", "The marketplace doesn't answer right now. This is the list from before.")
                        .accessibilityIdentifier("market-stale")
                }
                if market.themes.isEmpty {
                    note("magnifyingglass", "No themes match.").accessibilityIdentifier("market-empty")
                }
            }
        }
    }

    private func note(_ icon: String, _ text: String, error: Bool = false) -> some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: icon).font(.system(size: 12)).padding(.top, 2)
            Text(text).font(Typeface.small).fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
        }
        .foregroundStyle(error ? Palette.error : Palette.muted)
        .padding(12)
        .background(
            RoundedRectangle(cornerRadius: Corners.of(12)).fill((error ? Palette.error : Palette.hi).opacity(0.06)))
    }

    private func marketCard(_ t: MarketTheme) -> some View {
        let previewed = Look.shared.previewing == t.id
        // a refused one is named by the app (refusedThemeName); every other by its name in quotes
        let shown = t.refusal == nil ? quotedThemeName(t.name) : t.name
        return VStack(alignment: .leading, spacing: 8) {
            ThemePreviewView(theme: t.theme, name: shown)
            HStack(spacing: 8) {
                Text(shown).font(Typeface.headline).lineLimit(1)
                    .accessibilityIdentifier("theme-name")
                if t.installed && !t.update { Chip(text: "installed") }
                if t.update { Chip(text: "update", tone: .running) }
                if previewed { Chip(text: "previewing", tone: .running) }
                if t.restylesLayout { layoutChip.accessibilityIdentifier("market-restyles") }
                Spacer(minLength: 0)
            }
            Text(byLine(t))
                .font(Typeface.small).foregroundStyle(Palette.muted)
            if !t.description.isEmpty {
                Text(t.description).font(Typeface.small).foregroundStyle(Palette.text)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if let theme = t.theme { choices(theme) }
            sourceLine(installsText(t.installs), link: t.link, label: repoLabel(t.repo, t.path))
            CardProblem(problem: problems[t.id] ?? t.refusal.map { ThemeProblem($0) })
            if installed == t.id {
                Text("Installed. Use it from the list above.").font(Typeface.small).foregroundStyle(Palette.ok)
                    .accessibilityIdentifier("theme-installed")
            }
            HStack(spacing: 8) {
                if !t.installed, t.refusal == nil {
                    actionButton("Install", id: t.id, main: true, identifier: "theme-install") { await install(t.id, sha: t.sha) }
                }
                if t.update, t.refusal == nil {
                    actionButton("Update", id: t.id, main: true, identifier: "theme-update") { await install(t.id, sha: t.sha) }
                }
                if t.theme != nil, !previewed {
                    Button("Preview") {
                        Task { await preview(t) }
                    }
                        .buttonStyle(SmallButtonStyle())
                        .disabled(busy != nil)
                        .accessibilityIdentifier("market-preview")
                }
                Spacer(minLength: 0)
            }
        }
        .padding(12)
        .garyCard(14)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("market-card-\(t.id)")
    }

    // --- the parts ------------------------------------------------------------------------------

    /// A theme with a stylesheet: it changes the layout on the desktop and the web (the line at
    /// the top says the phone does not).
    private var layoutChip: some View {
        Chip(text: "layout", tone: .running)
            .accessibilityLabel("Restyles the layout on the desktop and the web")
    }

    /// The choices a theme makes that the phone draws ("a background picture · plain messages").
    @ViewBuilder
    private func choices(_ theme: Theme) -> some View {
        let line = choicesLine(theme)
        if !line.isEmpty {
            Text(line).font(Typeface.chip).foregroundStyle(Palette.dim)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("theme-choices")
        }
    }

    /// "by “someone” · v1.0 · dark" (the scheme when the theme could be read).
    private func byLine(_ t: MarketTheme) -> String {
        var line = (t.author.isEmpty ? "" : "by " + quotedThemeName(t.author) + " · ") + "v" + t.version
        if let theme = t.theme { line += " · " + theme.scheme }
        return line
    }

    /// "owner/repo" or "owner/repo/folder".
    private func repoLabel(_ repo: String?, _ path: String?) -> String? {
        guard let repo, !repo.isEmpty else { return nil }
        guard let path, !path.isEmpty else { return repo }
        return repo + "/" + path
    }

    /// Where a theme comes from (a commit, the installs) and a link to it on GitHub.
    private func sourceLine(_ text: String, link: String?, label: String?) -> some View {
        HStack(spacing: 10) {
            if !text.isEmpty {
                Text(text).font(Typeface.chip).foregroundStyle(Palette.dim)
            }
            if let link, let url = URL(string: link), let label, !label.isEmpty {
                Button {
                    openURL(url)
                } label: {
                    Text(label).font(Typeface.chip).foregroundStyle(Palette.orangeLight).underline().lineLimit(1)
                        .truncationMode(.middle)
                }
                .buttonStyle(.plain)
                .accessibilityHint("Opens the theme on GitHub")
            }
        }
    }

    private var makeYourOwn: some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: "info.circle").font(.system(size: 13)).foregroundStyle(Palette.dim).padding(.top, 1)
            VStack(alignment: .leading, spacing: 6) {
                Text(
                    "A .json file, or a folder with gary-theme.json and its stylesheet and pictures, put in the themes folder of Gary's home shows up here as its own entry, to try before you publish it."
                )
                .font(Typeface.small).foregroundStyle(Palette.muted)
                .fixedSize(horizontal: false, vertical: true)
                if let url = URL(string: themeGuide) {
                    Button {
                        openURL(url)
                    } label: {
                        Text("Make your own: the guide on gary-agent.space").font(Typeface.small)
                            .foregroundStyle(Palette.orangeLight).underline()
                    }
                    .buttonStyle(.plain)
                }
            }
        }
        .padding(.top, 10)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("themes-make")
    }

    private func actionButton(
        _ title: String, id: String, main: Bool = false, danger: Bool = false, identifier: String,
        run: @escaping @MainActor () async -> Void
    ) -> some View {
        Button {
            Task { await run() }
        } label: {
            HStack(spacing: 6) {
                if busy == id { ProgressView().controlSize(.mini).tint(main ? ButtonPart.main.foreground : Palette.orange) }
                Text(title)
            }
        }
        .buttonStyle(SmallButtonStyle(main: main, danger: danger))
        .disabled(busy != nil)
        .accessibilityIdentifier(identifier)
    }

    // --- calls ----------------------------------------------------------------------------------

    private func loadMarket() async {
        guard app.canTheme else { return }
        // what this phone kept of the same search paints at once, then Gary's answer
        if market == nil, let kept = try? await app.kept?.themeMarket(query: query, sort: sort) { market = kept }
        guard let client = app.client else { return }
        marketLoading = true
        defer { marketLoading = false }
        do {
            market = try await client.themeMarket(query: query, sort: sort)
            marketProblem = nil
        } catch {
            market = nil
            marketProblem = ThemeProblem.of(error).message
            app.noteFailure(error)
        }
        await runDemo()
    }

    /// Run `action` for theme `id`: its button spins, a failure stays in its card.
    private func act(_ id: String, _ action: @MainActor () async throws -> Void) async {
        busy = id
        installed = nil
        problems[id] = nil
        defer { busy = nil }
        do {
            try await action()
        } catch {
            problems[id] = ThemeProblem.of(error)
        }
    }

    private func use(_ id: String) async {
        await app.dropTried(except: id)
        await act(id) {
            guard let client = app.client else { return }
            app.tookThemes(try await client.useTheme(id))
            app.previewTried = nil
        }
    }

    /// Preview a marketplace theme. One with a background picture is installed first (Gary fetches
    /// its files; the phone never reaches GitHub) and, when it was not installed before, Back
    /// removes it again. GaryKit's marketPreview decides.
    private func preview(_ t: MarketTheme) async {
        guard let theme = t.theme else { return }
        await app.dropTried(except: t.id)
        switch marketPreview(t) {
        case .wear:
            app.previewSha = t.sha
            app.previewTried = nil
            Look.shared.preview(t.id, theme)
        case .wearInstalled:
            let entry = app.themeList?.themes.first(where: { $0.id == t.id })
            app.previewSha = nil
            app.previewTried = nil
            Look.shared.preview(t.id, entry?.usable ?? theme, rev: entry?.rev)
        case .install(let temporary):
            await act(t.id) {
                guard let client = app.client else { return }
                let installed = try await client.installTheme(t.id, sha: t.sha)
                app.forget("/v1/themes")
                await app.refreshThemes()
                let entry = app.themeList?.themes.first(where: { $0.id == installed.id }) ?? installed
                guard let worn = entry.usable else { return }
                app.previewSha = nil
                app.previewTried = temporary ? entry.id : nil
                Look.shared.preview(entry.id, worn, rev: entry.rev)
            }
            await loadMarket()
        }
    }

    private func install(_ id: String, sha: String) async {
        await act(id) {
            guard let client = app.client else { return }
            _ = try await client.installTheme(id, sha: sha)
            app.forget("/v1/themes")
            await app.refreshThemes()
            installed = id
        }
        await loadMarket()
    }

    private func remove(_ id: String) async {
        asking = nil
        await act(id) {
            guard let client = app.client else { return }
            app.tookThemes(try await client.removeTheme(id))
        }
        await loadMarket()
    }

    /// States for the CI screenshots (`-garyDemo`): a preview, a removal asked, an install the
    /// checks refuse. Run once, after the marketplace first answered.
    private func runDemo() async {
        guard !demoDone, let demo = app.launch.demo, demo.hasPrefix("theme-") else { return }
        demoDone = true
        switch demo {
        case "theme-preview":
            if let t = market?.themes.first(where: { !$0.installed }), let theme = t.theme {
                app.previewSha = t.sha
                Look.shared.preview(t.id, theme)
            }
        case "theme-preview-package":
            // a package with a background picture (Blueprint in the fake): the whole app in it
            if let entry = installedThemes.first(where: { !($0.usable?.look.image.isEmpty ?? true) }),
                let theme = entry.usable
            {
                app.previewSha = nil
                app.previewTried = nil
                Look.shared.preview(entry.id, theme, rev: entry.rev)
            }
        case "theme-remove":
            asking = installedThemes.first { $0.source != "builtin" }?.id
        case "theme-install":
            if let t = market?.themes.first(where: { !$0.installed }) { await install(t.id, sha: t.sha) }
        default:
            break
        }
    }
}

/// What went wrong with a theme, in its card: Gary's sentence and the checker's list.
private struct CardProblem: View {
    let problem: ThemeProblem?

    var body: some View {
        if let problem {
            VStack(alignment: .leading, spacing: 4) {
                Text(problem.message).font(Typeface.small)
                ForEach(problem.errors, id: \.self) { line in
                    Text(line).font(Typeface.mono(11.5, relativeTo: .caption)).fixedSize(horizontal: false, vertical: true)
                }
            }
            .foregroundStyle(Palette.error)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(10)
            .background(RoundedRectangle(cornerRadius: Corners.of(10)).fill(Palette.error.opacity(0.08)))
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("theme-error")
        }
    }
}

/// The small buttons of a card: the main one orange, a quiet one with an edge, a red one. They
/// follow the theme's `buttons` (ButtonGround).
struct SmallButtonStyle: ButtonStyle {
    var main = false
    var danger = false

    func makeBody(configuration: Configuration) -> some View {
        let part: ButtonPart = main ? .main : danger ? .danger : .quiet
        return configuration.label
            .font(Typeface.sans(14, .semibold, relativeTo: .callout))
            .foregroundStyle(part.foreground)
            .padding(.horizontal, 13)
            .frame(minHeight: 36)
            .background { ButtonGround(part: part, corner: 9) }
            .opacity(configuration.isPressed ? 0.75 : 1)
    }
}

/// The bar while a theme is previewed: its name, Keep (install it if needed, and use it) and
/// Back. Over every page, so the whole app can be seen in it. It is one of Gary's own cards (the
/// way back): in their ink, on an opaque ground of its own in any theme but his (Look.card).
struct PreviewBar: View {
    @Environment(AppModel.self) private var app
    @State private var busy = false
    @State private var problem: String?

    var body: some View {
        let id = Look.shared.previewing ?? ""
        let ink = Look.shared.card
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 10) {
                Image(systemName: "eye").font(.system(size: 13)).foregroundStyle(ink.paint.orange)
                // a theme is always shown as a theme: its name in quotes, with its id
                Text("Previewing the theme \(Text(quotedThemeName(Look.shared.theme.name)).bold()) (\(printableThemeText(id)))")
                    .font(Typeface.callout).lineLimit(2)
                    .accessibilityIdentifier("previewing-name")
                    .foregroundStyle(ink.paint.text)
                if Look.shared.pictureLoading {
                    ProgressView().controlSize(.mini).tint(ink.paint.orange)
                        .accessibilityLabel("Its picture is on its way")
                }
                Spacer(minLength: 4)
                Button {
                    Task { await keep(id) }
                } label: {
                    HStack(spacing: 6) {
                        if busy { ProgressView().controlSize(.mini).tint(ButtonPart.main.foreground(in: ink.paint)) }
                        Text("Keep")
                    }
                }
                .buttonStyle(CardButtonStyle(paint: ink.paint, part: .main, small: true))
                .disabled(busy)
                .accessibilityIdentifier("theme-keep")
                Button("Back") {
                    Task { await back() }
                }
                    .buttonStyle(CardButtonStyle(paint: ink.paint, small: true))
                    .disabled(busy)
                    .accessibilityIdentifier("theme-back")
            }
            if let problem {
                Text(problem).font(Typeface.small).foregroundStyle(ink.refusal)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 10)
        .garyCardGround(ink, 16, tint: ink.paint.orange, strength: 0.08)
        .padding(.horizontal, 12)
        .padding(.bottom, 6)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("theme-previewing")
    }

    /// Keep: use it when it is installed, else install it from the marketplace first.
    private func keep(_ id: String) async {
        guard let client = app.client, !id.isEmpty else { return }
        busy = true
        problem = nil
        defer { busy = false }
        do {
            // a marketplace theme (not installed, or installed at another commit than the one
            // previewed) is installed at the commit that was seen first
            let installed = app.themeList?.themes.first { $0.id == id }
            if installed == nil || (app.previewSha != nil && installed?.sha != app.previewSha) {
                _ = try await client.installTheme(id, sha: app.previewSha)
                app.forget("/v1/themes")
                await app.refreshThemes()
            }
            app.tookThemes(try await client.useTheme(id))
            app.previewTried = nil
        } catch {
            problem = ThemeProblem.of(error).message
        }
    }

    /// Back: what was worn before, and a theme installed only to be previewed is removed again.
    private func back() async {
        Look.shared.endPreview(app.themeList)
        await app.dropTried()
    }
}
