import GaryKit
import SwiftUI

/// Settings > Providers: sign in to the Grok subscription, switch it on and off, sign out.
struct GrokPlanSection: View {
    @Environment(AppModel.self) private var app
    @Environment(\.openURL) private var openURL
    @State private var state: GrokState?
    @State private var problem: String?
    @State private var busy = false

    var body: some View {
        Section {
            if let state {
                if state.signedIn {
                    SettingToggle(
                        title: "Use your Grok plan", hint: state.hint, on: state.enabled,
                        disabled: busy || app.savingConfig || state.signingIn
                    ) { value in
                        act { _ in
                            await app.changeConfig(["grok_subscription": .bool(value)])
                            return nil
                        }
                    }
                    .accessibilityIdentifier("grok-switch")
                } else {
                    Text(state.hint).font(Typeface.small).foregroundStyle(Palette.muted)
                }
                if !state.installed {
                    Text(state.install).font(Typeface.mono(12, relativeTo: .footnote)).textSelection(.enabled)
                }
                if state.signingIn {
                    waiting(state)
                } else {
                    HStack {
                        if state.installed {
                            Button(state.signedIn ? "Sign in again" : "Sign in") {
                                act { try await $0.grokSignIn() }
                            }
                            .buttonStyle(GaryButtonStyle(kind: state.signedIn ? .quiet : .orange))
                            .accessibilityIdentifier("grok-sign-in")
                        }
                        if state.signedIn {
                            Button("Sign out") { act { try await $0.grokSignOut() } }
                                .buttonStyle(GaryButtonStyle(kind: .quiet))
                        }
                    }
                    .disabled(busy)
                }
                if !app.grokPlan.isEmpty {
                    PlanCard(windows: app.grokPlan, title: "Grok plan")
                        .listRowInsets(EdgeInsets(top: 6, leading: 0, bottom: 6, trailing: 0))
                        .listRowBackground(Color.clear)
                }
            }
            if let text = problem ?? (state?.signingIn == true ? nil : state?.login.error) {
                Text(text).font(Typeface.small).foregroundStyle(Palette.error)
            }
        } header: {
            Text("Grok plan")
        }
        .listRowBackground(Palette.hi.opacity(0.05))
        .task { await follow() }
    }

    private func waiting(_ state: GrokState) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            if let link = state.link {
                Text("Open xAI's page, sign in with the account that has the plan, and check that it shows this code.")
                    .font(Typeface.small)
                Text(state.login.code ?? "").font(Typeface.mono(18, relativeTo: .title3))
                HStack {
                    Button("Open xAI") { openURL(link) }
                        .buttonStyle(GaryButtonStyle(kind: .orange))
                    cancel
                }
            } else {
                Text("Asking xAI for a code.").font(Typeface.small)
                cancel
            }
        }
        .padding(.vertical, 4)
    }

    private var cancel: some View {
        Button("Cancel") { act { try await $0.grokStop() } }
            .buttonStyle(GaryButtonStyle(kind: .quiet))
    }

    /// Read it now, and every two seconds while the owner is at x.ai with the code.
    private func follow() async {
        await read()
        while !Task.isCancelled {
            try? await Task.sleep(for: .seconds(2))
            if state?.signingIn == true { await read() }
        }
    }

    private func read() async {
        guard let client = app.client else { return }
        do {
            await take(try await client.grok())
        } catch {
            // one lost answer while waiting is no news: the next one tells
            if state == nil { problem = words(error) }
        }
    }

    private func take(_ next: GrokState) async {
        let ready = state.map { $0.signedIn && $0.enabled }
        state = next
        if let ready, ready != (next.signedIn && next.enabled) {
            await app.loadModels(force: true)  // the models to pick from are others now
        }
    }

    /// Do one thing and show how it stands after it.
    private func act(_ work: @escaping @MainActor (GaryClient) async throws -> GrokState?) {
        guard let client = app.client, !busy else { return }
        busy = true
        problem = nil
        Task {
            defer { busy = false }
            do {
                if let next = try await work(client) {
                    await take(next)
                } else {
                    await take(try await client.grok())
                    problem = app.configProblem
                }
            } catch {
                problem = words(error)
            }
        }
    }

    private func words(_ error: any Error) -> String {
        (error as? ApiError)?.message ?? error.localizedDescription
    }
}
