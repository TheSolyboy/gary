#!/bin/bash
# Take a screenshot of every screen and state of the iPhone app, against the fake daemon.
#
#   apps/ios/ci/screenshots.sh <simulator udid> <path to Gary.app> <out dir>
#
# The fake daemon (fake_daemon.py) must already listen on 127.0.0.1:7517 (another port with
# GARY_FAKE_PORT). The app is launched with arguments that point it there and open a screen, so
# nothing is typed. Each shot is a fresh launch, so one state cannot leak into the next.
#
# The run is in sections (`section <name>` below). Each sets the state it needs on the fake and
# on the simulator and puts it back when it is done, so they can be taken in any order and on
# any simulator. With SHOTS_QUEUE=<dir> a section is taken only by the first run to claim it
# there, so several runs (each with its own simulator and fake daemon) can share the work.
# Without it one run takes them all, in order, which is what CI does: two simulators on one
# GitHub runner were measured to be slower than one.
set -euo pipefail

UDID=$1
APP=$2
OUT=$3
BUNDLE=com.example.gary
FAKE=http://127.0.0.1:${GARY_FAKE_PORT:-7517}
GARY=(-garyURL "$FAKE" -garyToken ci-fake-token)
QUEUE=${SHOTS_QUEUE:-}
ON=1
STARTED=$(date +%s)

# what follows is one section: skipped when another run has claimed it
section() {
  ON=1
  [ -n "$QUEUE" ] || return 0
  mkdir -p "$QUEUE"
  if mkdir "$QUEUE/$1" 2>/dev/null; then
    echo "section $1 $(( $(date +%s) - STARTED ))s"
  else
    ON=0
  fi
}
# the simulator's own settings (text size)
ui() {
  [ "$ON" = 1 ] || return 0
  xcrun simctl ui "$UDID" "$@"
}

mkdir -p "$OUT"
xcrun simctl bootstatus "$UDID" -b
xcrun simctl install "$UDID" "$APP"
xcrun simctl status_bar "$UDID" override --time 9:41 --dataNetwork wifi --wifiMode active \
  --wifiBars 3 --cellularMode active --cellularBars 4 --batteryState charged --batteryLevel 100 || true
xcrun simctl ui "$UDID" appearance dark || true

# simctl with a limit, so a call that hangs (seen on a loaded runner) ends the run with its name
# in the log instead of holding it until the job's own limit
limited() {
  local seconds=$1
  shift
  perl -e 'alarm shift; exec @ARGV' "$seconds" xcrun simctl "$@"
}

shot() {
  [ "$ON" = 1 ] || return 0
  local name=$1 wait=$2
  shift 2
  limited 30 terminate "$UDID" "$BUNDLE" >/dev/null 2>&1 || true
  if ! limited 120 launch "$UDID" "$BUNDLE" "$@" >/dev/null; then
    echo "$name: the launch failed or hung, once more"
    limited 30 terminate "$UDID" "$BUNDLE" >/dev/null 2>&1 || true
    limited 120 launch "$UDID" "$BUNDLE" "$@" >/dev/null
  fi
  sleep "$wait"
  limited 120 io "$UDID" screenshot --type=png "$OUT/$name.png" >/dev/null
  echo "$name $(( $(date +%s) - STARTED ))s"
}

# The first launch on a simulator that has never run the app, and its first web view (the memory
# picture), take longer than any wait below: 01-connect came out as an empty ground, and
# 12-memory once without its picture. So the app is started once on the Memory page, given time,
# and only then does the run begin. Nothing is written to the fake by this, and a connection
# from launch arguments is not kept (the UI tests ran before 01-connect in the old layout).
limited 120 launch "$UDID" "$BUNDLE" "${GARY[@]}" -garyPage memory >/dev/null || true
sleep 30
limited 30 terminate "$UDID" "$BUNDLE" >/dev/null 2>&1 || true

