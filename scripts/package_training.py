"""Package only the engine source and configuration for offline notebook runs."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
FILES = (
    "__init__.py",
    "audio.py",
    "augmentation.py",
    "beam.py",
    "config.py",
    "data.py",
    "evaluation.py",
    "format.json",
    "languages.json",
    "live.py",
    "model.py",
    "streaming.py",
    "tokenizer.py",
    "training.py",
)


def package(destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(destination, "w", compression=ZIP_DEFLATED) as archive:
        for name in FILES:
            relative = Path("speech_engine") / name
            archive.write(ROOT / relative, relative.as_posix())


if __name__ == "__main__":
    output = ROOT / "asr_artifacts" / "speech-engine.zip"
    package(output)
    print(output)
