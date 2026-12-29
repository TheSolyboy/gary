import GaryKit
import SwiftUI

/// Jobs (from the side bar, pushed over the chat): what runs on a schedule, when it runs next,
/// how the last run went; add, edit or delete one, run it now, pause or resume it, and open a
/// run's session. The same as the desktop's Jobs.
struct JobsView: View {
    @Environment(AppModel.self) private var app
    @State private var jobs: [Job] = []
    @State private var problem: String?
    @State private var loaded = false
    @State private var adding = false
    /// The mark of each job's chat, by the job's id: a result not seen yet is green (or red).
    @State private var marks: [String: ChatMark] = [:]
    /// A Run now or Resume that asks first.
    @State private var asking: JobAsk?
    /// Chats of deleted jobs that are in no other list (API 46).
    @State private var left = 0

    var body: some View {
        List {
            if let problem {
                NoteRow(icon: "exclamationmark.triangle", text: problem, error: true)
                    .listRowBackground(Color.clear)
            }
            ForEach(jobs) { job in
                NavigationLink(value: job.id) {
                    JobRow(job: job, mark: marks[job.id] ?? .quiet)
                }
                .listRowBackground(Color.clear)
                .listRowSeparator(.hidden)
                .listRowInsets(EdgeInsets(top: 4, leading: 14, bottom: 4, trailing: 14))
                .swipeActions(edge: .trailing) {
                    Button {
                        if JobAsk.needed(job, run: false) {
                            asking = JobAsk(job: job, run: false)
                        } else {
                            Task { await toggle(job) }
                        }
                    } label: {
                        Label(job.enabled ? "Pause" : "Resume", systemImage: job.enabled ? "pause" : "play")
                    }
                    .tint(job.enabled ? Palette.planned : Palette.ok)
                }
                .swipeActions(edge: .leading) {
                    Button {
                        if JobAsk.needed(job, run: true) {
                            asking = JobAsk(job: job, run: true)
                        } else {
                            Task { await run(job) }
                        }
                    } label: {
                        Label("Run now", systemImage: "bolt")
                    }
                    .tint(Palette.orange)
                }
            }
            if loaded && jobs.isEmpty && problem == nil {
                VStack(alignment: .leading, spacing: 10) {
                    Text("No jobs yet.").font(Typeface.headline)
                    Text("A job is a prompt Gary runs on a schedule, such as a morning report or a nightly check of the server.")
                        .font(Typeface.small)
                        .foregroundStyle(Palette.muted)
                    Button("New job") { adding = true }
                        .buttonStyle(GaryButtonStyle(kind: .orange))
                }
                .listRowBackground(Color.clear)
            }
            if left > 0 { LeftJobChatsLink(count: left) }
        }
        .listStyle(.plain)
        .refreshable { await load() }
        .task { await load() }
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button {
                    adding = true
                } label: {
                    Image(systemName: "plus")
                }
                .accessibilityLabel("New job")
                .accessibilityIdentifier("job-add")
            }
        }
        .sheet(isPresented: $adding) {
            JobForm(job: nil) { made in
                jobs.append(made)
                app.forget("/v1/jobs")
            }
        }
        .navigationTitle("Jobs")
        .navigationDestination(for: String.self) { id in
            JobDetail(id: id, jobs: $jobs)
        }
        .garyScreen(covered: adding)
        .confirmationDialog(
            asking?.title ?? "", isPresented: Binding(get: { asking != nil }, set: { if !$0 { asking = nil } }),
            titleVisibility: .visible, presenting: asking
        ) { ask in
            Button(ask.run ? "Run now" : "Resume") {
                asking = nil
                Task {
                    if ask.run { await run(ask.job) } else { await toggle(ask.job) }
                }
            }
        } message: { _ in
            Text(JobAsk.message)
        }
    }

    private func load() async {
        // the jobs as they were last time first, then fresh ones
        if !loaded, let kept = try? await app.kept?.jobs() {
            jobs = kept
            loaded = true
        }
        guard let client = app.client else { return }
        do {
            jobs = try await client.jobs()
            problem = nil
        } catch {
            if jobs.isEmpty { problem = (error as? ApiError)?.message ?? error.localizedDescription }
            app.noteFailure(error)
        }
        loaded = true
        if (app.health?.api ?? 1) >= jobChatsAPI { left = (try? await client.jobChats(limit: 1))?.total ?? left }
        if let chats = try? await client.sessions(limit: 60) {
            marks = Dictionary(
                chats.compactMap { chat in chat.job.map { ($0, chatMark(chat)) } }, uniquingKeysWith: { first, _ in first })
        }
    }

    private func toggle(_ job: Job) async {
        guard let client = app.client else { return }
        do {
            let changed = try await client.setJobEnabled(job.id, enabled: !job.enabled)
            if let index = jobs.firstIndex(where: { $0.id == job.id }) { jobs[index] = changed }
        } catch {
            problem = (error as? ApiError)?.message ?? error.localizedDescription
        }
    }

    private func run(_ job: Job) async {
        guard let client = app.client else { return }
        do {
            try await client.runJob(job.id)
            problem = nil
        } catch {
            problem = (error as? ApiError)?.message ?? error.localizedDescription
        }
    }
}

