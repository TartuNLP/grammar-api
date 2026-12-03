# Grammatical Error Correction API

An API for Estonian grammatical error correction (GEC), error detection (GED) and error explanation (GEE) with a
multi-task Apertus 1.5 8B model fine-tuned by TartuNLP, served by [vLLM](https://docs.vllm.ai/).

### Model

The API sends task prompts to a vLLM OpenAI-compatible server (`/v1/completions`). One model does all three tasks; the
prompts (`app/prompts.py`) follow the model's training data, with the user turn `{instruction}\n\n{input}`:

- correction of a sentence or a text segment (`Correct the orthographic, grammatical and other errors in this Estonian
  sentence` / `text segment`)
- grouping and classifying the corrections of a sentence, given a preliminary word diff (`/v2`)
- a detailed and a simple explanation of each classified correction (`/v2`)

Decoding is greedy. The prompts are tokenized by the API and sent as token ids, so that special token strings in user
text (e.g. `<s>`) are not interpreted as special tokens; the API needs the model's `tokenizer.json`.

vLLM and transformers do not support the multimodal Apertus 1.5 architecture, so the fine-tuned checkpoint is first
exported as a text-only `ApertusForCausalLM` and optionally quantized to 4-bit weights for GPUs with less than ~20 GB,
with the scripts of the [translation worker](https://github.com/TartuNLP/translation-worker/tree/apertus):

```
python scripts/export_apertus15_text.py CHECKPOINT_DIR models/apertus
python scripts/quantize_autoround.py models/apertus models/apertus-w4a16 --calibration calib.jsonl
```

### Setup

`docker-compose.yml` runs vLLM and the API with the model in `models/apertus`:

```
docker compose up
```

The vLLM server alone:

```
vllm serve models/apertus --served-model-name apertus --max-model-len 4096
```

The following environment variables can be configured:

- `API_VLLM_URL` - URL of the vLLM server (`http://localhost:8001` by default)
- `API_MODEL` - served model name (`apertus` by default)
- `API_TOKENIZER_PATH` - the model directory or its `tokenizer.json` (`models/apertus` by default)
- `API_PROMPT_TEMPLATE` (optional) - chat wrapping of the prompts with `{instruction}` and `{input}` placeholders (the
  model's chat template with its default system prompt by default)
- `API_CORRECTION_UNIT` (optional) - `sentence`: each sentence is corrected separately, in parallel (default);
  `segment`: consecutive sentences up to `API_MAX_SEGMENT_TOKENS` (`1000`) are corrected together and the output is
  aligned to the input sentences. A request can choose with `correction_unit`.
- `API_MAX_MODEL_LEN` (optional) - the context length of the vLLM server (`4096` by default)
- `API_MAX_PARALLEL_REQUESTS` (optional) - parallel requests to the vLLM server per API request (`32` by default)
- `API_MAX_INPUT_LENGTH` (optional) - Maximum request size in characters (`10000` by default)
- `API_LANGUAGES` (optional) - A comma-separated list of supported languages using 2-letter language codes (`et` by default)

### API Endpoints

#### Root Endpoint
- `POST /` - Submit text for grammar correction with span-based corrections
  - Request body:
    ```json
    {
      "language": "et",
      "text": "Your text here",
      "correction_unit": "sentence"
    }
    ```
    The fields are the same as for `/v2` (see below).
  - Response format:
    ```json
    {
      "corrections": [
        {
          "span": {
            "start": 0,
            "end": 13,
            "value": "original text"
          },
          "replacements": [
            {
              "value": "corrected text"
            }
          ]
        }
      ],
      "corrected_text": "Full corrected text"
    }
    ```

#### V2 Endpoint
- `POST /v2` - Submit text for grammar correction with detailed explanations. In production:
  `https://api.tartunlp.ai/grammar/v2`, interactive documentation at https://api.tartunlp.ai/grammar/docs.
  - Headers: `Content-Type: application/json` (charset optional)
  - Request body:
    ```json
    {
      "language": "et",
      "text": "Ta ütles et ta tuleb homme koolis. Kõik on korras.",
      "correction_unit": "sentence"
    }
    ```
    - `text` (required) - the text to correct, up to 10000 characters (`API_MAX_INPUT_LENGTH`), may have several
      sentences
    - `language` (optional) - 2-letter language code, `et` by default and the only supported one (`API_LANGUAGES`)
    - `correction_unit` (optional) - `sentence` to correct each sentence on its own, or `segment` to correct
      consecutive sentences together (up to about 1000 tokens), after which the corrected text is aligned to the
      input sentences; by default the server's `API_CORRECTION_UNIT`, which is `sentence`. With
      `segment`, an entry may hold several sentences when the model has merged or split them.
  - Example:
    ```shell
    curl -X POST https://api.tartunlp.ai/grammar/v2 \
         -H 'Content-Type: application/json; charset=utf-8' \
         -d '{"language": "et", "text": "Ta ütles et ta tuleb homme koolis. Kõik on korras."}'
    ```
  - Response:
    ```json
    {
      "corrections": [
        {
          "original": "Ta ütles et ta tuleb homme koolis.",
          "corrected": "Ta ütles, et ta tuleb homme kooli.",
          "changes": [
            {
              "id": 1,
              "token_start": 2,
              "token_end": 2,
              "char_start_original": 8,
              "char_end_original": 8,
              "char_start_corrected": 8,
              "char_end_corrected": 9,
              "original_text": "",
              "corrected_text": ",",
              "error_type": "missing_punctuation",
              "explanation": {
                "short": "Sõna \"et\" ette käib eesti keeles peaaegu alati koma.",
                "long": "Lause koosneb pealausest („Ta ütles“) ja kõrvallausest („et ta tuleb homme kooli“). ..."
              }
            },
            {
              "id": 2,
              "token_start": 6,
              "token_end": 7,
              "char_start_original": 27,
              "char_end_original": 33,
              "char_start_corrected": 28,
              "char_end_corrected": 33,
              "original_text": "koolis",
              "corrected_text": "kooli",
              "error_type": "case_error",
              "explanation": {
                "short": "Sõna \"koolis\" vastab küsimusele \"kus?\". Kuna \"tulema\" tähendab siin liikumist, ...",
                "long": "Tegusõna \"tulema\" väljendab siin suunda ja vastab küsimusele \"kuhu?\". ..."
              }
            }
          ]
        },
        {
          "original": "Kõik on korras.",
          "corrected": "Kõik on korras.",
          "changes": []
        }
      ]
    }
    ```
  - `corrections` has an entry for each sentence of the text, in text order, with the original and the corrected
    sentence. Empty `changes` means a correct sentence. `changes` are the corrections of the sentence in
    sentence order, numbered from 1:
    - `token_start`, `token_end` - the changed tokens (words and punctuation marks, as tokenized by EstNLTK) of the
      original sentence, counted from 0, the end excluded; equal if something is only added
    - `char_start_original`, `char_end_original`, `char_start_corrected`, `char_end_corrected` - character ranges of
      the change in the original and the corrected sentence, the end excluded; `original_text` and `corrected_text`
      are the texts of these ranges. An empty range (something is only added or removed) is placed at the start of
      the next token, or for punctuation at the end of the previous token.
    - `error_type` - `missing_word`, `extra_word`, `word_choice`, `case_error`, `verb_form`, `spelling`,
      `capitalization`, `word_order`, `word_boundary`, `missing_punctuation`, `extra_punctuation`,
      `wrong_punctuation`, `replacement`, `missing`, `extra` or `other`; a combined error has the types of its parts
      joined by `+`, e.g. `case_error+spelling`
    - `explanation` - a simple (`short`) and a detailed (`long`) explanation of the change
  - Errors: 422 for an invalid request (a missing or too long `text`, an unsupported `language` or a wrong
    `Content-Type`), 413 if a sentence is too long for the model, 502 for an error in the model and 503 if the model
    is not available. The error responses have a `detail` field.

### Build Configuration

The entrypoint of the container is `["uvicorn", "app:app", "--host", "0.0.0.0", "--proxy-headers", "--log-config", "logging/logging.ini"]`. `CMD` can be used to define additional [Uvicorn parameters](https://www.uvicorn.org/deployment/). For example, `["--log-config", "logging/debug.ini", "--root-path", "/api/grammar"]` enables debug logging and allows the API to be deployed to the non-root path `/api/grammar`.

The service is available on port `8000`. The API documentation is available under the `/docs` endpoint.

