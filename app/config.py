from typing import Literal, Optional
from pydantic import BaseSettings, validator


class APISettings(BaseSettings):
    max_input_length: int = 10000
    languages: str = "et"  # comma-separated list of 2-letter codes

    # vLLM OpenAI-compatible server running the Apertus model (`vllm serve MODEL_DIR --served-model-name apertus`)
    vllm_url: str = "http://localhost:8001"
    model: str = "apertus"
    # tokenizer.json of the served model (a file or the model directory). Prompts are tokenized here and sent to
    # vLLM as token ids, so that special token strings in user text (e.g. "<s>") stay plain text.
    tokenizer_path: str = "models/apertus"

    # Chat wrapping of the task prompts, with {instruction} and {input} placeholders (the user turn is
    # "{instruction}\n\n{input}"). The tokenizer adds the BOS token. The default is the model's chat template with
    # its default system prompt.
    prompt_template: str = (
        "<|system_start|>You are Apertus 1.5 Omni, a multimodal assistant developed by the Swiss AI Initiative. "
        "Extended from Apertus 1 via continued pretraining, you understand images and audio and respond in text."
        "<|system_end|><|developer_start|>Deliberation: disabled\nTool Capabilities: disabled<|developer_end|>"
        "<|user_start|>{instruction}\n\n{input}<|user_end|><|assistant_start|>"
    )
    # 'sentence': correct each sentence separately (in parallel);
    # 'segment': correct consecutive sentences together, up to max_segment_tokens, and align the output to sentences
    correction_unit: Literal["sentence", "segment"] = "sentence"
    max_segment_tokens: int = 1000
    max_model_len: int = 4096
    # parallel requests to the vLLM server per API request (the server batches them)
    max_parallel_requests: int = 32
    request_timeout: float = 120.0

    version: Optional[str] = None

    @validator('languages')
    def list_languages(cls, v):
        return v.split(',')

    class Config:
        env_prefix = 'api_'
        env_file = '.env'


api_settings = APISettings()