section screens
shot 01-connect 4
shot 02-new-chat 5 "${GARY[@]}"
shot 03-sidebar 5 "${GARY[@]}" -garyPage sidebar
shot 04-chat-streaming 3 "${GARY[@]}" -garySession s-live
shot 05-chat-approval 9 "${GARY[@]}" -garySession s-live
shot 06-tools-folded 4 "${GARY[@]}" -garySession s-tools
shot 07-tools-open 4 "${GARY[@]}" -garySession s-tools -garyDemo tools-open
shot 08-attachments 4 "${GARY[@]}" -garySession s-files -garyDemo attachments
shot 09-voice 4 "${GARY[@]}" -garySession s-files -garyDemo voice
shot 10-picker 5 "${GARY[@]}" -garySession s-tools -garyDemo picker
shot 11-jobs 4 "${GARY[@]}" -garyPage jobs
shot 12-memory 8 "${GARY[@]}" -garyPage memory
shot 13-memory-list 5 "${GARY[@]}" -garyPage memory-list
shot 14-settings 5 "${GARY[@]}" -garyPage settings
shot 15-long-session 4 "${GARY[@]}" -garySession s-long
shot 16-motion-reduced 8 "${GARY[@]}" -garyPage memory -garyMotion reduced
# round 3: the side bar's pages, Settings' categories, the speech language
shot 20-home 5 "${GARY[@]}" -garyPage home
shot 21-skills 4 "${GARY[@]}" -garyPage skills
shot 22-learning 4 "${GARY[@]}" -garyPage learning
shot 23-settings-features 4 "${GARY[@]}" -garyPage settings-features
shot 24-settings-agents 4 "${GARY[@]}" -garyPage settings-agents
shot 25-settings-channels 4 "${GARY[@]}" -garyPage settings-channels
shot 26-settings-voice 4 "${GARY[@]}" -garyPage settings-voice -garySpeech nb-NO
shot 27-settings-tools 4 "${GARY[@]}" -garyPage settings-tools
# Quiff in the transcript, and artifacts. The jump itself
# needs typing: GaryUITests/QuiffArtifactsTests keeps shots of it in the test attachments.
shot 28-composer-quiff 5 "${GARY[@]}"
shot 29-quiff-mid-turn 2 "${GARY[@]}" -garySession s-live
shot 30-artifact-card 4 "${GARY[@]}" -garySession s-art
shot 31-artifact-sheet 7 "${GARY[@]}" -garySession s-art -garyDemo artifact-sheet
shot 32-artifacts-page 4 "${GARY[@]}" -garyPage artifacts
shot 33-artifact-viewer-doc 4 "${GARY[@]}" -garyPage artifact-art-7472f1f1
shot 34-artifact-sheet-reduced 7 "${GARY[@]}" -garySession s-art -garyDemo artifact-sheet -garyMotion reduced
# review after build and next steps as buttons (API 20)
shot 35-review-and-steps 4 "${GARY[@]}" -garySession s-review

# the pixel layer: the hold on its way (drawn by -garyDemo hold), and Reduce Motion, where the
# dithered glow is a still frame
shot 36-approval-hold 9 "${GARY[@]}" -garySession s-live -garyDemo hold
shot 37-approval-reduced 9 "${GARY[@]}" -garySession s-live -garyMotion reduced
shot 38-home-reduced 5 "${GARY[@]}" -garyPage home -garyMotion reduced

section themes
# themes (API 24): the Themes page and its states, Settings > Appearance, and the whole app in a
# light theme (Paper) and in Terminal. The fake's state is changed through its own routes.
fake() {
  [ "$ON" = 1 ] || return 0
  curl -s -X "$1" -H "Authorization: Bearer ci-fake-token" -H "Content-Type: application/json" \
    "$FAKE$2" ${3:+-d "$3"} >/dev/null
}
shot 40-themes 6 "${GARY[@]}" -garyPage themes
shot 41-themes-preview 7 "${GARY[@]}" -garyPage themes -garyDemo theme-preview
shot 42-themes-remove-asked 6 "${GARY[@]}" -garyPage themes -garyDemo theme-remove
shot 43-themes-install-refused 8 "${GARY[@]}" -garyPage themes -garyDemo theme-install
fake POST /v1/_fake '{"market": "down"}'
shot 44-themes-market-down 6 "${GARY[@]}" -garyPage themes
fake POST /v1/_fake '{"market": "up"}'
fake PATCH /v1/config '{"themes": {"market": ""}}'
shot 45-themes-market-off 6 "${GARY[@]}" -garyPage themes
fake PATCH /v1/config '{"themes": {"market": "https://gary-agent.space"}}'
shot 46-settings-appearance 5 "${GARY[@]}" -garyPage settings-appearance

