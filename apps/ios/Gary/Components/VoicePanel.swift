import GaryKit
import SwiftUI
import UIKit

// Voice mode in a chat, as the desktop's components/VoicePanel.tsx and VoiceVisualizer.tsx: it
// takes the composer's place. The visualizer is the hero, with the last thing he said and what
// Gary is saying as captions under it; the transcript stays above, scrollable as always. An
// approval shows here, over the visualizer, and is answered here by hand (never by voice).
//
// Tap the visualizer to stop Gary talking; press and hold it to talk in a noisy room (it sends
// when you let go); End leaves voice mode. The chat stays.

/// A press on the visualizer longer than this is push to talk; shorter is a tap.
private let holdAfter: Duration = .milliseconds(280)

struct VoicePanel: View {
    @Bindable var chat: ChatModel
    @Environment(AppModel.self) private var app
    @Environment(\.dynamicTypeSize) private var typeSize
    @State private var pressing: Task<Void, Never>?
    @State private var holding = false

    private var voice: VoiceModeModel { app.voice }

    /// Which model talks: the voice model and effort of Settings > Voice, else the chat's own
    /// (API 28; an older Gary has no voice model, and the line is not there).
    private var talker: String? {
        guard hasVoiceModel(app.health?.api), let settings = voice.settings ?? app.config?.voice else { return nil }
        return voiceTalker(
            settings, chatModel: chat.currentModel, chatEffort: chat.currentEffort, defaultEffort: chat.defaultEffort)
    }

    /// A subagent works for the voice model (a `delegate` call that has not finished).
    private var helper: String? {
        voice.helperDemo ?? voiceHelperLine(chat.transcript)
    }

    var body: some View {
        let state = voice.state
        let approval = chat.transcript.pendingApprovals.first
        VStack(alignment: .leading, spacing: 10) {
            if let approval, state.failure == nil {
                ApprovalCard(row: approval, reason: approval.approval?.reason ?? "") { row, approved in
                    Task { await chat.answer(row, approved: approved) }
                }
                .accessibilityIdentifier("voice-approval")
            }
            if let failure = state.failure {
                failed(failure)
            } else {
                stage(state, small: approval != nil)
                bar(state)
            }
        }
        .padding(12)
        .garyGlass(20)
        .padding(.horizontal, 10)
        .padding(.bottom, 6)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("voice-panel")
        .sensoryFeedback(trigger: state.phase) { old, new in voiceHaptic(from: old, to: new) }
    }

    /// The visualizer with the captions under it.
    private func stage(_ state: VoiceState, small: Bool) -> some View {
        VStack(spacing: 8) {
            VoiceVisualizerView(kind: voice.kind, phase: state.phase, tap: voice.tap)
                .frame(height: small ? 84 : 168)
                .frame(maxWidth: .infinity)
                .contentShape(Rectangle())
                .gesture(press)
                .accessibilityElement()
                .accessibilityLabel(stageLabel(state))
                .accessibilityAddTraits(.isButton)
                .accessibilityHint(state.phase == .speaking || state.phase == .thinking ? "Stops Gary talking" : "")
                .accessibilityAction { voice.interrupt() }
                .accessibilityAction(named: holding ? "Send what I said" : "Talk now") {
                    // VoiceOver cannot hold: one action starts the recording, the next sends it
                    if holding {
                        holding = false
                        voice.release()
                    } else {
                        holding = true
                        voice.hold()
                    }
                }
                .accessibilityIdentifier("voice-stage")
            VStack(spacing: 4) {
                if !state.heard.isEmpty {
                    Text(state.heard)
                        .font(Typeface.small)
                        .foregroundStyle(Palette.muted)
                        .lineLimit(2)
                        .accessibilityIdentifier("voice-heard")
                }
                if !state.saying.isEmpty {
                    Text(state.saying)
                        .font(Typeface.callout)
                        .foregroundStyle(Palette.text)
                        .lineLimit(typeSize.isAccessibilitySize ? 6 : 3)
                        .accessibilityIdentifier("voice-saying")
                }
            }
            .multilineTextAlignment(.center)
            .frame(maxWidth: .infinity)
            .accessibilityHidden(true)
        }
    }

