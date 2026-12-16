#!/bin/bash
# Take a screenshot of every screen and state of the iPhone app, against the fake daemon.
#
#   apps/ios/ci/screenshots.sh <simulator udid> <path to Gary.app> <out dir>
#
# The fake daemon (fake_daemon.py) must already listen on 127.0.0.1:7517. The app is launched
# with arguments that point it there and open a screen, so nothing is typed. Each shot is a fresh
# launch, so one state cannot leak into the next.
set -euo pipefail

UDID=$1
APP=$2
OUT=$3
BUNDLE=com.example.gary
GARY=(-garyURL http://127.0.0.1:7517 -garyToken ci-fake-token)

mkdir -p "$OUT"
xcrun simctl bootstatus "$UDID" -b
xcrun simctl install "$UDID" "$APP"
xcrun simctl status_bar "$UDID" override --time 9:41 --dataNetwork wifi --wifiMode active \
  --wifiBars 3 --cellularMode active --cellularBars 4 --batteryState charged --batteryLevel 100 || true
xcrun simctl ui "$UDID" appearance dark || true

shot() {
  local name=$1 wait=$2
  shift 2
  xcrun simctl terminate "$UDID" "$BUNDLE" >/dev/null 2>&1 || true
  xcrun simctl launch "$UDID" "$BUNDLE" "$@" >/dev/null
  sleep "$wait"
  xcrun simctl io "$UDID" screenshot --type=png "$OUT/$name.png" >/dev/null
  echo "$name"
}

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

# themes (API 24): the Themes page and its states, Settings > Appearance, and the whole app in a
# light theme (Paper) and in Terminal. The fake's state is changed through its own routes.
FAKE=http://127.0.0.1:7517
fake() {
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
fake POST /v1/_fake '{"api": 34}'
# Auto (API 34): a fast model answers and hands hard messages to a smart one. The chip, the picker's
# Auto row (and greyed out when no fast model can be found), Settings > Auto and Settings > General,
# the switch over the message box (Auto, Smart, Fast), a fast answer with "Ask the smart model
# instead", a hand-over (done, and while it happens), the owner's overrules and the small row of
# asking again, the usage card on Home, an agent that starts in Auto, and a Gary without Auto.
shot 160-auto-picker-fixed-chat 6 "${GARY[@]}" -garySession s-tools -garyDemo picker
shot 161-auto-picker-auto-chat 6 "${GARY[@]}" -garySession s-auto -garyDemo picker
shot 162-auto-chat-fast-answer 5 "${GARY[@]}" -garySession s-auto
shot 163-auto-composer-smart 5 "${GARY[@]}" -garySession s-auto -garyDemo auto-smart
shot 164-auto-hand-over 5 "${GARY[@]}" -garySession s-auto-hand
shot 165-auto-handing-over 4 "${GARY[@]}" -garySession s-handing
shot 166-auto-overrules-and-ask-again 5 "${GARY[@]}" -garySession s-auto-mixed
shot 167-settings-with-auto 5 "${GARY[@]}" -garyPage settings
shot 168-settings-auto 5 "${GARY[@]}" -garyPage settings-auto
shot 169-home-auto-usage 5 "${GARY[@]}" -garyPage home
fake POST /v1/_fake '{"auto_agents": {"merlin": true}}'
shot 170-settings-agents-auto 5 "${GARY[@]}" -garyPage settings-agents
fake POST /v1/_fake '{"auto_agents": {}}'
fake PATCH /v1/config '{"auto": {"default": true}}'
shot 171-new-chat-in-auto 6 "${GARY[@]}"
shot 172-settings-general-auto 5 "${GARY[@]}" -garyPage settings-general
shot 173-settings-with-auto-default 5 "${GARY[@]}" -garyPage settings
fake PATCH /v1/config '{"auto": {"default": false}}'
fake POST /v1/_fake '{"auto_fast": "none"}'
shot 174-auto-picker-no-fast-model 6 "${GARY[@]}" -garySession s-tools -garyDemo picker
shot 175-settings-auto-no-fast-model 5 "${GARY[@]}" -garyPage settings-auto
fake POST /v1/_fake '{"auto_fast": "found"}'
fake POST /v1/_fake '{"api": 33}'
shot 176-auto-older-daemon-picker 6 "${GARY[@]}" -garySession s-tools -garyDemo picker
shot 177-auto-older-daemon-settings 5 "${GARY[@]}" -garyPage settings
shot 178-auto-older-daemon-home 5 "${GARY[@]}" -garyPage home
fake POST /v1/_fake '{"api": 34}'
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
# Auto in a light theme: the fast answer with its button, a hand-over, the switch on Smart, Settings > Auto
shot 184-paper-auto-fast-answer 5 "${GARY[@]}" -garySession s-auto
shot 185-paper-auto-hand-over 5 "${GARY[@]}" -garySession s-auto-hand
shot 186-paper-auto-composer-smart 5 "${GARY[@]}" -garySession s-auto -garyDemo auto-smart
shot 187-paper-settings-auto 5 "${GARY[@]}" -garyPage settings-auto
shot 188-paper-home-auto-usage 5 "${GARY[@]}" -garyPage home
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
fake POST /v1/_fake '{"api": 34}'
# Voice, fourth round (API 31): while he is heard, Send now sends what was heard (a tap on the
# light does too); Settings > Voice's "Hearing you" (hearing model, key terms, kept recordings)
# is below the fold: the UI test VoiceFourTests scrolls to it and keeps a picture (ui-tests/)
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
# the wave in Folio (it was faint and grey on the paper): ready, dimmed, and voice mode there
fake POST /v1/themes/install '{"id": "gary-themes/folio"}'
fake PUT /v1/themes/active '{"id": "gary-themes/folio"}'
shot 122-folio-talk-ready 6 "${GARY[@]}"
shot 123-folio-voice-approval-once 10 "${GARY[@]}" -garySession s-live -garyDemo voice-waiting
shot 179-folio-auto-overrules 6 "${GARY[@]}" -garySession s-auto-mixed
shot 180-folio-settings-auto 6 "${GARY[@]}" -garyPage settings-auto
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
fake POST /v1/_fake '{"api": 34}'

# Dynamic Type at a large accessibility size
xcrun simctl ui "$UDID" content_size accessibility-extra-large
shot 17-large-type-new-chat 5 "${GARY[@]}"
shot 18-large-type-chat 4 "${GARY[@]}" -garySession s-tools
shot 19-large-type-sidebar 5 "${GARY[@]}" -garyPage sidebar
shot 39-large-type-approval 9 "${GARY[@]}" -garySession s-live
shot 62-large-type-themes 6 "${GARY[@]}" -garyPage themes
shot 63-large-type-settings-appearance 5 "${GARY[@]}" -garyPage settings-appearance
shot 181-large-type-auto-chat 5 "${GARY[@]}" -garySession s-auto-mixed
shot 182-large-type-settings-auto 5 "${GARY[@]}" -garyPage settings-auto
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
xcrun simctl ui "$UDID" content_size large

# Talk with Gary over a draft in the composer (a draft stays on the phone, so these come last),
# and at the largest text size
fake POST /v1/_fake '{"voice": "on"}'
shot 111-talk-with-a-draft 6 "${GARY[@]}" -garyDemo draft
shot 112-talk-home-with-a-draft 6 "${GARY[@]}" -garyPage home -garyDemo home-draft
xcrun simctl ui "$UDID" content_size accessibility-extra-large
shot 113-large-type-talk-with-a-draft 6 "${GARY[@]}" -garyDemo draft
shot 114-large-type-talk-home 6 "${GARY[@]}" -garyPage home
xcrun simctl ui "$UDID" content_size large
fake POST /v1/_fake '{"voice": "off"}'

xcrun simctl terminate "$UDID" "$BUNDLE" >/dev/null 2>&1 || true
ls -la "$OUT"