section voice
# Voice mode (API 25, 26). The simulator has no microphone: each state is shown still, with a
# voice that is not there (-garyDemo voice-<state>). voice-open taps Talk: with voice off it says so.
shot 64-voice-off-note 6 "${GARY[@]}" -garyDemo voice-open
shot 65-voice-listening 5 "${GARY[@]}" -garyDemo voice-listening
shot 66-voice-hearing 5 "${GARY[@]}" -garyDemo voice-hearing
shot 67-voice-thinking 5 "${GARY[@]}" -garySession s-tools -garyDemo voice-thinking
shot 68-voice-speaking 5 "${GARY[@]}" -garySession s-tools -garyDemo voice-speaking
shot 69-voice-approval 10 "${GARY[@]}" -garySession s-live -garyDemo voice-waiting
shot 70-voice-failed 5 "${GARY[@]}" -garyDemo voice-failed
shot 71-voice-columns 5 "${GARY[@]}" -garySession s-tools -garyDemo voice-speaking -gary.voice.visualizer columns
shot 72-voice-trace 5 "${GARY[@]}" -garySession s-tools -garyDemo voice-hearing -gary.voice.visualizer trace
fake POST /v1/_fake '{"voice": "nokey"}'
shot 73-settings-voice-no-key 5 "${GARY[@]}" -garyPage settings-voice
fake POST /v1/_fake '{"voice": "on"}'
shot 74-settings-voice-on 6 "${GARY[@]}" -garyPage settings-voice
fake POST /v1/_fake '{"voice": "off"}'
section compaction
# Compaction (API 32). The chat's sheet has the context meter: press or drag it to choose where
# compaction starts (saved at once, for every chat). s-long is past the mark (60 % of the window
# against 50 %), s-tools well under it. -garyDemo context opens the sheet scrolled to the meter,
# context-drag holds a finger on it at 35 % without letting go, context-save moves the mark to
# 30 % and saves it through the daemon. One chat is being compacted (the daemon says so), the others are not.
shot 131-context-sheet 6 "${GARY[@]}" -garySession s-tools -garyDemo context
shot 132-context-over-the-mark 6 "${GARY[@]}" -garySession s-long -garyDemo context
shot 133-context-dragging 6 "${GARY[@]}" -garySession s-long -garyDemo context-drag
shot 134-context-saved 9 "${GARY[@]}" -garySession s-long -garyDemo context-save
fake PATCH /v1/config '{"compression": {"threshold": 0.5}}'
fake POST /v1/_fake '{"compacting": ["s-compacting"]}'
shot 135-compacting-chat 5 "${GARY[@]}" -garySession s-compacting
shot 136-compacting-sheet 6 "${GARY[@]}" -garySession s-compacting -garyDemo context
shot 137-other-chat-not-compacting 5 "${GARY[@]}" -garySession s-tools
fake POST /v1/_fake '{"compacting": []}'
fake POST /v1/_fake '{"compression": {"enabled": false}}'
shot 138-context-compaction-off 6 "${GARY[@]}" -garySession s-long -garyDemo context
fake POST /v1/_fake '{"compression": {"enabled": true}}'
fake POST /v1/_fake '{"api": 31}'
shot 139-context-older-daemon 6 "${GARY[@]}" -garySession s-long -garyDemo context
fake POST /v1/_fake '{"api": 40}'
section delegate
# Delegation in the background (API 36, docs/design/agentic.md): the delegate call returned at
# once and Gary answered; under its row one subagent works on (with Stop) and one is done.
shot 166-delegate-working 5 "${GARY[@]}" -garySession s-deleg
section forks
# Forks (docs/design/fork.md): Fork is in a chat's menu in the side bar, beside Pin (a long press
# on the chat; a launch argument cannot open that menu, so GaryUITests/ForkMenuTests keeps its
# pictures). -garyDemo fork forks the open chat as that item does, so the new chat opens and says
# where it came from. The answers have no fork control of their own. Paper: the same in a light
# theme.
shot 162-forked-chat 8 "${GARY[@]}" -garySession s-tools -garyDemo fork
fake PUT /v1/themes/active '{"id": "gary-themes/paper"}'
shot 165-paper-forked-chat 9 "${GARY[@]}" -garySession s-tools -garyDemo fork
fake PUT /v1/themes/active '{"id": "gary"}'
section links
# A gary:// link that names a server asks first (the app is handed the link at start, -garyOpen,
# which goes the way a link from the system does): not connected yet, connected (the question says
# what it replaces), in the middle of a turn, an address that is not encrypted, and one with a
# Cyrillic a in it. The server in the link is not reached by any of these.
LINK='gary://connect?url=https%3A%2F%2Fgary.example.org&token=demo'
shot 150-connect-link-first 5 -garyOpen "$LINK"
shot 151-connect-link-connected 6 "${GARY[@]}" -garyOpen "$LINK"
shot 152-connect-link-mid-turn 6 "${GARY[@]}" -garySession s-live -garyOpen "$LINK"
shot 153-connect-link-unencrypted 5 -garyOpen 'gary://connect?url=http%3A%2F%2F203.0.113.9%3A7317&token=demo'
shot 154-connect-link-look-alike 5 -garyOpen 'gary://connect?url=https%3A%2F%2Fg%D0%B0ry.example.org&token=demo'
section light
fake PUT /v1/themes/active '{"id": "gary-themes/paper"}'
shot 50-paper-new-chat 6 "${GARY[@]}"
shot 51-paper-chat-approval 9 "${GARY[@]}" -garySession s-live
shot 52-paper-tools-open 5 "${GARY[@]}" -garySession s-tools -garyDemo tools-open
shot 53-paper-sidebar 6 "${GARY[@]}" -garyPage sidebar
shot 54-paper-home 6 "${GARY[@]}" -garyPage home
shot 55-paper-settings 5 "${GARY[@]}" -garyPage settings
shot 56-paper-memory 9 "${GARY[@]}" -garyPage memory
shot 57-paper-themes 6 "${GARY[@]}" -garyPage themes
shot 58-paper-artifacts 5 "${GARY[@]}" -garyPage artifacts
shot 140-paper-context-dragging 6 "${GARY[@]}" -garySession s-long -garyDemo context-drag
shot 141-paper-context-sheet 6 "${GARY[@]}" -garySession s-tools -garyDemo context
shot 75-paper-voice-speaking 5 "${GARY[@]}" -garySession s-tools -garyDemo voice-speaking
shot 76-paper-voice-listening 5 "${GARY[@]}" -garyDemo voice-listening
fake POST /v1/themes/install '{"id": "gary-themes/terminal"}'
fake PUT /v1/themes/active '{"id": "gary-themes/terminal"}'
shot 59-terminal-chat 6 "${GARY[@]}" -garySession s-tools
shot 60-terminal-home 6 "${GARY[@]}" -garyPage home
shot 61-terminal-settings-appearance 5 "${GARY[@]}" -garyPage settings-appearance
shot 77-terminal-voice-speaking 5 "${GARY[@]}" -garySession s-tools -garyDemo voice-speaking
fake PUT /v1/themes/active '{"id": "gary"}'
fake DELETE /v1/themes/gary-themes%2Fterminal