    /// The state in words, a note when there is one, and End.
    private func bar(_ state: VoiceState) -> some View {
        let layout =
            typeSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 8)) : AnyLayout(HStackLayout(spacing: 8))
        return VStack(alignment: .leading, spacing: 6) {
            layout {
                HStack(spacing: 6) {
                    Circle()
                        .fill(state.phase == .waiting ? Palette.planned : Palette.orange)
                        .frame(width: 7, height: 7)
                    Text(voicePhaseLabel(state))
                        .font(Typeface.chip)
                        .foregroundStyle(Palette.muted)
                }
                .accessibilityElement(children: .combine)
                .accessibilityIdentifier("voice-state")
                Spacer(minLength: 0)
                Button {
                    voice.close()
                } label: {
                    Label("End", systemImage: "xmark")
                        .font(Typeface.sans(14, .semibold, relativeTo: .subheadline))
                }
                .buttonStyle(GaryButtonStyle(kind: .quiet))
                .accessibilityLabel("End voice mode")
                .accessibilityIdentifier("voice-end")
            }
            if let talker {
                Text(talker)
                    .font(Typeface.chip)
                    .foregroundStyle(Palette.dim)
                    .accessibilityLabel("Talking on \(talker)")
                    .accessibilityIdentifier("voice-model")
            }
            if let helper {
                HStack(alignment: .top, spacing: 6) {
                    Image(systemName: "person.2").font(.system(size: 11, weight: .semibold))
                    Text(helper).font(Typeface.small)
                }
                .foregroundStyle(Palette.orangeLight)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityElement(children: .combine)
                .accessibilityIdentifier("voice-helper")
            }
            if let note = noteText(state) {
                Text(note.text)
                    .font(Typeface.small)
                    .foregroundStyle(note.error ? Palette.error : Palette.muted)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("voice-note")
            }
            if let hint = hint(state) {
                Text(hint)
                    .font(Typeface.small)
                    .foregroundStyle(Palette.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    /// A failure he can read, and what he can do about it.
    private func failed(_ failure: VoiceFailure) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .top, spacing: 10) {
                Image(systemName: failure.kind == .paused ? "pause.circle" : "mic.slash")
                    .font(.system(size: 18, weight: .medium))
                    .foregroundStyle(failure.kind == .paused ? Palette.orange : Palette.error)
                Text(failure.message)
                    .font(Typeface.callout)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("voice-failure")
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 8) { failureButtons(failure) }
                VStack(alignment: .leading, spacing: 8) { failureButtons(failure) }
            }
        }
    }

    @ViewBuilder
    private func failureButtons(_ failure: VoiceFailure) -> some View {
        switch failure.kind {
        case .voice:
            Button("Settings > Voice") {
                voice.close()
                app.show(.setting(.voice))
            }
            .buttonStyle(GaryButtonStyle(kind: .orange))
            .accessibilityIdentifier("voice-settings")
        case .micRefused:
            Button("Open Settings") {
                if let url = URL(string: UIApplication.openSettingsURLString) { UIApplication.shared.open(url) }
            }
            .buttonStyle(GaryButtonStyle(kind: .orange))
        default:
            EmptyView()
        }
        Button(failure.kind == .paused ? "Go on" : "Try again") { voice.retry() }
            .buttonStyle(GaryButtonStyle(kind: failure.kind == .paused ? .orange : .quiet))
            .accessibilityIdentifier("voice-retry")
        Button("End voice") { voice.close() }
            .buttonStyle(GaryButtonStyle(kind: .quiet))
            .accessibilityIdentifier("voice-end")
    }

    /// A tap stops Gary; a press held a moment records until it is let go.
    private var press: some Gesture {
        DragGesture(minimumDistance: 0)
            .onChanged { _ in
                guard pressing == nil, !holding else { return }
                pressing = Task { @MainActor in
                    try? await Task.sleep(for: holdAfter)
                    guard !Task.isCancelled else { return }
                    holding = true
                    voice.hold()
                }
            }
            .onEnded { _ in
                let wasHolding = holding
                pressing?.cancel()
                pressing = nil
                holding = false
                if wasHolding {
                    voice.release()
                } else {
                    voice.interrupt()
                }
            }
    }

    private func stageLabel(_ state: VoiceState) -> String {
        var parts = [voicePhaseLabel(state)]
        if !state.heard.isEmpty { parts.append("You said: \(state.heard)") }
        if !state.saying.isEmpty { parts.append("Gary says: \(state.saying)") }
        return parts.joined(separator: ". ")
    }

    private func noteText(_ state: VoiceState) -> (text: String, error: Bool)? {
        // the chat's own problem (his words could not be sent, the connection): the composer
        // that shows it is not on screen
        if let problem = chat.problem { return (problem, true) }
        if chat.link == .lost { return ("The connection to Gary dropped. End voice mode and reload the chat.", true) }
        if let note = state.note {
            return (note.message, note.kind == .speechFailed || note.kind == .hearingFailed)
        }
        if let usage = voice.usage, usage.low { return (usage.leftLine, false) }
        return nil
    }

    private func hint(_ state: VoiceState) -> String? {
        switch state.phase {
        case .speaking, .thinking: "Tap the light to stop him."
        case .listening, .hearing: "Talk when you are ready. Hold the light to talk in a noisy room."
        default: nil
        }
    }
}

