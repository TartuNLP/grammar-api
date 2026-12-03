"""
Positions and error types of the corrections of a sentence, for the `changes` of the /v2 response.

A GED entry ("käändevorm: #3 #4 koolis -> kooli") gives the corrected token range of the original sentence,
the original and the corrected text and an Estonian error class. The corrected sentence positions are found
by aligning the words of the two sentences.
"""
import difflib
import logging
import re
from dataclasses import dataclass
from typing import Optional, Tuple

from estnltk import Text

LOGGER = logging.getLogger(__name__)

GED_ENTRY = re.compile(r'^\s*([^:]+):\s*#(\d+)\s+#(\d+)\s+(.*?)\s*->\s*(.*?)\s*$')
QUOTES = re.compile(r"['\"“”„‟‹›‘’«»]")
EMPTY_SIDE = "''"

# Error classes of the GED model (see ged_prelim_diff.veadloetavaks) -> error_type codes. Combined classes
# ("käändevorm ja õigekiri") get the codes of their parts joined by "+" ("case_error+spelling").
ERROR_TYPES = {
    "puuduv sõna": "missing_word",
    "liigne sõna": "extra_word",
    "sõnavalik": "word_choice",
    "käändevorm": "case_error",
    "tegusõna vorm": "verb_form",
    "õigekiri": "spelling",
    "algustäht": "capitalization",
    "sõnajärg": "word_order",
    "kokku-lahkukirjutus": "word_boundary",
    "puuduv kirjavahemärk": "missing_punctuation",
    "liigne kirjavahemärk": "extra_punctuation",
    "vale kirjavahemärk": "wrong_punctuation",
    "asendus": "replacement",
    "puuduv": "missing",
    "liigne": "extra",
}
UNKNOWN_ERROR_TYPE = "other"


def error_type(error_class: str) -> str:
    codes = []
    for part in re.split(r",\s*|\s+ja\s+", error_class.strip().lower()):
        code = ERROR_TYPES.get(part.strip())
        if code is None:
            LOGGER.warning(f"Unknown error class: {error_class!r}")
            return UNKNOWN_ERROR_TYPE
        if code not in codes:
            codes.append(code)
    return "+".join(codes) or UNKNOWN_ERROR_TYPE


@dataclass
class GEDEntry:
    error_class: str
    token_start: int
    token_end: int
    original_text: str
    corrected_text: str


def parse_entry(entry: str) -> Optional[GEDEntry]:
    """'käändevorm: #3 #4 koolis -> kooli' -> GEDEntry; empty side may be written as ''."""
    match = GED_ENTRY.match(entry)
    if not match:
        return None
    error_class, start, end, original, corrected = match.groups()

    def side(text: str) -> str:
        return "" if not QUOTES.sub("", text).strip() else text.strip()

    return GEDEntry(error_class.strip(), int(start), int(end), side(original), side(corrected))


@dataclass
class Location:
    token_start: int
    token_end: int
    char_start_original: int
    char_end_original: int
    char_start_corrected: int
    char_end_corrected: int


def format_entry(entry: GEDEntry, location: Location) -> str:
    """The entry as GED writes it ('käändevorm: #3 #4 koolis -> kooli'), with the token range it was placed at."""
    return (f"{entry.error_class}: #{location.token_start} #{location.token_end} "
            f"{entry.original_text or EMPTY_SIDE} -> {entry.corrected_text or EMPTY_SIDE}")


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _is_punctuation(text: str) -> bool:
    return bool(text.strip()) and not any(char.isalnum() for char in text)


class Words:
    def __init__(self, text: str):
        words = Text(text).tag_layer('words').words
        self.spans = [(word.start, word.end) for word in words]
        self.texts = [text[start:end] for start, end in self.spans]

    def __len__(self) -> int:
        return len(self.spans)

    def joined(self, start: int, end: int) -> str:
        return _squash("".join(self.texts[start:end]))

    def tokenized(self) -> str:
        """The tokens separated by single spaces ('Ta ütles , et ta tuleb homme kooli .')."""
        return " ".join(" ".join(self.texts).split())

    def find(self, text: str, near: int) -> Optional[Tuple[int, int]]:
        """The token range whose text is `text` (ignoring whitespace) that starts nearest to token `near`."""
        target, best = _squash(text), None
        if not target:
            return None
        for start in range(len(self)):
            joined = ""
            for end in range(start + 1, len(self) + 1):
                joined += _squash(self.texts[end - 1])
                if len(joined) >= len(target):
                    if joined == target and (best is None or abs(start - near) < abs(best[0] - near)):
                        best = (start, end)
                    break
        return best

    def chars(self, start: int, end: int, other_text: str) -> Tuple[int, int]:
        """
        Character range of the tokens start..end. An empty range (an added or a removed word) is placed at the start
        of the next token, or for punctuation (`other_text` is what the other sentence has there) at the end of the
        previous token.
        """
        if start < end:
            return self.spans[start][0], self.spans[end - 1][1]
        if not self.spans:
            return 0, 0
        if start > 0 and (_is_punctuation(other_text) or start >= len(self)):
            position = self.spans[start - 1][1]
        else:
            position = self.spans[start][0]
        return position, position


class SentenceAlignment:
    """Maps the GED token ranges of the original sentence to character ranges in both sentences."""

    def __init__(self, original: str, corrected: str):
        self.original = Words(original)
        self.corrected = Words(corrected)
        # difflib keeps more words aligned than Levenshtein (a moved word is a deletion and an addition around the
        # words it moved over, not substitutions of all of them), which gives better positions for the changes
        self.opcodes = difflib.SequenceMatcher(a=self.original.texts, b=self.corrected.texts,
                                               autojunk=False).get_opcodes()

    def _map(self, i: int, end: bool) -> int:
        """
        Corrected sentence token boundary of original sentence token boundary i: the first possible one for the start
        of a range and the last one for the end, so that words added at the boundary are included.
        """
        candidates = []
        for tag, i1, i2, j1, j2 in self.opcodes:
            if i1 == i:
                candidates.append(j1)
            if i2 == i:
                candidates.append(j2)
            if i1 < i < i2:
                candidates.append(j1 + i - i1 if tag == "equal" else (j2 if end else j1))
        if not candidates:
            return len(self.corrected) if i > 0 else 0
        return max(candidates) if end else min(candidates)

    def locate(self, entry: GEDEntry) -> Optional[Location]:
        """
        The token range of the entry is checked against its original text, not relied solely on the GED model. If they
        differ, the nearest occurrence of the text is used. Returns None if the entry cannot be placed or changes
        nothing.
        """
        if not entry.original_text and not entry.corrected_text:
            return None
        start, end = entry.token_start, entry.token_end
        valid = 0 <= start <= end <= len(self.original)
        if not valid or self.original.joined(start, end) != _squash(entry.original_text):
            found = self.original.find(entry.original_text, start)
            if found:
                start, end = found
            elif not valid:
                return None
            elif not entry.original_text:
                end = start

        corrected_start, corrected_end = self._map(start, end=False), self._map(end, end=True)
        if self.corrected.joined(corrected_start, corrected_end) != _squash(entry.corrected_text):
            found = self.corrected.find(entry.corrected_text, corrected_start)
            if found:
                corrected_start, corrected_end = found
            elif not entry.corrected_text:
                corrected_end = corrected_start

        char_start, char_end = self.original.chars(start, end, entry.corrected_text)
        corrected_char_start, corrected_char_end = self.corrected.chars(corrected_start, corrected_end,
                                                                        entry.original_text)
        return Location(start, end, char_start, char_end, corrected_char_start, corrected_char_end)