section packages
# Theme packages (schema 2, API 27). Blueprint: a background picture (served by the fake's
# /v1/themes/asset), plain messages, compact, outline square buttons, a stylesheet the phone does
# not wear. Folio: a stylesheet only, roomy, solid buttons. Settings never shows the picture.
shot 80-themes-package-preview 8 "${GARY[@]}" -garyPage themes -garyDemo theme-preview-package
fake PUT /v1/themes/active '{"id": "gary-themes/blueprint"}'
shot 81-blueprint-new-chat 7 "${GARY[@]}"
shot 82-blueprint-chat-approval 10 "${GARY[@]}" -garySession s-live
shot 83-blueprint-tools-open 6 "${GARY[@]}" -garySession s-tools -garyDemo tools-open
shot 84-blueprint-sidebar 6 "${GARY[@]}" -garyPage sidebar
shot 85-blueprint-home 6 "${GARY[@]}" -garyPage home
shot 86-blueprint-settings 5 "${GARY[@]}" -garyPage settings
shot 87-blueprint-settings-appearance 5 "${GARY[@]}" -garyPage settings-appearance
shot 88-blueprint-themes 7 "${GARY[@]}" -garyPage themes
shot 89-blueprint-voice-speaking 5 "${GARY[@]}" -garySession s-tools -garyDemo voice-speaking
# Gary's own cards in a theme with a picture: an opaque ground of their own, in their own ink
shot 97-blueprint-themes-remove-asked 7 "${GARY[@]}" -garyPage themes -garyDemo theme-remove
shot 98-blueprint-voice-approval 10 "${GARY[@]}" -garySession s-live -garyDemo voice-waiting
fake POST /v1/themes/install '{"id": "gary-themes/folio"}'
fake PUT /v1/themes/active '{"id": "gary-themes/folio"}'
shot 90-folio-new-chat 6 "${GARY[@]}"
shot 91-folio-chat-approval 9 "${GARY[@]}" -garySession s-live
shot 92-folio-tools-open 5 "${GARY[@]}" -garySession s-tools -garyDemo tools-open
shot 93-folio-sidebar 6 "${GARY[@]}" -garyPage sidebar
shot 94-folio-themes 6 "${GARY[@]}" -garyPage themes
fake PUT /v1/themes/active '{"id": "gary"}'
fake DELETE /v1/themes/gary-themes%2Ffolio

