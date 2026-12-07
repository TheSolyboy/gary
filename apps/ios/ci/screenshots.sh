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

# Dynamic Type at a large accessibility size
xcrun simctl ui "$UDID" content_size accessibility-extra-large
shot 17-large-type-new-chat 5 "${GARY[@]}"
shot 18-large-type-chat 4 "${GARY[@]}" -garySession s-tools
shot 19-large-type-sidebar 5 "${GARY[@]}" -garyPage sidebar
shot 39-large-type-approval 9 "${GARY[@]}" -garySession s-live
xcrun simctl ui "$UDID" content_size large

xcrun simctl terminate "$UDID" "$BUNDLE" >/dev/null 2>&1 || true
ls -la "$OUT"