/// A Run now or Resume that asks first, in a dialog iOS draws: the job runs a script outside the
/// sandbox, and a theme's picture lies under the app (Look.asksFirst; docs/themes.md, "What
/// protects each risky control").
struct JobAsk {
    let job: Job
    /// Run now; else Resume.
    let run: Bool

    var title: String {
        run ? "Run \(job.name) outside the sandbox now?" : "Resume \(job.name) outside the sandbox?"
    }

    static let message = "Its script runs on this computer with nothing around it to stop what it does."

    /// Whether this tap asks first: Run now, or Resume of a paused job, of a job that runs
    /// unsandboxed, while a theme's picture is worn. Pause never asks.
    static func needed(_ job: Job, run: Bool) -> Bool {
        job.runsUnsandboxed && (run || !job.enabled) && Look.shared.asksFirst
    }
}

struct JobRow: View {
    let job: Job
    /// The state of its chat (only what is not seen yet is drawn: a run has its own chip).
    var mark: ChatMark = .quiet

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                if mark.unseen { StateMark(mark: mark) }
                Text(job.name).font(Typeface.sans(15, .semibold, relativeTo: .body)).lineLimit(1)
                Spacer()
                if !job.enabled {
                    Chip(text: "paused")
                } else if let next = job.nextRunAt {
                    Chip(text: until(next), tone: .planned)
                }
            }
            HStack(spacing: 8) {
                Text(job.schedule).font(Typeface.mono(12, relativeTo: .footnote)).foregroundStyle(Palette.dim)
                if let run = job.lastRun {
                    RunStatus(run: run)
                    Text(ago(run.startedAt)).font(Typeface.chip).foregroundStyle(Palette.dim)
                }
            }
            if job.deliver != nil {
                Text("to \(deliveryShort(job.deliver, to: job.deliverTo))")
                    .font(Typeface.chip)
                    .foregroundStyle(Palette.dim)
                    .lineLimit(1)
                    .accessibilityLabel("Results go to \(deliveryText(job.deliver, to: job.deliverTo))")
            }
            if let line = job.lastRun?.firstLine, !line.isEmpty {
                Text(line)
                    .font(Typeface.small)
                    .foregroundStyle(job.lastRun?.error != nil ? Palette.error : Palette.muted)
                    .lineLimit(2)
            }
        }
        .padding(12)
        .garyCard(14)
        .opacity(job.enabled ? 1 : 0.7)
        .accessibilityValue(mark.unseen ? mark.label ?? "" : "")
    }
}

struct RunStatus: View {
    let run: JobRun

    var body: some View {
        switch run.status {
        case "ok", "done", "success": Chip(text: "ok", tone: .ok)
        case "running": Chip(text: "running", tone: .running)
        default: Chip(text: run.status.isEmpty ? "failed" : run.status, tone: .error)
        }
    }
}

struct JobDetail: View {
    let id: String
    @Binding var jobs: [Job]
    @Environment(AppModel.self) private var app
    @State private var runs: [JobRun] = []
    @State private var problem: String?
    @State private var started = 0
    @State private var editing = false
    @State private var deleting = false
    /// A Run now or Resume that asks first.
    @State private var asking: JobAsk?
    @Environment(\.dismiss) private var dismiss

    private var job: Job? { jobs.first { $0.id == id } }