section voice-two
# Voice mode, second round (API 28): who talks, a subagent at work, the spoken turn's settings.
fake POST /v1/_fake '{"voice": "on"}'
fake PATCH /v1/config '{"voice": {"model": "claude/claude-haiku-5-5", "effort": "low"}}'
shot 100-talk-ready 6 "${GARY[@]}"
shot 101-talk-home 6 "${GARY[@]}" -garyPage home
shot 102-voice-who-talks 5 "${GARY[@]}" -garySession s-tools -garyDemo voice-speaking
shot 103-voice-subagent-works 5 "${GARY[@]}" -garySession s-tools -garyDemo voice-handover
shot 104-settings-voice-spoken-turns 6 "${GARY[@]}" -garyPage settings-voice
fake PATCH /v1/config '{"voice": {"model": null, "effort": null, "read_only": false}}'
shot 105-settings-voice-write-allowed 6 "${GARY[@]}" -garyPage settings-voice
fake PATCH /v1/config '{"voice": {"read_only": true}}'
# Voice, third round (API 29): Automatic picks a fast model (Haiku for claude), changed in the
# panel; Settings > Voice has Automatic, the speech model and the trace; the approval card shows
# once (in the panel; the transcript says where); and at API 28 the round-two page is unchanged.
shot 115-voice-automatic-pickers 5 "${GARY[@]}" -garySession s-tools -garyDemo voice-speaking
shot 116-voice-approval-once 10 "${GARY[@]}" -garySession s-live -garyDemo voice-waiting
shot 117-settings-voice-automatic 6 "${GARY[@]}" -garyPage settings-voice
fake PATCH /v1/config '{"voice": {"model": "chat"}}'
shot 118-voice-same-as-chat 5 "${GARY[@]}" -garySession s-tools -garyDemo voice-speaking
shot 119-settings-voice-same-as-chat 6 "${GARY[@]}" -garyPage settings-voice
fake PATCH /v1/config '{"voice": {"model": null}}'
fake POST /v1/_fake '{"api": 28}'
shot 120-voice-api-28 5 "${GARY[@]}" -garySession s-tools -garyDemo voice-speaking
shot 121-settings-voice-api-28 6 "${GARY[@]}" -garyPage settings-voice
fake POST /v1/_fake '{"api": 40}'
# Voice, fourth round (API 31): while he is heard, Send now sends what was heard (a tap on the
# light does too); Settings > Voice's "Hearing you" (hearing model, key terms, kept recordings)
# is below the fold: the UI test VoiceFourTests scrolls to it and keeps a picture (the artifact ios-ui-test-pictures)
shot 129-voice-hearing-send-now 5 "${GARY[@]}" -garyDemo voice-hearing
fake POST /v1/_fake '{"voice": "on"}'
fake PATCH /v1/config '{"voice": {"key_terms": ["Haugesund", "Karmøy"], "keep_clips": true}}'
shot 130-settings-voice-api-31 6 "${GARY[@]}" -garyPage settings-voice
fake PATCH /v1/config '{"voice": {"key_terms": [], "keep_clips": false}}'
fake POST /v1/_fake '{"voice": "off"}'
# the header over an answer names the model that wrote it: a spoken question in a chat on Opus,
# answered by Haiku (s-old), and below it the same chat's own model for an old answer (s-tools)
shot 127-answer-header-voice-model 5 "${GARY[@]}" -garySession s-old
shot 128-answer-header-old-chat 5 "${GARY[@]}" -garySession s-tools
section voice-old
# the wave in Folio (it was faint and grey on the paper): ready, dimmed, and voice mode there
fake POST /v1/themes/install '{"id": "gary-themes/folio"}'
fake PUT /v1/themes/active '{"id": "gary-themes/folio"}'
shot 122-folio-talk-ready 6 "${GARY[@]}"
shot 123-folio-voice-approval-once 10 "${GARY[@]}" -garySession s-live -garyDemo voice-waiting
fake POST /v1/_fake '{"voice": "off"}'
shot 124-folio-talk-dimmed 6 "${GARY[@]}"
shot 125-folio-talk-dimmed-home 6 "${GARY[@]}" -garyPage home
fake PUT /v1/themes/active '{"id": "gary"}'
fake DELETE /v1/themes/gary-themes%2Ffolio
# Talk with Gary on a Gary that is too old (the owner's everyday Gary is API 23): drawn, dimmed,
# and a tap says why. Settings > Voice says it too; at API 27 it explains the new settings.
fake POST /v1/_fake '{"api": 23}'
shot 106-talk-too-old 6 "${GARY[@]}"
shot 107-talk-too-old-tapped 6 "${GARY[@]}" -garyDemo voice-open
shot 108-talk-too-old-home 6 "${GARY[@]}" -garyPage home
shot 109-settings-voice-too-old 6 "${GARY[@]}" -garyPage settings-voice
fake POST /v1/_fake '{"api": 27}'
shot 110-settings-voice-api-27 6 "${GARY[@]}" -garyPage settings-voice
fake POST /v1/_fake '{"api": 40}'

