#!/usr/bin/env python3
"""Open Gary on the simulator's CarPlay screen, tap it as a driver would, and take pictures.

    python3 apps/ios/ci/carplay.py <simulator udid> <path to Gary.app> <out dir>

The simulator shows an app with the CarPlay entitlement in its (ad hoc) signature; Apple's grant is
not needed there. There is no command for its CarPlay screen, so this clicks through Simulator's own
menu and windows with System Events and CoreGraphics, and finds things on the screen by their words
(tesseract). GitHub's macOS runners allow both. The fake gary serve listens on 127.0.0.1:7517.

Exits 1 when Gary does not open in the car, a state is missing, or a button does nothing.
"""

import csv
import io
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

UDID, APP, OUT = sys.argv[1:4]
BUNDLE = "com.example.gary"
ASK = "/tmp/gary-car-screen"
MICROPHONE = "/tmp/gary-car-microphone"
FAKE = "http://127.0.0.1:7517"
SIMULATOR = 'tell application "System Events" to tell process "Simulator" to '
CAR = '(first window whose name contains "CarPlay")'
CLICK = """import CoreGraphics
import Foundation
let a = CommandLine.arguments
let p = CGPoint(x: Double(a[1])!, y: Double(a[2])!)
for (type, wait) in [(CGEventType.mouseMoved, 0.2), (.leftMouseDown, 0.15), (.leftMouseUp, 0.1)] {
    CGEvent(
        mouseEventSource: CGEventSource(stateID: .hidSystemState), mouseType: type,
        mouseCursorPosition: p, mouseButton: .left)?.post(tap: .cghidEventTap)
    Thread.sleep(forTimeInterval: wait)
}
"""
problems = []


def run(*command, limit=60):
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=limit)
    except subprocess.TimeoutExpired:
        return "timed out"
    return (done.stdout + done.stderr).strip()


def simctl(*rest, limit=120):
    return run("xcrun", "simctl", *rest, limit=limit)


def script(line):
    return run("osascript", "-e", line)


def numbers(line):
    return [int(n) for n in re.findall(r"-?\d+", line)]


def shot(name):
    path = f"{OUT}/{name}.png"
    simctl("io", UDID, "screenshot", "--display=external", path, limit=30)
    return path


