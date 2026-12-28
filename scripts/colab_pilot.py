"""Prepare a bounded Colab pilot. Only the runtime stores the source audio."""

import json
from collections import Counter

from scripts.indicvoices_corpus import import_corpus
from scripts.indicvoices_pilot import eligible
from scripts.stage_librispeech import stage
from speech_engine.data import build, inspect_audio, normalize, read_labels


def prepare_labels(root, english_basis=""):
    """Rebuild the same training manifest on a fresh runtime."""
    root.mkdir(parents=True, exist_ok=True)
    hi = root / "hi"
    en = root / "en"
    if not hi.exists():
        import_corpus(hi, train_seconds=1800, validation_seconds=180, scan=5000)
    rows = []
    for row in read_labels(hi / "labels.jsonl"):
        if row["language"] != "hi" or row["split"] == "test":
            continue
        row["path"] = "hi/" + row["path"]
        rows.append(row)
    if english_basis.strip():
        if not en.exists():
            stage(en, per_speaker=60, pilot_only=True)
        texts = {}
        with (en / "review.jsonl").open(encoding="utf8") as stream:
            for row in map(json.loads, stream):
                if row["split"] == "test":
                    continue
                text = normalize(row["text"].lower())
                samples, digest = inspect_audio(en / row["path"])
                if digest != row["pcm_sha256"]:
                    raise ValueError("English audio changed")
                if (
                    not eligible(samples, text)
                    or texts.get(text, row["split"]) != row["split"]
                ):
                    continue
                texts[text] = row["split"]
                rows.append(
                    {
                        **row,
                        "path": "en/" + row["path"],
                        "text": text,
                        "consent": True,
                        "permitted_uses": row["permitted_uses"] + ". " + english_basis,
                    }
                )
    groups = Counter((r["language"], r["split"]) for r in rows)
    for lang in ["hi", "en"] if english_basis.strip() else ["hi"]:
        if not all(groups[lang, split] for split in ("train", "validation")):
            raise ValueError(f"Missing training or validation clips for {lang}")
    labels = root / "labels.jsonl"
    content = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    if labels.exists() and labels.read_text("utf8") != content:
        raise ValueError("Dataset changed. Start a fresh run directory.")
    if not labels.exists():
        labels.write_text(content, encoding="utf8")
    if not (root / "v1").exists():
        build(labels, root / "v1")
    for key, count in sorted(groups.items()):
        group = [r for r in rows if (r["language"], r["split"]) == key]
        print(
            *key,
            count,
            "clips,",
            len({r["speaker"] for r in group}),
            "speakers,",
            round(sum(r["duration_s"] for r in group) / 60, 2),
            "minutes",
        )
    return labels
