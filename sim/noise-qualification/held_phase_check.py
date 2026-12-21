"""Source-only +10 kHz check for the 24 MHz planted records in section 13.

Run from the repository root with PYTHONPATH=sim. Evaluate each deterministic
stream on its native sample grid, before the phase filter or clock modulator.
"""
import math
from statistics import correlation, mean, stdev

from harness import noise


def record_errors_db(stream: int) -> tuple[float, float]:
    nt = 4e-9
    start = round(220e-6 / nt)  # 22 discarded samples on the 100 kHz baseband grid
    length = round(1.51e-3 / nt)
    window = noise._hann(length)
    powers = []
    for segment in range(42):
        first = start + segment * length
        values = [noise.held_sample(i, stream) for i in range(first, first + length)]
        powers.append(noise._segment_psd(noise._detrend(values), window, 1 / nt, noise.OFFSET))
    # Relative to the nominal one-sided source PSD for NA=1.
    nominal = noise.trnoise_psd(1.0, nt)
    return 10 * math.log10(mean(powers[:22]) / nominal), 10 * math.log10(mean(powers) / nominal)


if __name__ == "__main__":
    for first in (0, 1_000_000):
        indices = range(first, first + 60_000)
        print("stream 0 lag 939665 correlation", first, correlation(
            [noise.held_sample(i) for i in indices],
            [noise.held_sample(i + 939_665) for i in indices]))
    levels = []
    for stream in range(noise.HELD_SOURCES):
        levels.append(record_errors_db(stream))
        print("stream", stream, "34/64 ms error (dB)", *levels[-1], flush=True)
    print("across-stream sample SD (dB)", *(stdev(column) for column in zip(*levels)))
