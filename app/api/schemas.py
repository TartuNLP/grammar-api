from typing import List, Literal, Optional

from pydantic import BaseModel, Field, validator

from app import api_settings


class Span(BaseModel):
    start: int = Field(...,
                       description="Span start character index.",
                       example=0)
    end: int = Field(...,
                     description="Span end character index.",
                     example=6)
    value: str = Field(...,
                       description="Span value in original text.",
                       example="Aitähh!")


class Replacement(BaseModel):
    value: str | None = Field(None,
                                 description="Suggested replacement text, null in case the span should be deleted.",
                                 example="Aitäh!")


class Correction(BaseModel):
    span: Span = Field(...,
                       description="Span that the suggestion applies to. Each span must be longer than 0 characters, "
                                   "must contain non-whitespace characters, consist of full tokens "
                                   "(words or punctuation marks, multi-token spans are allowed). "
                                   "In case a new word should be added or a whitespace related error, "
                                   "the span will refer to the preceding or following token(s) (or both).")
    replacements: List[Replacement]


class GECRequest(BaseModel):
    language: str = Field(api_settings.languages[0],
                          description="Input language ISO 2-letter code.")
    text: str = Field(...,
                      description="Original text input. May contain multiple sentences.",
                      example="Aitähh!",
                      max_length=api_settings.max_input_length)
    correction_unit: Optional[Literal["sentence", "segment"]] = Field(
        None,
        description="How the text is corrected. `sentence`: each sentence on its own. `segment`: consecutive "
                    "sentences together, in text segments of up to about 1000 tokens, after which the corrected "
                    "text is aligned to the input sentences. `sentence` by default.")

    @validator('language')
    def validate_language(cls, v):
        if v not in api_settings.languages:
            raise ValueError(f"Unsupported language '{v}'.")
        return v


class Explanation(BaseModel):
    short: str = Field(..., description="Simple explanation of the change.")
    long: str = Field(..., description="Detailed explanation of the change.")


class Change(BaseModel):
    id: int = Field(..., description="Number of the change in the sentence, starting from 1.", example=1)
    token_start: int = Field(..., description="Index of the first changed token (word or punctuation mark, as "
                                              "tokenized by EstNLTK) of the original sentence, starting from 0.",
                             example=3)
    token_end: int = Field(..., description="Index of the token after the changed tokens of the original sentence. "
                                            "Equal to token_start if something is only added.", example=4)
    char_start_original: int = Field(..., description="Start character index of the change in the original "
                                                      "sentence.", example=15)
    char_end_original: int = Field(..., description="End character index (exclusive) of the change in the original "
                                                    "sentence. Equal to the start if something is only added.",
                                   example=21)
    char_start_corrected: int = Field(..., description="Start character index of the change in the corrected "
                                                       "sentence.", example=15)
    char_end_corrected: int = Field(..., description="End character index (exclusive) of the change in the corrected "
                                                     "sentence. Equal to the start if something is only removed.",
                                    example=20)
    original_text: str = Field(..., description="Changed text of the original sentence, empty if something is "
                                                "only added.", example="koolis")
    corrected_text: str = Field(..., description="Text of the corrected sentence that replaces original_text, empty "
                                                 "if something is only removed.", example="kooli")
    error_type: str = Field(..., description="Error type: missing_word, extra_word, word_choice, case_error, "
                                             "verb_form, spelling, capitalization, word_order, word_boundary, "
                                             "missing_punctuation, extra_punctuation, wrong_punctuation, "
                                             "replacement, missing, extra or other. A combined error has the types "
                                             "of its parts joined by '+', e.g. 'case_error+spelling'.",
                            example="case_error")
    explanation: Explanation


class CorrectionEntry(BaseModel):
    original: str = Field(..., description="Original sentence", example="Ta ütles et ta tuleb homme koolis.")
    corrected: str = Field(..., description="Corrected sentence", example="Ta ütles, et ta tuleb homme kooli.")
    changes: List[Change] = Field(..., description="Changes in the sentence, in sentence order. Empty if the "
                                                   "sentence has no errors.")


class GECResult(BaseModel):
    corrections: List[Correction] = Field(...,
                                          description="List of suggested corrections.")
    corrected_text: str = Field(...,
                                description="[DEPRECATED] Suggested value for the correct output. "
                                            "This value will be deprecated in future releases.",
                                example="Aitäh!")

class GECResult_v2(BaseModel):
    corrections: List[CorrectionEntry] = Field(..., description="The sentences of the text, in text order")

    class Config:
        schema_extra = {"example": {"corrections": [
            {
                "original": "Ta ütles et ta tuleb homme koolis.",
                "corrected": "Ta ütles, et ta tuleb homme kooli.",
                "changes": [
                    {
                        "id": 1, "token_start": 2, "token_end": 2,
                        "char_start_original": 8, "char_end_original": 8,
                        "char_start_corrected": 8, "char_end_corrected": 9,
                        "original_text": "", "corrected_text": ",", "error_type": "missing_punctuation",
                        "explanation": {
                            "short": "Sõna \"et\" ette käib eesti keeles peaaegu alati koma.",
                            "long": "Lause koosneb pealausest („Ta ütles“) ja kõrvallausest („et ta tuleb homme "
                                    "kooli“). Eesti keeles tuleb pealause ja kõrvallause üksteisest komaga eraldada. "
                                    "Sidesõna „et“ alustab kõrvallauset, mistõttu käib selle ette koma.",
                        },
                    },
                    {
                        "id": 2, "token_start": 6, "token_end": 7,
                        "char_start_original": 27, "char_end_original": 33,
                        "char_start_corrected": 28, "char_end_corrected": 33,
                        "original_text": "koolis", "corrected_text": "kooli", "error_type": "case_error",
                        "explanation": {
                            "short": "Sõna \"koolis\" vastab küsimusele \"kus?\". Kuna \"tulema\" tähendab "
                                     "siin liikumist, peab vastama küsimusele \"kuhu?\" ja õige vorm on "
                                     "\"kooli\".",
                            "long": "Tegusõna \"tulema\" väljendab siin suunda ja vastab küsimusele \"kuhu?\". "
                                    "Seetõttu peab ka kohamäärus olema sisseütlevas käändes ehk vormis \"kooli\" "
                                    "(kuhu?), mitte seesütlevas käändes \"koolis\" (kus?).",
                        },
                    },
                ],
            },
            {"original": "Kõik on korras.", "corrected": "Kõik on korras.", "changes": []},
        ]}}

class ExplanationResponse(BaseModel):
    original_text: str = Field(..., description="Original text")
    corrected_text: str = Field(..., description="Corrected text")
    explanation: str = Field(..., description="Explanation for the correction")