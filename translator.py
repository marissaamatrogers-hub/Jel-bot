"""English <-> Jel translation logic (no Discord code here, so it is easy to test).

How it translates English -> Jel:
  * Longest phrase first ("war chief" -> raj-kaal before "war").
  * Jel has no articles or tense, so "a/an/the" and "is/are/was/were..." are dropped.
  * "not X" / "no X" -> o-X  (canon negation prefix, as in o-jel "not Jel").
  * "I <verb>" -> <verb>-sa  (canon first-person verb suffix).
  * Words with no known Jel stay in English, so nothing is made up.
"""
import json
import re
from pathlib import Path

# Word files live in words/, or right next to this file if there's no words/ folder.
WORDS_DIR = Path(__file__).parent / "words"
if not WORDS_DIR.is_dir():
    WORDS_DIR = Path(__file__).parent
CANON_FILE = WORDS_DIR / "canon.json"
TRIBE_FILE = WORDS_DIR / "tribe.json"
FAN_FILE = WORDS_DIR / "fan.json"

DROP = {"a", "an", "the", "of", "is", "are", "am", "was", "were", "be", "been", "being", "will"}
NEGATORS = {"not", "no", "never"}


def _sentence_case(text):
    return re.sub(r"(^|[.!?]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), text.strip())


def _load(path):
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class Dictionary:
    """include_fan=False gives a canon + tribe only dictionary."""

    def __init__(self, include_fan=True):
        self.include_fan = include_fan
        self.reload()

    def reload(self):
        self.canon = _load(CANON_FILE)
        self.tribe = _load(TRIBE_FILE)
        self.fan = _load(FAN_FILE) if self.include_fan else []
        # Load order sets who wins when two words share an English meaning:
        # fan < canon < tribe.
        self.entries = (
            [dict(e, source="fan") for e in self.fan]
            + [dict(e, source="canon") for e in self.canon]
            + [dict(e, source="tribe") for e in self.tribe]
        )
        self.en_to_jel = {}  # english phrase -> entry
        self.jel_to_entry = {}  # jel word -> entry
        for e in self.entries:
            self.jel_to_entry[e["jel"].lower()] = e
            for en in e["english"]:
                self.en_to_jel[en.lower()] = e
        self.max_phrase = max((len(k.split()) for k in self.en_to_jel), default=1)

    # ---------- tribe word management ----------
    def add_tribe_word(self, jel, english, meaning, pos="noun"):
        jel = jel.strip()
        english = [w.strip().lower() for w in english.split(",") if w.strip()]
        self.tribe = [e for e in self.tribe if e["jel"].lower() != jel.lower()]
        self.tribe.append({"jel": jel, "english": english, "pos": pos, "meaning": meaning.strip()})
        self._save_tribe()
        return jel, english

    def remove_tribe_word(self, jel):
        jel = jel.strip().lower()
        before = len(self.tribe)
        self.tribe = [e for e in self.tribe if e["jel"].lower() != jel]
        if len(self.tribe) == before:
            return False
        self._save_tribe()
        return True

    def _save_tribe(self):
        with open(TRIBE_FILE, "w", encoding="utf-8") as f:
            json.dump(self.tribe, f, indent=2, ensure_ascii=False)
        self.reload()

    # ---------- lookups ----------
    def _lookup_en(self, word):
        """Find an English word, trying simple endings (eggs -> egg, hiding -> hide)."""
        if word in self.en_to_jel:
            return self.en_to_jel[word]
        for suffix, repl in (("ies", "y"), ("es", ""), ("s", ""), ("ing", ""), ("ing", "e"),
                             ("ed", ""), ("ed", "e"), ("d", "")):
            if word.endswith(suffix) and len(word) > len(suffix) + 2:
                stem = word[: -len(suffix)] + repl
                if stem in self.en_to_jel:
                    return self.en_to_jel[stem]
        return None

    def find(self, query):
        """Search both directions for /word."""
        q = query.strip().lower()
        if q in self.jel_to_entry:
            return self.jel_to_entry[q]
        return self._lookup_en(q)

    # ---------- English -> Jel ----------
    def to_jel(self, text):
        """Returns (jel_text, key): key is a list of (english, jel_or_None, source)."""
        tokens = re.findall(r"[A-Za-z'\-]+|[^\sA-Za-z]", text)
        out, key = [], []
        i, negate, first_person = 0, False, False

        def flush():
            """A dangling 'no' or 'I' with nothing after it becomes its own word."""
            nonlocal negate, first_person
            for flag, en in ((first_person, "i"), (negate, "no")):
                if flag:
                    e = self.en_to_jel.get("me" if en == "i" else en)
                    word = e["jel"] if e else en.upper() if en == "i" else en
                    out.append(word)
                    key.append((en, e["jel"] if e else None, e["source"] if e else None))
            negate = first_person = False

        while i < len(tokens):
            tok = tokens[i]
            low = tok.lower()
            if not re.match(r"[A-Za-z]", tok):  # punctuation
                flush()
                if out:
                    out[-1] += tok
                i += 1
                continue
            if low in DROP:
                i += 1
                continue
            if low in NEGATORS:
                if negate:
                    flush()
                negate = True
                i += 1
                continue
            if low == "i":
                flush()
                first_person = True
                i += 1
                continue

            # longest English phrase that matches
            entry, used = None, 1
            for n in range(min(self.max_phrase, len(tokens) - i), 0, -1):
                chunk = tokens[i : i + n]
                if not all(re.match(r"[A-Za-z]", t) for t in chunk):
                    continue
                phrase = " ".join(t.lower() for t in chunk)
                found = self.en_to_jel.get(phrase) if n > 1 else self._lookup_en(phrase)
                if found:
                    entry, used = found, n
                    break

            original = " ".join(tokens[i : i + used])
            if entry:
                word = entry["jel"]
                if negate:
                    low_w = word.lower()
                    if low_w.startswith("o-"):
                        word = low_w[2:]  # double negative cancels: not o-nalpa (good) = nalpa
                    elif low_w == "jel":
                        word = "ojel"
                    elif low_w[0] in "aeiou":
                        word = "o-" + low_w  # o-uxith, o-ojel
                    else:
                        word = "o" + low_w  # obeeko
                if first_person:
                    if entry.get("pos") == "verb":
                        word = word + "sa"
                    else:
                        me = self.en_to_jel.get("me")
                        if me:
                            out.append(me["jel"])
                            key.append(("I", me["jel"], me["source"]))
                        else:
                            out.append("I")
                    first_person = False
                out.append(word)
                key.append((original, word, entry["source"]))
            else:
                word = ("not " if negate else "") + original
                if first_person:
                    word = "I " + word
                    first_person = False
                out.append(word)
                key.append((original, None, None))
            negate = False
            i += used

        flush()
        return _sentence_case(" ".join(out)), key

    # ---------- Jel -> English ----------
    def _gloss(self, e):
        return e["english"][0] if e["english"] else e["meaning"].split(";")[0].split("(")[0].strip().rstrip(".").lower()

    def _jel_word(self, w):
        low = w.lower()
        if low in self.jel_to_entry:
            return self._gloss(self.jel_to_entry[low])
        # first-person verb: tsonasa -> "I swim"
        if low.endswith("sa") and low[:-2] in self.jel_to_entry:
            return "I " + self._gloss(self.jel_to_entry[low[:-2]])
        # negation: o-beeko / obeeko -> "not friend"
        for stripped in (low[2:] if low.startswith("o-") else None, low[1:] if low.startswith("o") else None):
            if stripped and stripped in self.jel_to_entry:
                return "not " + self._gloss(self.jel_to_entry[stripped])
        # unknown compound: translate each part
        if "-" in low:
            parts = [self._jel_word(p) for p in low.split("-")]
            if all(parts):
                return "-".join(parts)
        return None

    def to_english(self, text):
        tokens = re.findall(r"[A-Za-z'\-]+|[^\sA-Za-z]", text)
        out, key = [], []
        for tok in tokens:
            if not re.match(r"[A-Za-z]", tok):
                if out:
                    out[-1] += tok
                continue
            en = self._jel_word(tok)
            out.append(en if en else tok)
            key.append((tok, en))
        return _sentence_case(" ".join(out)), key
