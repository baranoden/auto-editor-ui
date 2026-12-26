"""Fits Whisper's approximate word times to where speech is actually heard.

Whisper often places the first words after a pause inside the pause. This picks, for the
words in order, the starts and ends that best agree with three things: words sit on sound,
their length suits their spelling, and they stay near Whisper's own times.
"""
import math

STEP = 0.04      # seconds per frame
REACH = 3.2      # how far a word may move from Whisper's time, in seconds
FAINT, FULL = 5, 12  # times the background level that counts as no speech, and as certain speech
LONGEST = 1.6    # longest single word, in seconds


def speech_threshold(levels):
    """Loudness that separates speech from background, never above auto-editor's default of 4%."""
    if not levels:
        return 0.04
    return max(0.005, min(0.04, 0.2 * sorted(levels)[int(len(levels) * 0.95)]))


def _voice(levels, rate, loud):
    """How much each frame sounds like speech, 0 to 1. Music and noise between sentences can
    pass the threshold too; judged against the recording's own background they count for less.
    A clean recording has next to no background, so there every audible frame counts fully."""
    background = max(sorted(levels)[len(levels) // 10], 1e-6)
    out = []
    for i, x in enumerate(loud):
        part = levels[int(i * STEP * rate):max(int(i * STEP * rate) + 1, int((i + 1) * STEP * rate))] or [0]
        out.append(min(1.0, max(0.0, (max(part) / background - FAINT) / (FULL - FAINT))) if x else 0.0)
    return out


def _speech_mask(levels, rate, threshold):
    total = math.ceil(len(levels) / rate / STEP)
    loud = [max(levels[int(i * STEP * rate):max(int(i * STEP * rate) + 1, int((i + 1) * STEP * rate))] or [0])
            >= threshold for i in range(total)]
    # Gaps under 0.12 s are consonants, not pauses
    i = 0
    while i < total:
        if loud[i]:
            i += 1
            continue
        j = i
        while j < total and not loud[j]:
            j += 1
        if 0 < i and j < total and (j - i) * STEP < 0.12:
            loud[i:j] = [True] * (j - i)
        i = j
    return loud


def _weight(text):
    """Rough spoken length in letters; a digit is read out as a whole word."""
    return 1.5 + sum(4 if c.isdigit() else 1 for c in text if c.isalnum())


def fit_words(words, levels, rate):
    """words: [{"start", "end", "text"}] in seconds. Returns new dicts with corrected times."""
    if not words or not levels:
        return words
    loud = _speech_mask(levels, rate, speech_threshold(levels))
    total = len(loud)
    count, voice = [0], [0.0]  # running totals: audible frames, and how speech-like they are
    for x, v in zip(loud, _voice(levels, rate, loud)):
        count.append(count[-1] + x)
        voice.append(voice[-1] + v)
    spoken = sum(max(0, count[min(total, int(w["end"] / STEP))] - count[min(total, int(w["start"] / STEP))])
                 for w in words) * STEP
    per_letter = min(0.11, max(0.045, spoken / sum(_weight(w["text"]) for w in words)))
    reach, longest = int(REACH / STEP), int(LONGEST / STEP)
    inf = float("inf")
    prev = {0: 0.0}  # end frame of the previous word -> cost
    trail = []
    pause_cost = join_cost = 0.0  # price of a pause, or of no pause, before the next word
    for w in words:
        guess = min(total - 1, int(w["start"] / STEP))
        lo, hi = max(0, guess - reach), min(total - 1, guess + reach)
        expected = _weight(w["text"]) * per_letter / STEP
        length_cost = [inf] + [0.3 * math.log(d / expected) ** 2 for d in range(1, longest + 1)]
        ends = sorted(prev)
        now, back = {}, {}
        k, best, best_end = 0, inf, None
        for a in range(lo, hi + 1):
            # Cheapest previous end before this start; sound left uncovered in between costs
            while k < len(ends) and ends[k] < a:
                c = prev[ends[k]] - 4 * STEP * voice[ends[k]] + pause_cost
                if c < best:
                    best, best_end = c, ends[k]
                k += 1
            cost, end = best + 4 * STEP * voice[a], best_end
            if prev.get(a, inf) + join_cost < cost:
                cost, end = prev[a] + join_cost, a
            if end is None or not loud[a]:
                continue
            cost += 0.06 * abs(a - guess) * STEP
            for d in range(1, min(longest, total - a) + 1):
                c = cost + length_cost[d] + 6 * STEP * (d - count[a + d] + count[a])
                if c < now.get(a + d, inf):
                    now[a + d], back[a + d] = c, (a, end)
        if not now:
            return words  # nothing audible within reach: keep Whisper's times
        trail.append(back)
        prev = now
        last = w["text"].rstrip("\"'”’)")[-1:]
        pause_cost = 0.0 if last and last in ".,!?…:;" else 0.12
        join_cost = 0.35 if last and last in ".!?…" else 0.12 if last and last in ",:;" else 0.0
    end = min(prev, key=prev.get)
    fitted = []
    for w, back in zip(reversed(words), reversed(trail)):
        start, before = back[end]
        fitted.append({**w, "start": round(start * STEP, 3), "end": round(end * STEP, 3)})
        end = before
    return fitted[::-1]


def trim_cues(cues, levels, rate):
    """Moves the edges of whole-line cues off the silence they start or end in."""
    if not levels:
        return cues
    loud = _speech_mask(levels, rate, speech_threshold(levels))
    out = []
    for c in cues:
        a, b = int(c["start"] / STEP), min(len(loud), math.ceil(c["end"] / STEP))
        first = next((i for i in range(a, b) if loud[i]), a)
        last = next((i for i in range(b - 1, first, -1) if loud[i]), b - 1)
        keep = (last + 1 - first) * STEP >= 0.2
        out.append({**c, "start": max(c["start"], first * STEP), "end": min(c["end"], (last + 1) * STEP)}
                   if keep else c)
    return out
