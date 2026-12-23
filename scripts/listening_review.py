"""Create a local, read-only listening page beside a staged review.jsonl."""

import argparse
import json
from html import escape
from pathlib import Path
from urllib.parse import quote

from speech_engine.config import RATE
from speech_engine.data import inspect_audio


def generate(labels: Path):
    root = labels.resolve().parent
    cards = []
    with labels.open(encoding="utf-8-sig") as source:
        for number, line in enumerate(source, 1):
            row = json.loads(line)
            path = (root / row["path"]).resolve()
            if not path.is_relative_to(root) or path.suffix.lower() != ".wav":
                raise ValueError(f"Invalid WAV path on line {number}")
            samples, digest = inspect_audio(path)
            if digest != row["pcm_sha256"]:
                raise ValueError(f"Changed audio on line {number}")
            flags = ", ".join(row.get("flags", []))
            relative = path.relative_to(root).as_posix()
            speaker = row.get("speaker") or "Unknown speaker"
            cards.append(
                (
                    not flags,
                    f"""
<article>
<strong>Line {number} · {escape(row["split"])} · {samples / RATE:.2f} s</strong>
<b>{escape(flags)}</b>
<div>{escape(speaker)} · {escape(relative)}</div>
<p>{escape(row["text"])}</p>
<audio controls preload="none" src="./{quote(relative)}"></audio>
</article>""",
                )
            )
    if not cards:
        raise ValueError("Empty review file")
    cards.sort(key=lambda pair: pair[0])
    output = root / "listen.html"
    with output.open("x", encoding="utf-8") as page:
        page.write(f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Listening review</title>
<style>
body {{max-width:46rem;margin:2rem auto;padding:0 1rem;font:1rem/1.6 system-ui;color:#142d38}}
article {{border-top:1px solid #bdced4;padding:1rem 0;overflow-wrap:anywhere}}
article p {{font-size:1.2rem}} div {{color:#42606e}} b {{color:#a33308}}
audio {{width:100%}}
</style><h1>Listening review · {len(cards)} clips</h1>
<p>Flagged clips appear first. Check spoken words, clipping and missing audio.
Line numbers refer to review.jsonl. Listening here leaves permissions unchanged.</p>
""")
        for _, card in cards:
            page.write(card)
        page.write("</html>")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("labels", type=Path)
    print(generate(parser.parse_args().labels))