def words(path):
    """Every word on the picture, with its middle."""
    table = run("tesseract", path, "-", "--psm", "11", "tsv")
    rows = csv.DictReader(io.StringIO(table), delimiter="\t", quoting=csv.QUOTE_NONE)
    return [
        (r["text"], int(r["left"]) + int(r["width"]) // 2, int(r["top"]) + int(r["height"]) // 2)
        for r in rows
        if (r.get("text") or "").strip() and (r.get("left") or "").isdigit()
    ]


def said(path):
    return " ".join(w[0] for w in words(path))


def mac(name):
    """What the Mac's own screen shows: whether a click could reach the car's window at all."""
    run("screencapture", "-x", f"{OUT}/mac-{name}.png")
    front = 'tell application "System Events" to get name of first process whose frontmost is true'
    print(
        f"     {name}: in front:",
        script(front),
        "/",
        script(SIMULATOR + "get name of every window"),
    )


def tap(path, x, y):
    """Tap the car's screen at a pixel of its picture. Its window is brought to the front first: a
    click on one that is not only does that."""
    script('tell application "Simulator" to activate')
    script(SIMULATOR + f'perform action "AXRaise" of {CAR}')
    left, top, wide, high = numbers(
        script(SIMULATOR + f"get {{position, size}} of group 1 of {CAR}")
    )
    size = numbers(run("sips", "-g", "pixelWidth", "-g", "pixelHeight", path).split("\n", 1)[1])
    run("/tmp/click", str(left + x * wide / size[0]), str(top + y * high / size[1]))


def press(name, which):
    """Tap one of the state's buttons, from the left. They have no words to find, so by their place
    on the simulator's 800 x 480 screen: Talk alone, or a wide one and End to the right of it."""
    alone = name in ("car-9-ended", "car-12-away")
    tap(f"{OUT}/{name}.png", *((432, 405) if alone else [(330, 400), (552, 400)][which]))


def connect():
    """Simulator > I/O > External Displays > CarPlay, and its Run button. The item is "CarPlay…",
    with a window that asks first, once Simulator starts with CarPlayExtraOptions (the workflow)."""
    for attempt in range(3):
        script('tell application "Simulator" to activate')
        menu = script(
            SIMULATOR + 'click menu item "CarPlay…" of menu 1 of menu item "External Displays"'
            ' of menu 1 of menu bar item "I/O" of menu bar 1'
        )
        time.sleep(4)
        go = script(SIMULATOR + 'click button "Run" of window "TV Out Extended Setup"')
        print(f"CarPlay, attempt {attempt + 1}: {menu} / {go}")
        for _ in range(12):
            time.sleep(6)
            text = said(shot("car-home"))
            if "Settings" in text or "Gary" in text:
                script(SIMULATOR + f"set position of {CAR} to {{480, 60}}")
                script(SIMULATOR + f'perform action "AXRaise" of {CAR}')
                return
        print("windows:", script(SIMULATOR + "get name of every window"), "/ screen:", text)
        run("screencapture", "-x", f"{OUT}/mac-{attempt + 1}.png")
    sys.exit("the simulator's CarPlay screen did not come up")


def open_gary():
    """Tap Gary on the car's home screen, until something else shows (the first tap may only bring
    the window to the front)."""
    for _ in range(5):
        path = shot("car-home")
        icon = [w for w in words(path) if w[0] == "Gary"]
        if not icon:
            return True
        tap(path, icon[0][1], icon[0][2] - 95)
        # a busy Mac takes a while to start him the first time
        for _ in range(4):
            time.sleep(4)
            if "Gary" not in said(shot("car-home")):
                return True
        print("     the tap did not open him:", icon[0])
        print("    ", simctl("spawn", UDID, "launchctl", "list").count(BUNDLE), "Gary running")
    about = (
        'process IN {"CarPlay", "SpringBoard", "Gary"} AND eventMessage CONTAINS "com.example.gary"'
    )
    told = ("log", "show", "--last", "2m", "--style", "compact", "--predicate", about)
    with open(f"{OUT}/not-open.log", "w") as log:
        log.write(simctl("spawn", UDID, *told))
    mac("not-open")
    return False


def leave():
    """Close Gary as a driver's phone does it: from the car's home screen, not while it shows him.
    CarPlay starts an app again that dies on its screen, and sometimes loses it (`killed`)."""
    home = False
    for _ in range(4):
        tap(shot("car-leave"), 45, 440)
        # looked for a while: a second tap on the home button goes on to another page
        until = time.time() + 12
        while not home and time.time() < until:
            time.sleep(1)
            home = "Settings" in said(shot("car-leave"))
        if home:
            break
        mac("not-home")
    if not home:
        problems.append("the car's home button did not leave Gary")
    simctl("terminate", UDID, BUNDLE)
    time.sleep(5)


def disconnect():
    items = 'of menu 1 of menu item "External Displays" of menu 1 of menu bar item "I/O"'
    script(SIMULATOR + f'click menu item "Disabled" {items} of menu bar 1')
    time.sleep(5)


def carplay_lost_it(since):
    """CarPlay's own log of an app's death on its screen: it started the app again while it had no
    screen for it (the next is made at the driver's tap), and refused the new app's connection.
    Then no template of any app shows, and nothing tells the app (README, CarPlay)."""
    marks = {
        "Asked to bootstrap a new process": "start",
        "didConnectScene": "screen",
        "rejected by the listener": "refused",
    }
    about = " OR ".join(f'eventMessage CONTAINS "{mark}"' for mark in marks)
    about = f'process == "CarPlayTemplateUIHost" AND ({about})'
    told = simctl(
        *("spawn", UDID, "log", "show", "--start", since, "--style", "compact"),
        *("--predicate", about),
        limit=300,
    )
    lines = [line for line in told.splitlines() if "CarPlayTemplateUIHost[" in line]
    order = [name for line in lines for mark, name in marks.items() if mark in line]
    print("     CarPlay's log:", " > ".join(order) or told[:300])
    # the refusal decides; the line about the start is sometimes missing from a busy Mac's log
    return "refused" in order and order[0] != "screen"


def microphone():
    """Whether Gary's (silent) microphone is open, by his own word; None when it never was."""
    try:
        with open(MICROPHONE) as f:
            return f.read()
    except FileNotFoundError:
        return None


def killed(times):
    """Gary dies while the car shows him, as in a crash. He is there again when he is opened, or
    CarPlay lost him by its own fault, shown by its log. Then his microphone may not be open behind
    the empty screen, and he must be there again when the car connects again, and when he is closed
    from the car's home screen: one of the two each time. An empty screen for any other reason is a
    problem of ours."""
    there = ("Listening", "Paused")  # he listens, and pauses when nobody speaks for a while
    lost = 0
    for n in range(1, times + 1):
        open_gary()
        if not expect("car-14-before", *there, wait=40):
            return
        since = time.strftime("%Y-%m-%d %H:%M:%S")
        if microphone() is None:
            problems.append(
                "he listens, and his microphone was never open: the test measures nothing"
            )
            return
        os.remove(MICROPHONE)
        simctl("terminate", UDID, BUNDLE)
        time.sleep(5)
        open_gary()
        until = time.time() + 20
        text = said(shot("car-15-after"))
        while not any(w in text for w in there) and time.time() < until:
            time.sleep(1)
            text = said(shot("car-15-after"))
        if any(w in text for w in there):
            print(f"ok   killed on the screen, {n}: opened again")
        elif not carplay_lost_it(since):
            problems.append(
                f"killed on the screen, {n}: empty, and not by CarPlay's known fault: {text}"
                f" (microphone: {microphone() or 'never opened'})"
            )
            return
        else:
            lost += 1
            print(f"     the microphone behind the empty screen: {microphone() or 'never opened'}")
            if microphone() is not None:
                problems.append(f"killed on the screen, {n}: he listened behind an empty screen")
                return
            how = "the car connects again" if lost % 2 else "closed from the home screen"
            print(f"LOST killed on the screen, {n}: CarPlay's own fault, {how}")
            if lost % 2:
                disconnect()
                connect()
            else:
                leave()
            open_gary()
            if not expect("car-16-back", *there, wait=40):
                return
        leave()
    if lost:
        print(f"::warning::CarPlay lost Gary's screen {lost} of {times} times he was killed on it")


def expect(name, *any_of, wait=20):
    """A picture that has one of these words on it."""
    until = time.time() + wait
    while True:
        text = said(shot(name))
        if any(w in text for w in any_of):
            print(f"ok   {name}: {text}")
            return True
        if time.time() > until:
            problems.append(f"{name}: wanted {any_of}, the screen says: {text}")
            if len(problems) == 1:  # what CarPlay and the app said of it, once
                about = 'process IN {"Gary", "CarPlayTemplateUIHost", "CarPlay"}'
                told = ("log", "show", "--last", "2m", "--style", "compact", "--predicate", about)
                with open(f"{OUT}/{name}.log", "w") as log:
                    log.write(simctl("spawn", UDID, *told))
            print("FAIL " + problems[-1])
            return False
        time.sleep(1)


def ask(screen):
    """The state that `car-tour` shows, until another is asked for."""
    with open(ASK + ".new", "w") as f:
        f.write(screen)
    os.replace(ASK + ".new", ASK)


def fake(**body):
    request = urllib.request.Request(FAKE + "/v1/_fake", json.dumps(body).encode(), method="POST")
    request.add_header("Authorization", "Bearer ci-fake-token")
    urllib.request.urlopen(request, timeout=5).read()


def main():
    with open("/tmp/click.swift", "w") as f:
        f.write(CLICK)
    sys.stdout.reconfigure(line_buffering=True)
    print(run("swiftc", "/tmp/click.swift", "-o", "/tmp/click", limit=180))
    simctl("install", UDID, APP)
    simctl("privacy", UDID, "grant", "microphone", BUNDLE)
    connect()

    # 1. opened from the car alone: no window on the phone, and not connected to any Gary. A few
    # times, since the app starts and what it shows changes at once
    for n in range(5):
        if not open_gary():
            sys.exit("Gary did not open on the car's screen")
        # the first icon an app asks for on a new simulator takes it up to half a minute (one with a
        # single icon and nothing of Gary was as slow)
        expect("car-1-not-ready", "ready", wait=30 if n else 90)
        leave()

    # 2. every state after another
    ask("starting")
    simctl("launch", UDID, BUNDLE, "-garyDemo", "car-tour")
    time.sleep(4)
    open_gary()
    for name, screen, word in [
        ("car-2-listening", "listening", "Listening"),
        ("car-2-hearing", "hearing", "Listening"),
        ("car-3-thinking", "thinking", "Thinking"),
        ("car-4-speaking", "speaking", "Speaking"),
        ("car-5-paused", "paused", "Paused"),
        ("car-6-no-connection", "offline", "connection"),
        ("car-7-microphone-off", "noMicrophone", "Microphone"),
        # from what stopped the talk back to the state it had: the screen follows
        ("car-7-speaks-again", "speaking", "Speaking"),
        ("car-7-paused-again", "paused", "Paused"),
        ("car-7-speaks-once-more", "speaking", "Speaking"),
    ]:
        ask(screen)
        expect(name, word, wait=40)
    os.remove(ASK)
    leave()

    # 3. the real thing against the fake Gary, with a microphone that hears nothing: it opens
    # listening, End ends it, Talk starts it again, and a quiet car pauses it
    fake(voice="on")
    here = ("-garyURL", FAKE, "-garyToken", "ci-fake-token")
    simctl("launch", UDID, BUNDLE, *here, "-garyDemo", "car-silent")
    time.sleep(6)
    open_gary()
    if expect("car-8-open", "Listening", wait=40):
        # the large button: he talks by hand (the microphone hears nothing), and is done
        press("car-8-open", 0)
        time.sleep(2)
        expect("car-8-talks", "Listening")
        press("car-8-talks", 0)
        expect("car-8-done", "Thinking", "Speaking", "Listening")
        time.sleep(6)
        shot("car-8-open")
        press("car-8-open", 1)
        expect("car-9-ended", "Paused", wait=12)
        press("car-9-ended", 0)
        if expect("car-10-again", "Listening", wait=15):
            expect("car-11-quiet", "Paused", wait=60)
    leave()

    # 4. a Gary that does not answer
    simctl("launch", UDID, BUNDLE, "-garyURL", "http://127.0.0.1:1", "-garyToken", "x")
    time.sleep(6)
    open_gary()
    if expect("car-12-away", "connection", wait=40):
        press("car-12-away", 0)
        time.sleep(1)
        expect("car-13-still-away", "connection", wait=40)
    running = simctl("spawn", UDID, "launchctl", "list")
    if BUNDLE not in running:
        problems.append("Gary is not running any more")
    leave()

    # 5. he dies while the car shows him. CarPlay starts him itself, so what he is started with is
    # kept on the phone
    for key, value in (
        ("garyURL", FAKE),
        ("garyToken", "ci-fake-token"),
        ("garyDemo", "car-silent"),
    ):
        simctl("spawn", UDID, "defaults", "write", BUNDLE, key, value)
    killed(int(os.environ.get("KILLS", "8")))
    fake(voice="off")
    run("screencapture", "-x", f"{OUT}/mac.png")
    print("\n".join(problems) or "all of it as it should be")
    sys.exit(1 if problems else 0)


main()
