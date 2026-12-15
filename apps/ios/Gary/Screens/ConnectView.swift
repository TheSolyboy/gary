import GaryKit
import SwiftUI
import UIKit

/// Where the app learns which Gary to talk to: type the address and token, or scan or paste the
/// pairing code the desktop app shows (Settings > Connection > Show pairing code). What is typed is
/// the person's own act; a scanned code or a pasted link may be anyone's, so it is only offered:
/// the app asks first, naming the address (PairingPrompt).
struct ConnectView: View {
    @Environment(AppModel.self) private var model
    @State private var address = ""
    @State private var token = ""
    @State private var showToken = false
    @State private var checking = false
    @State private var problem: String?
    @State private var scanning = false
    @State private var connected = 0
    @FocusState private var focus: Field?

    enum Field {
        case address, token
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                HStack(alignment: .bottom, spacing: 14) {
                    QuiffView(state: checking || model.pairingChecking ? .thinking : (problem == nil ? .idle : .error), scale: 3)
                    VStack(alignment: .leading, spacing: 4) {
                        Text("Gary")
                            .font(Typeface.sans(34, .regular, relativeTo: .largeTitle))
                            .tracking(-0.8)
                        Text("Connect this iPhone to your gary serve.")
                            .font(Typeface.small)
                            .foregroundStyle(Palette.muted)
                    }
                }
                .padding(.top, 40)
                .overlay(alignment: .topTrailing) {
                    if model.client != nil {
                        Button("Back") { model.phase = .ready }
                            .font(Typeface.sans(15, .medium, relativeTo: .body))
                            .padding(.top, 8)
                    }
                }

                VStack(alignment: .leading, spacing: 14) {
                    field("Address") {
                        TextField("https://gary.example.com", text: $address)
                            .textContentType(.URL)
                            .keyboardType(.URL)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .focused($focus, equals: .address)
                            .submitLabel(.next)
                            .onSubmit { focus = .token }
                            .accessibilityIdentifier("connect.address")
                    }
                    field("Token") {
                        HStack {
                            Group {
                                if showToken {
                                    TextField("serve token", text: $token)
                                } else {
                                    SecureField("serve token", text: $token)
                                }
                            }
                            .font(Typeface.mono(15, relativeTo: .body))
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .focused($focus, equals: .token)
                            .submitLabel(.go)
                            .onSubmit { Task { await connect() } }
                            .accessibilityIdentifier("connect.token")
                            Button {
                                showToken.toggle()
                            } label: {
                                Image(systemName: showToken ? "eye.slash" : "eye")
                                    .foregroundStyle(Palette.muted)
                            }
                            .accessibilityLabel(showToken ? "Hide token" : "Show token")
                        }
                    }
                    if let problem {
                        Label(problem, systemImage: "exclamationmark.triangle")
                            .font(Typeface.small)
                            .foregroundStyle(Palette.error)
                            .accessibilityIdentifier("connect.problem")
                    }
                    Button {
                        Task { await connect() }
                    } label: {
                        HStack {
                            if checking || model.pairingChecking { ProgressView().tint(Palette.onButton) }
                            Text(checking || model.pairingChecking ? "Checking" : "Connect")
                        }
                        .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(GaryButtonStyle(kind: .orange))
                    .disabled(checking || model.pairingChecking || address.trimmingCharacters(in: .whitespaces).isEmpty)
                    .accessibilityIdentifier("connect.go")
                }
                .padding(18)
                .garyGlass(16)

                VStack(alignment: .leading, spacing: 12) {
                    SectionLabel(text: "Or pair with the desktop app")
                    Text("On the PC, open Gary, then Settings, Connection, Show pairing code. Scan it here, or with the Camera app.")
                        .font(Typeface.small)
                        .foregroundStyle(Palette.muted)
                        .fixedSize(horizontal: false, vertical: true)
                    HStack(spacing: 10) {
                        Button {
                            scanning = true
                        } label: {
                            Label("Scan code", systemImage: "qrcode.viewfinder").frame(maxWidth: .infinity)
                        }
                        .buttonStyle(GaryButtonStyle(kind: .quiet))
                        .accessibilityIdentifier("connect.scan")
                        Button {
                            pasteLink()
                        } label: {
                            Label("Paste link", systemImage: "doc.on.clipboard").frame(maxWidth: .infinity)
                        }
                        .buttonStyle(GaryButtonStyle(kind: .quiet))
                    }
                }
                .padding(18)
                .garyGlass(16)
            }
            .padding(.horizontal, 18)
            .padding(.bottom, 30)
        }
        .scrollDismissesKeyboard(.interactively)
        .garyScreen(covered: scanning, guarded: true)
        .sensoryFeedback(.success, trigger: connected)
        .sensoryFeedback(.error, trigger: problem) { _, new in new != nil }
        .sheet(isPresented: $scanning) {
            ScannerSheet { text in
                scanning = false
                if let connection = parsePairing(text), model.offerPairing(connection, from: .scan) {
                    problem = nil
                } else {
                    problem = "That code is not a Gary pairing code."
                }
            }
        }
        .onAppear {
            if let current = model.connection ?? model.launch.connection {
                fill(current)
            }
            problem = model.connectProblem
        }
        // an agreed pairing that did not work says why here
        .onChange(of: model.connectProblem) { _, why in problem = why }
    }

    private func field<Content: View>(_ title: String, @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title).font(Typeface.label).foregroundStyle(Palette.dim)
            content()
                .font(Typeface.body)
                .padding(.horizontal, 12)
                .padding(.vertical, 11)
                .background(RoundedRectangle(cornerRadius: Corners.of(10)).fill(Palette.lo.opacity(0.25)))
                .overlay(RoundedRectangle(cornerRadius: Corners.of(10)).strokeBorder(Palette.line2, lineWidth: 1))
        }
    }

    private func fill(_ connection: Connection) {
        address = connection.url
        token = connection.token
        problem = nil
    }

    private func pasteLink() {
        guard let text = UIPasteboard.general.string, let connection = parsePairing(text),
            model.offerPairing(connection, from: .paste)
        else {
            problem = "The clipboard has no Gary pairing link."
            return
        }
        problem = nil
    }

    private func connect() async {
        guard !checking else { return }
        focus = nil
        checking = true
        problem = nil
        defer { checking = false }
        do {
            try await model.connect(Connection(url: address, token: token))
            connected += 1
        } catch let error as ApiError {
            problem = message(error)
        } catch {
            problem = error.localizedDescription
        }
    }

    private func message(_ error: ApiError) -> String {
        switch error.kind {
        case .down: return "\(error.message) Is gary serve running, and is the address right?"
        case .unauthorized: return "The token is wrong. Copy it again from the PC, or scan the pairing code."
        default: return error.message
        }
    }
}
