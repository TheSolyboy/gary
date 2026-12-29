"""When a spoken message has ended, from the microphone's level frame by frame: the Python port of
the apps' end-of-speech detector (apps/desktop/src/lib/voiceEnd.ts and GaryKit's VoiceEnd.swift).
The three must not drift: ``tests/voice_ending_cases.json`` holds frames and the events each one
must give, and all three test suites read it (``scripts/voice_ending_cases.py`` writes it).

The daemon does not use this itself. ``scripts/voice_replay.py`` runs it over kept recordings to
say where the apps would have started and ended a message.

The rule. A frame is speech when it is clearly over the room's noise floor. The floor follows the
room, and is never below the quietest level of the last ``room_ms``, so a fan, a car or a phone
whose gain rose stops counting as speech even while a message goes on. Inside a message a frame
also counts only when it is within ``voice_range_db`` of his own voice in that message, so music
or a TV well under his voice does not hold the message open. A message ends after ``end_ms`` with
no speech. A message whose loudest part was never clearly over the room as it is at its end (the
room got louder, nobody spoke) is dropped, as is one with too little speech in it.

The phone also knows whether a frame is speech (GaryKit's SpeechSense, a small model that runs on
the phone; ``scripts/voice_sense.py`` is the same in numpy). Then that decides instead of the noise
floor: a fan, an engine and the road are never speech, however loud or uneven, and a voice barely
over them is. ``tests/voice_speech_cases.json`` holds the cases for it, which the desktop, that has
levels only, does not read.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import asdict, dataclass

# The settings, the same names and values as ENDING in voiceEnd.ts and Ending in VoiceEnd.swift.


@dataclass(frozen=True)
class Ending:
    over_floor_db: float = 13  # a frame is speech when it is this many dB over the floor...
    quietest_db: float = -52  # ...and louder than this at all
    hold_db: float = 5  # once speaking, a frame still counts this many dB lower (hysteresis)
    start_ms: float = 120  # this much speech in a row starts a message
    end_ms: float = 1100  # this much quiet after speech ends it
    least_speech_ms: float = 300  # a message with less speech than this in all is dropped
    longest_ms: float = 120_000  # a message ends at this length whatever
    floor_db: float = -60  # the floor before anything is heard...
    floor_min_db: float = -75  # ...and the range it may move in
    floor_max_db: float = -22
    floor_rise: float = 0.35  # how fast the floor creeps up towards a louder room, per second
    warm_ms: float = 300  # the first this-many ms only listen to the room
    room_ms: float = 2000  # the floor is never below the quietest level of this long...
    steady_ms: float = 1000  # ...nor below a level that has held this long...
    steady_db: float = 8  # ...within this many dB (a fan, a hum: speech is never that even)
    voice_range_db: float = 18  # in a message, a frame this far under his voice is not his speech
    burst_ms: float = 100  # in a message, only this much speech in a row breaks a quiet spell
    voice_rise_ms: float = 150  # his voice's level rises towards a louder frame this fast...
    voice_fall_db: float = 3  # ...and falls this many dB a second towards a quieter one
    lead_ms: float = 600  # a message's recording starts this long before its start was noticed


ENDING = Ending()


@dataclass(frozen=True)
class SpeechTune:
    """How sure the model must be, the same names and values as SpeechTune in VoiceEnd.swift."""

    start: float = 0.5  # a frame is speech when the model is this sure (0 to 1)...
    hold: float = 0.35  # ...and inside a message, this sure


SPEECH = SpeechTune()


def db_of(rms: float) -> float:
    """dB full scale of an RMS level (0..1); silence is -100."""
    return 20 * math.log10(rms) if rms > 1e-5 else -100.0


def rms_of(samples: list[float]) -> float:
    if not samples:
        return 0.0
    return math.sqrt(sum(s * s for s in samples) / len(samples))


class EndOfSpeech:
    def __init__(self, tune: Ending = ENDING) -> None:
        self.tune = tune
        self.floor = tune.floor_db
        self.speaking = False  # a message is being said
        self.voiced_ms = 0.0  # ms of speech since the start
        self.quiet_ms = 0.0  # ms since the last speech, in a message
        self.length_ms = 0.0  # ms since the start
        self.voice = -100.0  # his voice's level in this message
        self.loudest = -100.0  # its highest
        self._run = 0.0
        self._run_top = -100.0
        self._burst = 0.0
        self._warm = 0.0
        self._warm_sum = 0.0
        self._room: deque[tuple[float, float]] = deque()
        self._room_ms = 0.0

    def feed(self, db: float, ms: float, speech: float | None = None) -> str | None:
        """One frame of ``ms`` milliseconds at ``db``: "start", "end", "drop" or None. ``speech``:
        how sure the model is that it is speech, where there is one."""
        t = self.tune
        self._remember(db, ms)
        if self._warm < t.warm_ms:
            # the room: the floor is the average of the first frames
            self._warm += ms
            self._warm_sum += db * ms
            self.floor = _clamp(self._warm_sum / self._warm, t.floor_min_db, t.floor_max_db)
            if speech is None:  # speech is speech from the first moment
                return None
        over = t.over_floor_db - t.hold_db if self.speaking else t.over_floor_db
        if speech is None:
            voiced = db > t.quietest_db and db > self.floor + over
        else:
            voiced = speech >= (SPEECH.hold if self.speaking else SPEECH.start)
        if self.speaking and db <= self.voice - t.voice_range_db:
            voiced = False
        if not voiced:
            self._follow(db, ms)
        # the room as it is now: never below its quietest level of the last room_ms, nor below a
        # level that has held steady for steady_ms
        room = self._span(t.room_ms)
        if room is not None:
            self.floor = max(self.floor, _clamp(room[0], t.floor_min_db, t.floor_max_db))
        steady = self._span(t.steady_ms)
        if steady is not None and steady[1] - steady[0] <= t.steady_db:
            self.floor = max(self.floor, _clamp(steady[0], t.floor_min_db, t.floor_max_db))
        if not self.speaking:
            if voiced:
                self._run += ms
                self._run_top = max(self._run_top, db)
            else:
                self._run = 0.0
                self._run_top = -100.0
            if self._run >= t.start_ms:
                self.speaking = True
                self.voiced_ms = self._run
                self.quiet_ms = 0.0
                self.length_ms = self._run
                self.voice = self.loudest = self._run_top
                self._burst = self._run
                return "start"
            return None
        self.length_ms += ms
        if voiced:
            self.voiced_ms += ms
            self._burst += ms
            # his voice breaks a quiet spell at once; a weaker sound (a beat under it, a click)
            # only when it goes on for a moment
            strong = db > self.voice - t.voice_range_db / 2
            self.quiet_ms = 0.0 if strong or self._burst >= t.burst_ms else self.quiet_ms + ms
            if self.voice <= -100:
                self.voice = db
            elif db > self.voice:
                self.voice += (db - self.voice) * min(1.0, ms / t.voice_rise_ms)
            else:
                self.voice = max(db, self.voice - t.voice_fall_db * ms / 1000)
            self.loudest = max(self.loudest, self.voice)
        else:
            self._burst = 0.0
            self.quiet_ms += ms
        if self.quiet_ms >= t.end_ms or self.length_ms >= t.longest_ms:
            heard = self.voiced_ms >= t.least_speech_ms
            clear = speech is not None or self.loudest > self.floor + t.over_floor_db - t.hold_db
            self.reset()
            return "end" if heard and clear else "drop"
        return None

    def begin(self) -> None:
        """He is already talking (he talked over Gary): a message has started."""
        t = self.tune
        self.speaking = True
        self.voiced_ms = t.start_ms
        self.quiet_ms = 0.0
        self.length_ms = t.start_ms
        self.voice = self.loudest = -100.0  # learnt from his next frames
        self._run = 0.0
        self._burst = t.start_ms
        self._warm = t.warm_ms

    def enough(self) -> bool:
        return self.voiced_ms >= self.tune.least_speech_ms

    def reset(self) -> None:
        """Forget the message (the floor is kept: it is the room)."""
        self.speaking = False
        self.voiced_ms = 0.0
        self.quiet_ms = 0.0
        self.length_ms = 0.0
        self.voice = -100.0
        self.loudest = -100.0
        self._run = 0.0
        self._run_top = -100.0
        self._burst = 0.0

    def _remember(self, db: float, ms: float) -> None:
        self._room.append((db, ms))
        self._room_ms += ms
        keep = max(self.tune.room_ms, self.tune.steady_ms)
        while len(self._room) > 1 and self._room_ms - self._room[0][1] >= keep:
            self._room_ms -= self._room.popleft()[1]

    def _span(self, ms: float) -> tuple[float, float] | None:
        """The quietest and loudest of the newest frames that make up ``ms``, or None while fewer
        than that were heard."""
        low, high, seen = 100.0, -200.0, 0.0
        for db, length in reversed(self._room):
            low, high = min(low, db), max(high, db)
            seen += length
            if seen >= ms:
                return low, high
        return None

    def _follow(self, db: float, ms: float) -> None:
        """The floor drops to a quieter frame at once and creeps up towards a louder room."""
        t = self.tune
        level = _clamp(db, t.floor_min_db, t.floor_max_db)
        if level < self.floor:
            self.floor = level
        else:
            self.floor += (level - self.floor) * min(1.0, t.floor_rise * ms / 1000)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def settings() -> dict[str, float]:
    """The detector's settings, as the apps' trace names them."""
    return asdict(ENDING)