/// Haptics where the desktop has none: heard, sent, stopped, and his turn again (an approval
/// already has the chat's own warning).
func voiceHaptic(from old: VoicePhase, to new: VoicePhase) -> SensoryFeedback? {
    if old == .listening && new == .hearing { return .impact(weight: .light) }
    if new == .sending { return .impact(weight: .medium) }
    if new == .failed { return .error }
    if new == .listening && (old == .speaking || old == .thinking) { return .selection }
    return nil
}

/// The canvas every visualizer draws on (GaryKit's VisualizerFrames): 4 pt cells, each a dot that
/// fills 4/5 of its cell, lit through the Bayer 4 x 4 thresholds so a soft edge dithers away, in
/// the theme's colours. About thirty frames a second while voice mode is open; nothing in the
/// background. With Motion reduced the time stands still and only the level moves the picture.
struct VoiceVisualizerView: View {
    let kind: VisualizerKind
    let phase: VoicePhase
    let tap: VoiceSoundTap
    /// A voice that is not there (Settings' preview).
    var pretend = false
    @Environment(\.garyMotion) private var motion
    @Environment(\.scenePhase) private var scenePhase
    @State private var box = VisualizerBox()

    var body: some View {
        // read in body, so a theme change draws again in the new colours
        let paint = Look.shared.paint
        let ramps = voiceToneRamps(paint.rgb)
        let strength = voiceStrength(glow: paint.theme.pixelsGlow)
        let moving = motion
        let shown = phase
        let chosen = kind
        let source = tap
        let frames = box
        let demo = pretend
        TimelineView(.animation(minimumInterval: 1.0 / 30, paused: scenePhase != .active)) { timeline in
            let time = timeline.date.timeIntervalSinceReferenceDate
            Canvas { context, size in
                let cell: CGFloat = 4
                let w = Int(size.width / cell)
                let h = Int(size.height / cell)
                guard w > 0, h > 0,
                    let image = frames.draw(
                        kind: chosen, w: w, h: h, time: time, sound: demo ? voiceDemoSound(at: time) : source.current,
                        phase: shown, moving: moving,
                        ramps: ramps, strength: strength)
                else { return }
                let cw = CGFloat(image.width) * cell
                let ch = CGFloat(image.height) * cell
                let origin = CGPoint(x: (size.width - cw) / 2, y: (size.height - ch) / 2)
                var ctx = context
                ctx.draw(
                    Image(decorative: image, scale: 1).interpolation(.none),
                    in: CGRect(origin: origin, size: CGSize(width: cw, height: ch)))
                // the gaps between the dots: each dot fills 4/5 of its cell
                let gap = max(0.8, cell * 0.2)
                var gaps = Path()
                for x in 1...image.width {
                    gaps.addRect(CGRect(x: origin.x + CGFloat(x) * cell - gap, y: origin.y, width: gap, height: ch))
                }
                for y in 1...image.height {
                    gaps.addRect(CGRect(x: origin.x, y: origin.y + CGFloat(y) * cell - gap, width: cw, height: gap))
                }
                ctx.blendMode = .destinationOut
                ctx.fill(gaps, with: .color(.black))
            }
        }
        .accessibilityHidden(true)
    }
}

