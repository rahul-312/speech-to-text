import json

from transcriptions import scripts

HINDI = {"kaise": "कैसे", "ho": "हो", "tum": "तुम", "log?": "लोग?"}
IN = ["So kaise ho tum log?", "Let's start"]


def label(words):
    return [{"w": w, "l": "hi" if w in HINDI else "en", "o": HINDI.get(w, w)} for w in words]


def use(monkeypatch, reply):
    async def fake(words):
        return reply(words)

    monkeypatch.setattr(scripts, "ask", fake)


async def test_rewrites_and_keeps_segments(monkeypatch):
    use(monkeypatch, lambda words: json.dumps(label(words)))
    assert await scripts.fix_scripts(IN) == ["So कैसे हो तुम लोग?", "Let's start"]


async def test_changed_words_are_rejected(monkeypatch):
    use(monkeypatch, lambda words: json.dumps(label(words[1:])))
    assert await scripts.fix_scripts(IN) is None
    use(monkeypatch, lambda words: "not json")
    assert await scripts.fix_scripts(IN) is None


async def test_one_failed_chunk_keeps_its_own_words(monkeypatch):
    monkeypatch.setattr(scripts, "CHUNK_WORDS", 5)
    use(monkeypatch, lambda words: json.dumps(label(words)) if "So" in words else "bad")
    assert await scripts.fix_scripts(IN) == ["So कैसे हो तुम लोग?", "Let's start"]


def test_choose_rejects_wrong_script_or_extra_words():
    assert scripts.choose("ho", {"l": "hi", "o": "हो"}) == "हो"
    assert scripts.choose("ho", {"l": "hi", "o": "ho"}) == "ho"
    assert scripts.choose("main", {"l": "en", "o": "मेन"}) == "main"
    assert scripts.choose("ho", {"l": "hi", "o": "हो गया"}) == "ho"
    assert scripts.choose("banai,", {"l": "hi", "o": "बনाई६"}) == "banai,"
    assert scripts.choose("alag-alag", {"l": "hi", "o": "अलग-अलग"}) == "अलग-अलग"
    assert scripts.choose("hai.", {"l": "hi", "o": "है।"}) == "है।"