    var body: some View {
        ScrollView {
            if let job {
                VStack(alignment: .leading, spacing: 18) {
                    VStack(alignment: .leading, spacing: 8) {
                        Text(describeCron(job.schedule)).font(Typeface.headline)
                        HStack {
                            Chip(text: job.schedule, tone: .planned)
                            if let next = job.nextRunAt, job.enabled { Chip(text: "next \(until(next))") }
                            if !job.enabled { Chip(text: "paused") }
                            if job.runsUnsandboxed { Chip(text: "no sandbox", tone: .error) }
                        }
                        if let model = job.model { Text(modelLabel(model)).font(Typeface.chip).foregroundStyle(Palette.dim) }
                        if !job.cwd.isEmpty { Text(job.cwd).font(Typeface.chip).foregroundStyle(Palette.dim) }
                        if let deliver = job.deliver {
                            Text("Results go to \(deliveryText(deliver, to: job.deliverTo))").font(Typeface.chip).foregroundStyle(Palette.dim)
                                .accessibilityIdentifier("job-delivery")
                        }
                        if !job.onlyIf.isEmpty {
                            Text("Tells only if \(job.onlyIf)").font(Typeface.chip).foregroundStyle(Palette.dim)
                                .accessibilityIdentifier("job-only-if")
                        }
                        Text(job.prompt).font(Typeface.callout).textSelection(.enabled)
                    }
                    .padding(16)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .garyGlass(16)

                    HStack(spacing: 10) {
                        Button {
                            if JobAsk.needed(job, run: true) {
                                asking = JobAsk(job: job, run: true)
                            } else {
                                Task { await runNow() }
                            }
                        } label: {
                            Label("Run now", systemImage: "bolt.fill").frame(maxWidth: .infinity)
                        }
                        .buttonStyle(GaryButtonStyle(kind: .orange))
                        Button {
                            if JobAsk.needed(job, run: false) {
                                asking = JobAsk(job: job, run: false)
                            } else {
                                Task { await toggle() }
                            }
                        } label: {
                            Label(job.enabled ? "Pause" : "Resume", systemImage: job.enabled ? "pause" : "play")
                                .frame(maxWidth: .infinity)
                        }
                        .buttonStyle(GaryButtonStyle(kind: .quiet))
                    }

                    if let problem {
                        NoteRow(icon: "exclamationmark.triangle", text: problem, error: true)
                    }

                    SectionLabel(text: "Runs")
                    if runs.isEmpty {
                        Text("No runs yet.").font(Typeface.small).foregroundStyle(Palette.muted)
                    }
                    ForEach(runs) { run in
                        Button {
                            if let session = run.sessionID { app.open(session: session) }
                        } label: {
                            VStack(alignment: .leading, spacing: 6) {
                                HStack {
                                    RunStatus(run: run)
                                    Text(ago(run.startedAt)).font(Typeface.chip).foregroundStyle(Palette.dim)
                                    if let finished = run.finishedAt {
                                        Text(duration(finished - run.startedAt)).font(Typeface.chip).foregroundStyle(Palette.dim)
                                    }
                                    Spacer()
                                    if run.sessionID != nil {
                                        Image(systemName: "chevron.right").font(.system(size: 11)).foregroundStyle(Palette.dim)
                                    }
                                }
                                if !run.firstLine.isEmpty {
                                    Text(run.firstLine).font(Typeface.small).foregroundStyle(Palette.muted).lineLimit(3)
                                }
                                if run.delivered, !run.note.isEmpty {
                                    Text("It was \(run.note).").font(Typeface.chip).foregroundStyle(Palette.dim)
                                }
                            }
                            .padding(12)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .garyCard(13)
                        }
                        .buttonStyle(.plain)
                        .disabled(run.sessionID == nil)
                    }
                }
                .padding(16)
            }
        }
        .garyScreen(covered: editing)
        .navigationTitle(job?.name ?? "Job")
        .navigationBarTitleDisplayMode(.inline)
        .sensoryFeedback(.success, trigger: started)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Menu {
                    Button { editing = true } label: { Label("Edit", systemImage: "pencil") }
                    Button(role: .destructive) { deleting = true } label: { Label("Delete", systemImage: "trash") }
                } label: {
                    Image(systemName: "ellipsis.circle")
                }
                .accessibilityLabel("Edit or delete")
                .accessibilityIdentifier("job-menu")
            }
        }
        .sheet(isPresented: $editing) {
            if let job {
                JobForm(job: job) { changed in
                    if let index = jobs.firstIndex(where: { $0.id == id }) { jobs[index] = changed }
                    app.forget("/v1/jobs")
                }
            }
        }
        .confirmationDialog("Delete \(job?.name ?? "this job")?", isPresented: $deleting, titleVisibility: .visible) {
            if let chats = job?.chats, chats > 0 {
                Button("Delete with \(jobChatCount(chats))", role: .destructive) { Task { await remove(chats: true) } }
                Button("Delete, keep the chats") { Task { await remove() } }
            } else {
                Button("Delete", role: .destructive) { Task { await remove() } }
            }
        } message: {
            Text(jobDeleteSays(job?.chats))
        }
        .confirmationDialog(
            asking?.title ?? "", isPresented: Binding(get: { asking != nil }, set: { if !$0 { asking = nil } }),
            titleVisibility: .visible, presenting: asking
        ) { ask in
            Button(ask.run ? "Run now" : "Resume") {
                asking = nil
                Task {
                    if ask.run { await runNow() } else { await toggle() }
                }
            }
        } message: { _ in
            Text(JobAsk.message)
        }
        .task { await loadRuns() }
        .refreshable { await loadRuns() }
    }

    private func loadRuns() async {
        guard let client = app.client else { return }
        runs = (try? await client.jobRuns(id)) ?? runs
    }

    private func runNow() async {
        guard let client = app.client else { return }
        do {
            try await client.runJob(id)
            started += 1
            problem = nil
            try? await Task.sleep(for: .seconds(1))
            await loadRuns()
        } catch {
            problem = (error as? ApiError)?.message ?? error.localizedDescription
        }
    }

    private func remove(chats: Bool = false) async {
        guard let client = app.client else { return }
        do {
            try await client.deleteJob(id, chats: chats)
            app.forget("/v1/jobs")
            jobs.removeAll { $0.id == id }
            dismiss()
        } catch {
            problem = (error as? ApiError)?.message ?? error.localizedDescription
        }
    }

    private func toggle() async {
        guard let client = app.client, let job else { return }
        do {
            let changed = try await client.setJobEnabled(id, enabled: !job.enabled)
            if let index = jobs.firstIndex(where: { $0.id == id }) { jobs[index] = changed }
        } catch {
            problem = (error as? ApiError)?.message ?? error.localizedDescription
        }
    }
}