section orchestrator
# an orchestrator's page with a job's delivery in it, the settings common to all of them, and the
# side bar and Home while they are switched off (03-sidebar has their row under Home)
shot 131-orchestrator 5 "${GARY[@]}" -garyPage gary
shot 132-settings-general-orchestrator 5 "${GARY[@]}" -garyPage settings-general
fake PATCH /v1/config '{"orchestrator": {"enabled": false}}'
shot 133-sidebar-orchestrator-hidden 5 "${GARY[@]}" -garyPage sidebar
shot 134-home-orchestrator-hidden 5 "${GARY[@]}" -garyPage home
fake PATCH /v1/config '{"orchestrator": {"enabled": true}}'
section crew
# Orchestrators (API 40): the page with the strip and the cards, the sheet of its sessions (and what
# is under Resolved), a session it made, the side bar with the number that waits and every mark (one
# chat of the owner's finished and one failed out of sight), the list, one's settings, a new one, and
# Home with one chosen. Most of it in Paper too. Then a Gary at API 39, and the empty list.
fake POST /v1/_fake '{"crew": "on"}'
fake POST /v1/_fake '{"ended": "s-files"}'
fake POST /v1/_fake '{"ended": "s-deleg", "error": true}'
shot 170-gary-page 6 "${GARY[@]}" -garyPage gary
shot 171-gary-sheet 7 "${GARY[@]}" -garyPage gary -garyDemo crew-sheet
shot 172-gary-sidebar 6 "${GARY[@]}" -garyPage sidebar
shot 173-gary-session 6 "${GARY[@]}" -garySession s-made-backup
shot 178-orchestrators 6 "${GARY[@]}" -garyPage orchestrators
shot 179-orchestrator-settings 7 "${GARY[@]}" -garyPage gary -garyDemo orchestrator-settings
shot 180-orchestrator-new 7 "${GARY[@]}" -garyPage orchestrators -garyDemo orchestrator-new
shot 181-orchestrator-sheet-resolved 7 "${GARY[@]}" -garySession s-main -garyDemo crew-sheet-resolved
shot 182-home-orchestrator-chosen 6 "${GARY[@]}" -garyPage home -gary.home.target s-web
fake PUT /v1/themes/active '{"id": "gary-themes/paper"}'
fake POST /v1/_fake '{"ended": "s-made-backup"}'
shot 174-paper-gary-page 7 "${GARY[@]}" -garyPage gary
shot 175-paper-gary-sheet 8 "${GARY[@]}" -garyPage gary -garyDemo crew-sheet
shot 176-paper-gary-sidebar 7 "${GARY[@]}" -garyPage sidebar
shot 177-paper-gary-session 7 "${GARY[@]}" -garySession s-made-backup
shot 183-paper-orchestrators 7 "${GARY[@]}" -garyPage orchestrators
shot 184-paper-orchestrator-settings 8 "${GARY[@]}" -garyPage gary -garyDemo orchestrator-settings
fake PUT /v1/themes/active '{"id": "gary"}'
ui content_size accessibility-extra-large
shot 185-large-type-orchestrators 6 "${GARY[@]}" -garyPage orchestrators
ui content_size large
fake POST /v1/_fake '{"api": 39}'
shot 186-sidebar-api-39 6 "${GARY[@]}" -garyPage sidebar
shot 187-gary-page-api-39 6 "${GARY[@]}" -garyPage gary
fake POST /v1/_fake '{"api": 40}'
fake POST /v1/_fake '{"crew": "off"}'
fake POST /v1/_fake '{"orchestrators": "none"}'
shot 188-orchestrators-empty 6 "${GARY[@]}" -garyPage orchestrators
fake POST /v1/_fake '{"orchestrators": "reset"}'
fake POST /v1/sessions/s-files/seen '{}'
fake POST /v1/sessions/s-deleg/seen '{}'

