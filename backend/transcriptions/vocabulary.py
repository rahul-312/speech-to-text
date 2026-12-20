"""Common words in the script we want: Hindi in Devanagari, English in Latin.

Gemini follows these spellings, so mixed speech comes out as "So कैसे हो तुम लोग?".
Google recommends about 100 terms.
"""

HINDI = """
मैं मैंने मुझे मेरा हम तुम तुम्हें आप यह वह क्या कैसे कहाँ कब क्यों कौन है हैं हूँ हो
था थे थी और लेकिन या अगर तो कि फिर अब कल आज यार भाई लोग नहीं हाँ अच्छा ठीक बहुत बात
""".split()

ENGLISH = """
so but because and then okay actually please sorry thanks start let's what how this that
office meeting call time phone message market movie interview project report manager team
problem question exam school college class job work home bus train ticket doctor hospital
email laptop computer mobile internet online video photo game party plan weekend
""".split()

VOCABULARY = HINDI + ENGLISH
