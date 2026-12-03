"""
Task prompts of the multi-task Apertus model. The user turn is "{instruction}\n\n{input}" (see `prompt_template`).
The instructions are from the training data (geninstr.py of https://github.com/TartuNLP/kuidastaltsutadalaamat).

An input is a list of (text, is_user_text) parts, so that user text can be tokenized without recognizing special
tokens in it.
"""
from typing import List, Tuple

Parts = List[Tuple[str, bool]]
Prompt = Tuple[str, Parts]

GEC_SENTENCE = "Correct the orthographic, grammatical and other errors in this Estonian sentence"
GEC_SEGMENT = "Correct the orthographic, grammatical and other errors in this Estonian text segment"

GED_GROUP_CLASSIFY = ("Group and re-classify individual corrections "
                      "for the tokenized Estonian sentence, its corrected version and an initial diff between them")
GEE_EXPLAIN = ("Provide a {complexity} justification for the following classified single correction "
               "in the given Estonian sentence, its corrected version and list of all corrections")
SIMPLE = "short and simple"
DETAILED = "comprehensive and detailed"


def gec_sentence(sentence: str) -> Prompt:
    """In training, the sentence follows "Input sentence: " (INPUT_GECSNT_NOCTX of geninstr.py)."""
    return GEC_SENTENCE, [("Input sentence: ", False), (sentence, True)]


def gec_segment(text: str) -> Prompt:
    """In training, the text segment is the whole input."""
    return GEC_SEGMENT, [(text, True)]


def _sentence_pair(original: str, corrected: str) -> Parts:
    return [("Input sentence: ", False), (original, True), ("\nCorrected sentence: ", False), (corrected, True)]


def ged(original: str, corrected: str, initial_diff: str) -> Prompt:
    """Group and classify the corrections, given the preliminary differences of ged_prelim_diff.build_differences."""
    return GED_GROUP_CLASSIFY, _sentence_pair(original, corrected) + [("\nInitial diff: ", False),
                                                                      (initial_diff, True)]


def gee(original: str, corrected: str, corrections: List[str], correction: str, detailed: bool) -> Prompt:
    """
    Explain one classified correction. `corrections` are all corrections of the sentence without their class
    ("#3 #4 koolis -> kooli"), `correction` is the one to explain with its class ("käändevorm: #3 #4 koolis -> kooli").
    """
    return GEE_EXPLAIN.format(complexity=DETAILED if detailed else SIMPLE), _sentence_pair(original, corrected) + [
        ("\nCorrections: ", False), ("\n".join(corrections), True),
        ("\nThe correction to process: ", False), (correction, True)]
