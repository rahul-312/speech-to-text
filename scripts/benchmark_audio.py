"""Run from the repository root with python -m scripts.benchmark_audio."""

import argparse
import csv
import platform
import statistics
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter_ns

import numpy as np

from speech_engine.audio import FeatureStream
from speech_engine.config import (
    BINS,
    HOP,
    RATE,
    SAMPLE_BYTES,
    SAMPLES_PER_CHUNK,
    WINDOW,
)

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "performance"
HISTORY = OUT / "history.csv"
DURATIONS = (1, 10, 60, 540)
REPEATS = 5


def measure(chunks):
    """Time only extraction, including the final flush in the total."""
    stream = FeatureStream()
    timings = []
    frames = 0
    for chunk in chunks:
        start = perf_counter_ns()
        batch = stream.push(chunk)
        timings.append(perf_counter_ns() - start)
        frames += len(batch)
    start = perf_counter_ns()
    tail = stream.finish()
    flush = perf_counter_ns() - start
    frames += len(tail)
    samples = sum(map(len, chunks)) // SAMPLE_BYTES
    expected = 1 + max(0, (samples - WINDOW + HOP - 1) // HOP)
    if frames != expected or tail.shape[1] != BINS:
        raise ValueError(f"Incorrect output for {samples} samples")
    return frames, (sum(timings) + flush) / 1e6, timings


def benchmark():
    # Repeat the same seeded second of synthetic PCM for every run.
    pcm = np.random.default_rng(42).integers(-8000, 8001, RATE, dtype="<i2").tobytes()
    size = SAMPLES_PER_CHUNK * SAMPLE_BYTES
    second = [pcm[i : i + size] for i in range(0, len(pcm), size)]
    measure(second * 2)
    for seconds in DURATIONS:
        totals, pushes = [], []
        for _ in range(REPEATS):
            frames, total, timings = measure(second * seconds)
            totals.append(total)
            pushes.extend(timings)
        median = statistics.median(totals)
        p50, p95 = np.percentile(pushes, [50, 95]) / 1000
        yield {
            "audio_s": seconds,
            "messages": seconds * len(second),
            "frames": frames,
            "median_ms": round(median, 4),
            "p50_us": round(p50, 2),
            "p95_us": round(p95, 2),
            "rtf": round(median / (seconds * 1000), 8),
            "speed_x": round(seconds * 1000 / median, 1),
        }


def chart(rows):
    """Two independent zero-based scales, with numeric labels for every bar."""
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="920" height="338" viewBox="0 0 920 338">',
        "<title>Log-Mel extraction time and per-message latency</title>",
        '<rect width="920" height="338" rx="16" fill="#f4f8fa"/>',
        '<g font-family="Segoe UI, Arial, sans-serif" font-size="15" fill="#183246">',
    ]
    for x, title in [
        (24, "Audio"),
        (113, "Median total · ms"),
        (504, "Per 100 ms message · µs"),
    ]:
        svg.append(f'<text x="{x}" y="38" font-weight="bold">{title}</text>')
    maxima = [max(float(r[key]) for r in rows) for key in ("median_ms", "p95_us")]
    for i, row in enumerate(rows):
        y = 80 + i * 61
        svg.append(f'<text x="24" y="{y + 5}">{row["audio_s"]} s</text>')
        for key, x, dy, color, scale in [
            ("median_ms", 113, 0, "#116c59", maxima[0]),
            ("p50_us", 504, -11, "#285da8", maxima[1]),
            ("p95_us", 504, 11, "#a64a13", maxima[1]),
        ]:
            value = float(row[key])
            width = 276 * value / scale
            svg.append(
                f'<rect x="{x}" y="{y + dy - 7}" width="{width:.2f}" height="14" fill="{color}"/>'
            )
            svg.append(
                f'<text x="{x + width + 8:.2f}" y="{y + dy + 5}">{value:.2f}</text>'
            )
    svg.extend(
        [
            '<text x="24" y="316">Five runs per duration · lower is faster</text>',
            '<text x="504" y="316" fill="#285da8">■ Median (p50)</text>',
            '<text x="666" y="316" fill="#a64a13">■ 95th percentile (p95)</text>',
            "</g></svg>",
        ]
    )
    (OUT / "timings.svg").write_text("\n".join(svg) + "\n", encoding="utf-8")


def report():
    with HISTORY.open(encoding="utf-8") as f:
        history = list(csv.DictReader(f))
    rows = history[-len(DURATIONS) :]
    chart(rows)
    last = rows[-1]
    lines = [
        "### Latest extractor benchmark",
        "",
        (
            f"{last['utc']} UTC · engine revision `{last['revision']}` · {last['machine']} · "
            f"{last['os']} · Python {last['python']} · NumPy {last['numpy']}"
        ),
        "",
        "![Median extraction time and message timing by audio duration](docs/performance/timings.svg)",
        "",
        "| Audio (s) | Messages | Frames | Median total (ms) | p50 (µs) | p95 (µs) | RTF | Speed |",
        "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in rows:
        lines.append(
            f"| {r['audio_s']} | {r['messages']} | {r['frames']} | {r['median_ms']} "
            f"| {r['p50_us']} | {r['p95_us']} | {r['rtf']} | {r['speed_x']}× |"
        )
    lines += [
        "",
        "### One-minute reference over time",
        "",
        "Compare runs on the same machine under similar load. Lower times are better.",
        "",
        "| UTC | Revision | Machine | Median total (ms) | p95 (µs) | Speed |",
        "| --- | --- | --- | ---: | ---: | ---: |",
    ]
    for r in reversed(history):
        if r["audio_s"] == "60":
            lines.append(
                f"| {r['utc']} | `{r['revision']}` | {r['machine']} | "
                f"{r['median_ms']} | {r['p95_us']} | {r['speed_x']}× |"
            )
    readme = ROOT / "README.md"
    start = "<!-- benchmark:start -->"
    end = "<!-- benchmark:end -->"
    before, _, rest = readme.read_text(encoding="utf-8").partition(start)
    _, marker, after = rest.partition(end)
    if not marker:
        raise ValueError("Missing benchmark markers in README.md")
    block = "\n".join([start, "", *lines, "", end])
    readme.write_text(before + block + after, encoding="utf-8", newline="\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--machine", help="Short CPU label for the public results table"
    )
    parser.add_argument(
        "--render", action="store_true", help="Rebuild charts without timing"
    )
    args = parser.parse_args()
    if args.render:
        report()
        return
    if not args.machine:
        parser.error("Provide --machine with a CPU label")
    git = ["git", "-c", f"safe.directory={ROOT.as_posix()}", "-C", str(ROOT)]
    dirty = subprocess.check_output(
        [*git, "status", "--porcelain", "--", "speech_engine"]
    )
    env = {
        "utc": datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S"),
        "revision": subprocess.check_output(
            [*git, "rev-parse", "--short", "HEAD"], text=True
        ).strip()
        + ("-modified" if dirty else ""),
        "machine": args.machine,
        "os": f"{platform.system()} {platform.release()} {platform.machine()}",
        "python": platform.python_version(),
        "numpy": np.__version__,
        "repeats": REPEATS,
    }
    results = [env | row for row in benchmark()]
    OUT.mkdir(parents=True, exist_ok=True)
    with HISTORY.open("a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=results[0].keys(), lineterminator="\n")
        if not f.tell():
            writer.writeheader()
        writer.writerows(results)
    report()
    print(ROOT / "README.md")


if __name__ == "__main__":
    main()
