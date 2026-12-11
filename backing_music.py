"""Original instrumental beds for local preview and dialogue-aware mixing."""

from dataclasses import dataclass
from functools import lru_cache
import io
import wave

import numpy as np


@dataclass(frozen=True)
class Track:
    bpm: int
    chords: tuple
    pad: float
    pluck: float
    bass: float
    rhythm: float
    decays: float
    subdivision: float


TRACKS = {
    "calm": Track(66, ((48, 55, 60, 64), (45, 52, 57, 60), (41, 48, 55, 57), (43, 50, 55, 62)), .68, .25, .12, 0., 1.2, 1.),
    "pulse": Track(105, ((45, 52, 60), (43, 50, 55), (41, 48, 57), (40, 47, 55)), .18, .55, .40, .50, .19, .5),
    "documentary": Track(76, ((50, 57, 60, 64), (46, 53, 57, 60), (48, 55, 60, 62), (45, 52, 55, 60)), .60, .24, .16, .08, .45, 1.),
    "piano": Track(72, ((48, 55, 64, 67), (43, 50, 59, 62), (45, 52, 60, 64), (41, 48, 57, 60)), .10, .76, .20, 0., .75, .5),
    "acoustic": Track(96, ((43, 55, 59, 62), (48, 55, 60, 64), (45, 52, 57, 60), (50, 54, 57, 62)), .09, .65, .19, .12, .35, 1/3),
    "lofi": Track(80, ((50, 53, 57, 60), (43, 53, 57, 59), (48, 52, 55, 59), (45, 48, 55, 59)), .29, .48, .29, .26, .29, .5),
    "cinematic": Track(56, ((38, 45, 53, 60), (34, 41, 48, 57), (36, 43, 50, 55), (33, 40, 48, 53)), .69, .16, .41, .23, .30, 1.),
    "minimal": Track(60, ((50, 57, 62), (47, 54, 59), (43, 50, 57), (45, 52, 62)), .35, .57, .12, 0., 1.65, 2.),
}
MUSIC_PRESETS = ("none", *TRACKS)


def oscillator(note, t):
    return 2 * np.pi * (440.0 * 2 ** ((note - 69) / 12.0)) * t


def attack(age, seconds):
    return np.clip(age / seconds, 0, 1)


class Music:
    """Keep source channels intact and lower a stereo bed during audible dialogue."""

    def __init__(self, preset, rate, length, *, gain=.13):
        self.preset = preset
        self.track = TRACKS[preset]
        self.rate = rate
        self.length = length
        self.position = 0
        self.level = gain
        self.gain = gain

    def texture(self, t):
        p = self.track
        beat_span = 60 / p.bpm
        beat = t / beat_span
        bars = (beat // 4).astype(int)
        bed = np.zeros((len(t), 2), np.float32)
        for bar in np.unique(bars):
            section = bars == bar
            time = t[section]
            chord = p.chords[bar % len(p.chords)]
            previous = p.chords[(bar - 1) % len(p.chords)]
            ramp = np.clip((time - bar * 4 * beat_span) / .38, 0, 1)
            for channel, direction in enumerate((-1, 1)):
                def voicing(notes):
                    phase = [oscillator(note + direction * .045 * (-1)**i, time) for i, note in enumerate(notes)]
                    return sum(.8 * np.sin(z) + .13 * np.sin(2*z) + .07*np.sin(3*z) for z in phase) / len(notes)

                bed[section, channel] += p.pad * (ramp * voicing(chord) + (1 - ramp) * voicing(previous))

        # Add the note from the latest and previous grid positions so ringing notes
        # decay across the next attack rather than clicking at the grid boundary.
        subdivision = beat / p.subdivision
        step = np.floor(subdivision).astype(int)
        for earlier in (0, 1):
            start = step - earlier
            starts_at = start.astype(np.float64) * beat_span * p.subdivision
            if self.preset == "lofi":
                starts_at += np.where(start % 2 == 1, .055, 0)
            age = t - starts_at
            active = (age >= 0) & (start >= 0)
            for number in np.unique(start[active]):
                mask = active & (start == number)
                note_time = age[mask]
                chord = p.chords[int(number * p.subdivision / 4) % len(p.chords)]
                order = (0, 2, 1, 3, 2, 1, 3, 1)
                note = chord[order[number % len(order)] % len(chord)] + 12
                phase = oscillator(note, note_time)
                # Felt piano has several bright partials with independent decay.
                bright = .36 if self.preset in ("piano", "acoustic") else .14
                hit = (.72 * np.sin(phase) + bright * np.sin(phase * 2.003) * np.exp(-note_time * 7)
                       + .09 * np.sin(phase * 3.006) * np.exp(-note_time * 14))
                hit *= p.pluck * (.76 + .22 * (number % 3 == 0)) * attack(note_time, .012) * np.exp(-note_time/p.decays)
                hit *= attack((number + 2) * p.subdivision * beat_span - t[mask], .085)
                pan = .22 * (-1 if number % 4 in (0, 3) else 1)
                bed[mask, 0] += hit * (1-pan)
                bed[mask, 1] += hit * (1+pan)

        if p.bass or p.rhythm:
            beat_group = np.floor(beat).astype(int)
            age = t - beat_group*beat_span
            for quarter in np.unique(beat_group):
                mask = beat_group == quarter
                root = p.chords[(quarter//4) % len(p.chords)][0] - 12
                note = np.sin(oscillator(root, age[mask]))
                pulse = note * attack(age[mask], .035) * attack(beat_span-age[mask], .065) * np.exp(-age[mask]*5) * p.bass
                beat_volume = 1. if quarter % 4 == 0 else .45
                bed[mask, :] += pulse[:, None] * beat_volume
            kick = np.sin(2*np.pi*(50*age - 1.9*np.expm1(-age*30))) * attack(age,.009) * np.exp(-age*24)
            brushed = np.sin(2*np.pi*t*3891) * np.sin(2*np.pi*t*9203) * attack(age,.012) * np.exp(-age*55)
            rhythm = np.where(beat_group % 2 == 0, kick, .39 * brushed)
            bed += rhythm[:, None] * p.rhythm
        return bed

    def mix(self, pcm):
        rate = self.rate
        step = rate // 25
        for left in range(0, len(pcm), step):
            block = pcm[left:left + step]
            t = (self.position + left + np.arange(len(block))) / rate
            dry = block.astype(np.float32) / 32768
            speech = float(np.sqrt(np.mean(dry * dry)))
            target = self.level * (1 - .82 * min(1, speech / .034))
            next_gain = self.gain + (target - self.gain) * (.57 if target < self.gain else .065)
            gain = np.linspace(self.gain, next_gain, len(block), endpoint=False)
            self.gain = next_gain
            fade = np.clip(np.minimum(t / .48, (self.length / rate - t) / .64), 0, 1)
            added = self.texture(t) * (gain * fade)[:, None]
            peak = np.max(np.abs(added), axis=1, keepdims=True)
            pcm[left:left+len(block)] = np.clip(np.rint((dry * (1 - peak) + added) * 32767), -32768, 32767).astype("<i2")
        self.position += len(pcm)
        return pcm


@lru_cache(maxsize=len(TRACKS))
def music_preview(preset):
    rate = 24000
    length = rate * 7
    pcm = Music(preset, rate, length, gain=.23).mix(np.zeros((length, 2), dtype="<i2"))
    output = io.BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setparams((2, 2, rate, 0, "NONE", "not compressed"))
        audio.writeframes(pcm.tobytes())
    return output.getvalue()
