import asyncio
import difflib
import logging
import re
from dataclasses import asdict
from typing import Dict, List, Tuple

from estnltk import Text

from app import prompts
from app.config import api_settings
from app.llm import ApertusClient
from app.utils.changes import (GED_ENTRY, GEDEntry, Location, SentenceAlignment, error_type, format_entry,
                               parse_entry)
from app.utils.ged_prelim_diff import build_differences
from app.utils.position_finder import find_correction_spans
from app.utils.sentence_aligner import vii_kokku_kirjandid

LOGGER = logging.getLogger(__name__)

NO_CORRECTIONS = "Parandused puuduvad"

# (start, end, corrected text) of a sentence (or a group of sentences) of the input text
Correction = Tuple[int, int, str]
# a parsed GED entry ('käändevorm: #3 #4 koolis -> kooli') and its position in the sentences
LocatedEntry = Tuple[GEDEntry, Location]


class GrammarService:
    """
    Grammatical error correction (GEC), detection (GED) and explanation (GEE) with one multi-task Apertus model that
    is served by vLLM.
    """

    def __init__(self):
        self.llm = ApertusClient(api_settings)

    # Correction

    @staticmethod
    def _sentence_spans(text: str) -> List[Tuple[int, int]]:
        try:
            spans = [(s.start, s.end) for s in Text(text).tag_layer('sentences').sentences]
        except Exception:
            LOGGER.exception("Sentence splitting failed")
            spans = [(0, len(text))]
        return [(start, end) for start, end in spans if text[start:end].strip()]

    def _max_tokens(self, text: str) -> int:
        """The correction is about as long as the input."""
        return 2 * self.llm.count_tokens(text) + 32

    async def _correct(self, prompt: prompts.Prompt, original: str) -> str:
        corrected = await self.llm.generate(*prompt, max_tokens=self._max_tokens(original))
        return corrected or original

    async def _correct_segment(self, text: str, start: int, end: int) -> List[Correction]:
        """Correct consecutive sentences at once and align the output to the input sentences."""
        segment = text[start:end]
        corrected = await self._correct(prompts.gec_segment(segment), segment)
        if corrected == segment:
            return [(start, end, segment)]

        pairs = vii_kokku_kirjandid(segment, corrected) or [(segment, corrected)]
        result, pos = [], 0
        for original_sentence, corrected_sentence in pairs:
            sentence_start = segment.find(original_sentence, pos)
            if sentence_start == -1:
                LOGGER.warning(f"Aligned sentence not found in the input: {original_sentence!r}")
                continue
            pos = sentence_start + len(original_sentence)
            result.append((start + sentence_start, start + pos, corrected_sentence))
        return result

    def _segments(self, text: str, spans: List[Tuple[int, int]]) -> List[Tuple[int, int]]:
        """Group consecutive sentences into segments of up to max_segment_tokens."""
        segments, segment_start, segment_tokens = [], None, 0
        for start, end in spans:
            tokens = self.llm.count_tokens(text[start:end])
            if segment_start is not None and segment_tokens + tokens > api_settings.max_segment_tokens:
                segments.append((segment_start, previous_end))
                segment_start, segment_tokens = None, 0
            if segment_start is None:
                segment_start = start
            segment_tokens += tokens
            previous_end = end
        if segment_start is not None:
            segments.append((segment_start, previous_end))
        return segments

    async def correct_text(self, text: str) -> List[Correction]:
        """Corrections of the input sentences, in input order."""
        spans = self._sentence_spans(text)
        if api_settings.correction_unit == "segment":
            results = await asyncio.gather(*(self._correct_segment(text, start, end)
                                             for start, end in self._segments(text, spans)))
            return [correction for segment in results for correction in segment]

        corrected = await asyncio.gather(*(self._correct(prompts.gec_sentence(text[start:end]), text[start:end])
                                           for start, end in spans))
        return [(start, end, sentence) for (start, end), sentence in zip(spans, corrected)]

    async def process_request(self, text: str, language: str) -> Dict:
        corrections, corrected_text, pos = [], [], 0
        for start, end, corrected in await self.correct_text(text):
            original = text[start:end]
            if corrected != original:
                spans, _ = find_correction_spans(original, corrected, start)
                corrections.extend(spans)
            corrected_text.append(text[pos:start] + corrected)
            pos = end
        corrected_text.append(text[pos:])

        return {
            "corrections": corrections,
            "corrected_text": "".join(corrected_text)
        }

    # Detection and explanation

    async def process_request_v2(self, text: str, language: str) -> Dict:
        corrections = await self.correct_text(text)
        if not corrections:
            return {"corrections": [self._no_corrections(text, text)]}
        return {"corrections": await asyncio.gather(*(self._process_sentence(text[start:end], corrected)
                                                      for start, end, corrected in corrections))}

    @staticmethod
    def _no_corrections(original: str, corrected: str) -> Dict:
        return {
            "original": original,
            "corrected": corrected,
            "changes": [],
        }

    async def _process_sentence(self, original: str, corrected: str) -> Dict:
        """Classifies the corrections of a sentence, finds their positions and explains each of them."""
        if original == corrected:
            return self._no_corrections(original, corrected)

        alignment = SentenceAlignment(original, corrected)
        differences = self._preliminary_differences(original, corrected)
        correction_log = await self.llm.generate(*prompts.ged(alignment.original.tokenized(),
                                                              alignment.corrected.tokenized(), "\n".join(differences)),
                                                 max_tokens=400)
        located = self._locate(alignment, self.prepare_correction_log(correction_log))
        # if GED returned nothing usable, fall back to the preliminary differences
        if not located:
            located = self._locate(alignment, self._normalize_and_deduplicate_ged_entries(differences))
        if not located:
            return self._no_corrections(original, corrected)

        # GEE gets the entries with the token ranges they were placed at, which may differ from the GED output
        entries = [format_entry(entry, location) for entry, location in located]
        explanations = await asyncio.gather(*(self._explain(original, corrected, entries, i)
                                              for i in range(len(entries))))
        return {
            "original": original,
            "corrected": corrected,
            "changes": [self._change(i + 1, original, corrected, parsed, location, *explanation)
                        for i, ((parsed, location), explanation) in enumerate(zip(located, explanations))],
        }

    @staticmethod
    def _locate(alignment: SentenceAlignment, entries: List[str]) -> List[LocatedEntry]:
        """GED entries with their positions, in sentence order. Entries that cannot be placed are left out."""
        located = []
        for entry in entries:
            parsed = parse_entry(entry)
            location = alignment.locate(parsed) if parsed else None
            if location is None:
                LOGGER.warning(f"Correction left out, it cannot be placed or changes nothing: {entry!r}")
                continue
            located.append((parsed, location))
        return sorted(located, key=lambda item: (item[1].char_start_original, item[1].char_end_original,
                                                 item[1].char_start_corrected))

    @staticmethod
    def _change(change_id: int, original: str, corrected: str, entry: GEDEntry, location: Location,
                detailed: str, simple: str) -> Dict:
        return {
            "id": change_id,
            **asdict(location),
            "original_text": original[location.char_start_original:location.char_end_original],
            "corrected_text": corrected[location.char_start_corrected:location.char_end_corrected],
            "error_type": error_type(entry.error_class),
            # if one of the explanations is empty, the other one is used for both
            "explanation": {"short": simple or detailed, "long": detailed or simple},
        }

    async def _explain(self, original: str, corrected: str, entries: List[str], index: int) -> Tuple[str, str]:
        """A detailed and a simple explanation of one correction."""
        all_corrections = [self._split_entry(entry)[1] for entry in entries]
        detailed, simple = await asyncio.gather(*(
            self.llm.generate(*prompts.gee(original, corrected, all_corrections, entries[index], detailed),
                              max_tokens=300)
            for detailed in (True, False)))
        return detailed, simple

    @staticmethod
    def _split_entry(entry: str) -> Tuple[str, str]:
        """'käändevorm: #3 #4 koolis -> kooli' -> ('käändevorm', '#3 #4 koolis -> kooli')"""
        match = GED_ENTRY.match(entry)
        if not match:
            return "", entry
        return match.group(1).strip(), entry[entry.index(":") + 1:].strip()

    def _preliminary_differences(self, original: str, corrected: str) -> List[str]:
        """Word-level differences with preliminary error classes (without the 'Erinevused:' header)."""
        try:
            lines = build_differences(original, corrected).splitlines()[1:]
        except Exception:
            LOGGER.exception("Building differences failed, using difflib")
            lines = self._difflib_differences(original, corrected)
        return list(dict.fromkeys(line for line in lines if line.strip()))

    @staticmethod
    def _difflib_differences(original: str, corrected: str) -> List[str]:
        o, c = original.split(), corrected.split()
        lines = []
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=o, b=c).get_opcodes():
            if tag == 'equal':
                continue
            orig, repl = " ".join(o[i1:i2]), " ".join(c[j1:j2])
            if not orig:
                lines.append(f"puuduv sõna: #{i1} #{i1}  -> {repl}")
            elif not repl:
                lines.append(f"liigne sõna: #{i1} #{i2} {orig} -> ")
            else:
                lines.append(f"asendus: #{i1} #{i2} {orig} -> {repl}")
        return lines

    def prepare_correction_log(self, correction_log: str) -> List[str]:
        """
        GED entries like 'käändevorm: #3 #4 mulle -> mind', without the 'Parandused:' header, numbering and
        duplicates.
        """
        items = []
        for line in correction_log.splitlines():
            low = line.strip().lower()
            if not low or low.startswith("parandused") or NO_CORRECTIONS.lower() in low:
                continue
            items.append(line)
        return self._normalize_and_deduplicate_ged_entries(items)

    @staticmethod
    def _normalize_and_deduplicate_ged_entries(entries: List[str]) -> List[str]:
        """
        Remove numbering, condense spaces around '->', represent empty sides as '' and drop duplicates, keeping the
        order.
        """
        def norm_side(s: str) -> str:
            s = (s or "").strip()
            return "''" if re.sub(r"['\"“”„‟‹›‘’«»]", "", s).strip() == "" else s

        normalized = []
        for raw in entries:
            line = re.sub(r"^\s*\d+\.\s*", "", raw or "").strip()
            if not line:
                continue
            line = re.sub(r"\s*->\s*", " -> ", line)
            match = GED_ENTRY.match(line)
            if match:
                label, i1, i2, left, right = match.groups()
                line = f"{label.strip()}: #{int(i1)} #{int(i2)} {norm_side(left)} -> {norm_side(right)}"
            else:
                line = re.sub(r"\s+", " ", line)
            if line not in normalized:
                normalized.append(line)
        return normalized


grammar_service = GrammarService()