/// Add or edit a job: name, schedule (cron, with a few to start from), what Gary should do, the
/// model (or the default), where its shell starts and where it sends its answer (API 44). gary serve
/// checks the schedule.
struct JobForm: View {
    let job: Job?
    let done: (Job) -> Void
    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss
    @State private var name = ""
    @State private var schedule = "0 7 * * *"
    @State private var prompt = ""
    @State private var model: String?
    @State private var cwd = ""
    @State private var place = "inbox"
    @State private var onlyIf = ""
    @State private var targets = JobTargets()
    @State private var saving = false
    @State private var problem: String?

    private var choosesPlace: Bool { (app.health?.api ?? 1) >= jobSessionsAPI }

    private var placeHint: String {
        if place.hasPrefix("main:") { return "The orchestrator gets it as a note and decides whether to tell you." }
        if place.hasPrefix("session:") { return "The agent there gets it and can act on it, after what it is doing now." }
        return place == "silent" ? "Only a run that fails goes to the Inbox." : "Its own chat, in the Inbox."
    }

    private var valid: Bool {
        !name.trimmingCharacters(in: .whitespaces).isEmpty && !prompt.trimmingCharacters(in: .whitespaces).isEmpty
            && looksLikeCron(schedule)
    }

    var body: some View {
        NavigationStack {
            Form {
                if let problem {
                    NoteRow(icon: "exclamationmark.triangle", text: problem, error: true)
                        .listRowBackground(Palette.error.opacity(0.08))
                }
                Section("Name") {
                    TextField("Morning report", text: $name)
                        .font(Typeface.callout)
                        .accessibilityIdentifier("job-name")
                }
                .listRowBackground(Palette.hi.opacity(0.05))
                Section {
                    TextField("0 7 * * *", text: $schedule)
                        .font(Typeface.mono(15, relativeTo: .body))
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .accessibilityIdentifier("job-schedule")
                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(spacing: 8) {
                            ForEach(cronPresets.indices, id: \.self) { index in
                                let preset = cronPresets[index]
                                Button(preset.label) { schedule = preset.cron }
                                    .font(Typeface.small)
                                    .padding(.horizontal, 10)
                                    .padding(.vertical, 6)
                                    .background(Capsule().fill(schedule == preset.cron ? Palette.orange.opacity(0.25) : Palette.hi.opacity(0.06)))
                                    .buttonStyle(.plain)
                            }
                        }
                    }
                } header: {
                    Text("Schedule")
                } footer: {
                    Text(looksLikeCron(schedule) ? describeCron(schedule) : "Five cron fields: minute hour day month weekday.")
                }
                .listRowBackground(Palette.hi.opacity(0.05))
                Section("What Gary should do each time") {
                    TextEditor(text: $prompt)
                        .font(Typeface.callout)
                        .frame(minHeight: 120)
                        .scrollContentBackground(.hidden)
                        .accessibilityIdentifier("job-prompt")
                }
                .listRowBackground(Palette.hi.opacity(0.05))
                if choosesPlace {
                    Section {
                        ChoiceLink(
                            title: "Send the answer to",
                            choices: jobPlaceChoices(targets, now: job?.deliver, to: job?.deliverTo)
                                .map { Choice(value: $0.value, label: $0.label) },
                            selection: place
                        ) { place = $0 }
                        .accessibilityIdentifier("job-place")
                    } footer: {
                        Text(placeHint)
                    }
                    .listRowBackground(Palette.hi.opacity(0.05))
                    if job?.kind != "script" {
                        Section {
                            TextField("the pull request has new comments", text: $onlyIf, axis: .vertical)
                                .font(Typeface.callout)
                                .accessibilityIdentifier("job-only-if-field")
                        } header: {
                            Text("Tell only if")
                        } footer: {
                            Text("Empty: every time. A run that fails is always told.")
                        }
                        .listRowBackground(Palette.hi.opacity(0.05))
                    }
                }
                Section {
                    ModelChoice(title: "Model", selection: model, allowDefault: "The default") { model = $0 }
                    TextField("Gary's home", text: $cwd)
                        .font(Typeface.mono(14, relativeTo: .body))
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                } header: {
                    Text("Runs with")
                } footer: {
                    Text("The folder is where the job's shell starts.")
                }
                .listRowBackground(Palette.hi.opacity(0.05))
            }
            .scrollContentBackground(.hidden)
            .scrollDismissesKeyboard(.interactively)
            .garyScreen()
            .navigationTitle(job == nil ? "New job" : "Edit job")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button(job == nil ? "Add" : "Save") { Task { await save() } }
                        .disabled(!valid || saving)
                        .accessibilityIdentifier("job-save")
                }
            }
        }
        .task { await app.loadModels() }
        .task {
            guard choosesPlace, let client = app.client else { return }
            targets = (try? await client.jobTargets()) ?? targets
        }
        .onAppear {
            guard let job, name.isEmpty else { return }  // not again when the list of places closes
            place = jobPlaceValue(job.deliver, to: job.deliverTo)
            onlyIf = job.onlyIf
            name = job.name
            schedule = job.schedule
            prompt = job.prompt
            model = job.model
            cwd = job.cwd
        }
    }

    private func save() async {
        guard let client = app.client else { return }
        saving = true
        defer { saving = false }
        let fields = (
            name: name.trimmingCharacters(in: .whitespaces), schedule: schedule.trimmingCharacters(in: .whitespaces),
            prompt: prompt.trimmingCharacters(in: .whitespacesAndNewlines), cwd: cwd.trimmingCharacters(in: .whitespaces))
        let to = choosesPlace ? jobPlaceFields(place, onlyIf: onlyIf) : [:]
        do {
            let saved: Job
            if let job {
                saved = try await client.updateJob(
                    job.id, name: fields.name, schedule: fields.schedule, prompt: fields.prompt, model: model, cwd: fields.cwd,
                    place: to)
            } else {
                saved = try await client.createJob(
                    name: fields.name, schedule: fields.schedule, prompt: fields.prompt, model: model, cwd: fields.cwd,
                    place: to)
            }
            done(saved)
            dismiss()
        } catch {
            problem = (error as? ApiError)?.message ?? error.localizedDescription
        }
    }
}