/// The frames of one visualizer view, kept between redraws.
final class VisualizerBox: @unchecked Sendable {
    private let lock = NSLock()
    private var frames = VisualizerFrames(kind: .ember)
    private var last: Double?

    /// The next frame as a picture, one pixel a cell.
    func draw(
        kind: VisualizerKind, w: Int, h: Int, time: Double, sound: VoiceSound, phase: VoicePhase, moving: Bool,
        ramps: [[RGB]], strength: Double
    ) -> CGImage? {
        lock.withLock {
            frames.choose(kind)
            let dt = last.map { min(0.25, max(0, time - $0)) } ?? 0
            last = time
            frames.frame(
                w: w, h: h, dt: dt, sound: sound, phase: phase, moving: moving, ramps: ramps, strength: strength)
            return voicePicture(frames.pixels, w: frames.field.w, h: frames.field.h)
        }
    }
}

/// RGBA bytes (premultiplied) as a picture.
func voicePicture(_ pixels: [UInt8], w: Int, h: Int) -> CGImage? {
    guard w > 0, h > 0, pixels.count == w * h * 4,
        let provider = CGDataProvider(data: Data(pixels) as CFData),
        let space = CGColorSpace(name: CGColorSpace.sRGB)
    else { return nil }
    return CGImage(
        width: w, height: h, bitsPerComponent: 8, bitsPerPixel: 32, bytesPerRow: w * 4, space: space,
        bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.premultipliedLast.rawValue), provider: provider,
        decode: nil, shouldInterpolate: false, intent: .defaultIntent)
}

/// The way into voice mode: a small round button with a waveform, beside the mic in the composer
/// row of every chat and on Home, whatever the composer holds (a draft, files, a dictation, a
/// turn). It is never left out. When voice mode cannot start it is drawn dimmed, and a tap says
/// why in one line. The orange ring sets it apart from the mic, which types what you say into
/// the message.
struct TalkButton: View {
    var identifier = "talk"
    let state: TalkState
    let action: () -> Void

    var body: some View {
        let dimmed = talkDimmed(state)
        Button(action: action) {
            Image(systemName: "waveform")
                .font(.system(size: 13, weight: .semibold))
                .foregroundStyle(dimmed ? Palette.muted : Palette.orangeLight)
                .frame(width: 30, height: 30)
                .background(Circle().fill(dimmed ? Palette.hi.opacity(0.06) : Palette.orange.opacity(0.16)))
                .overlay(
                    Circle().strokeBorder(dimmed ? Palette.line2 : Palette.orange.opacity(0.55), lineWidth: 1)
                )
                .frame(width: 34, height: 38)
                .opacity(dimmed ? 0.6 : 1)
        }
        .accessibilityLabel("Talk with Gary")
        .accessibilityValue(talkCaption(state) ?? "")
        .accessibilityHint(talkWhy(state) ?? "Voice mode: you talk, and Gary answers out loud")
        .accessibilityIdentifier(identifier)
    }
}

/// Why voice mode did not open, in one line, with the way to Settings > Voice (a feature that is
/// off says so; it does not hide).
struct VoiceBlockedNote: View {
    let text: String
    /// The line points to Settings > Voice (a line such as "needs a newer Gary" has no link there).
    var showsSettings = true
    let settings: () -> Void
    let dismiss: () -> Void

    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: "waveform").font(.system(size: 12, weight: .semibold))
                .foregroundStyle(Palette.orange)
            VStack(alignment: .leading, spacing: 6) {
                Text(text)
                    .font(Typeface.small)
                    .fixedSize(horizontal: false, vertical: true)
                if showsSettings {
                    Button("Settings > Voice", action: settings)
                        .font(Typeface.sans(13, .semibold, relativeTo: .footnote))
                        .foregroundStyle(Palette.orange)
                        .accessibilityIdentifier("voice-blocked-settings")
                }
            }
            Spacer(minLength: 0)
            Button(action: dismiss) {
                Image(systemName: "xmark").font(.system(size: 10, weight: .bold))
            }
            .accessibilityLabel("Close")
        }
        .foregroundStyle(Palette.text)
        .padding(8)
        .background(RoundedRectangle(cornerRadius: Corners.of(9)).fill(Palette.orange.opacity(0.1)))
        // a container: without this its identifier replaces the Settings button's own
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("voice-blocked")
    }
}