section large-type
# Dynamic Type at a large accessibility size
ui content_size accessibility-extra-large
shot 17-large-type-new-chat 5 "${GARY[@]}"
shot 18-large-type-chat 4 "${GARY[@]}" -garySession s-tools
shot 19-large-type-sidebar 5 "${GARY[@]}" -garyPage sidebar
shot 39-large-type-approval 9 "${GARY[@]}" -garySession s-live
shot 62-large-type-themes 6 "${GARY[@]}" -garyPage themes
shot 63-large-type-settings-appearance 5 "${GARY[@]}" -garyPage settings-appearance
shot 78-large-type-voice-speaking 5 "${GARY[@]}" -garySession s-tools -garyDemo voice-speaking
fake POST /v1/_fake '{"voice": "on"}'
shot 79-large-type-settings-voice 6 "${GARY[@]}" -garyPage settings-voice
shot 126-large-type-voice-pickers 5 "${GARY[@]}" -garySession s-tools -garyDemo voice-speaking
fake POST /v1/_fake '{"voice": "off"}'
fake PUT /v1/themes/active '{"id": "gary-themes/blueprint"}'
shot 95-large-type-blueprint-chat 6 "${GARY[@]}" -garySession s-tools
shot 96-large-type-blueprint-themes 7 "${GARY[@]}" -garyPage themes
shot 99-large-type-blueprint-approval 10 "${GARY[@]}" -garySession s-live
fake PUT /v1/themes/active '{"id": "gary"}'
ui content_size large

section drafts
# Talk with Gary over a draft in the composer (a draft stays on the phone, so these come last),
# and at the largest text size
fake POST /v1/_fake '{"voice": "on"}'
shot 111-talk-with-a-draft 6 "${GARY[@]}" -garyDemo draft
shot 112-talk-home-with-a-draft 6 "${GARY[@]}" -garyPage home -garyDemo home-draft
ui content_size accessibility-extra-large
shot 113-large-type-talk-with-a-draft 6 "${GARY[@]}" -garyDemo draft
shot 114-large-type-talk-home 6 "${GARY[@]}" -garyPage home
ui content_size large
fake POST /v1/_fake '{"voice": "off"}'

xcrun simctl terminate "$UDID" "$BUNDLE" >/dev/null 2>&1 || true
ls "$OUT" | wc -l
