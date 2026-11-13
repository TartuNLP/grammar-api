import asyncio
import logging
from pathlib import Path
from typing import List

import httpx
from fastapi import HTTPException
from tokenizers import Tokenizer

from app.config import APISettings
from app.prompts import Parts

LOGGER = logging.getLogger(__name__)


class ApertusClient:
    """
    Sends prompts to a vLLM OpenAI-compatible server as token ids. The prompt is tokenized as one string, as in
    training; if user text contains special token strings, it is tokenized separately with special tokens split, so
    that it cannot e.g. end the user turn.
    """

    def __init__(self, settings: APISettings):
        path = Path(settings.tokenizer_path)
        if path.is_dir():
            path = path / "tokenizer.json"
        self.tokenizer = Tokenizer.from_file(str(path))
        self.split_tokenizer = Tokenizer.from_file(str(path))
        self.split_tokenizer.encode_special_tokens = True
        self.special_tokens = [token.content for token in self.tokenizer.get_added_tokens_decoder().values()
                               if token.special]

        self.prefix, self.suffix = settings.prompt_template.split("{input}", 1)
        self.url = settings.vllm_url.rstrip("/") + "/v1/completions"
        self.model = settings.model
        self.max_model_len = settings.max_model_len
        self.client = httpx.AsyncClient(timeout=httpx.Timeout(settings.request_timeout))
        self.semaphore = asyncio.Semaphore(settings.max_parallel_requests)

    def count_tokens(self, text: str) -> int:
        return len(self.split_tokenizer.encode(text, add_special_tokens=False).ids)

    def encode(self, instruction: str, parts: Parts) -> List[int]:
        prefix = self.prefix.format(instruction=instruction)
        text = "".join(part for part, _ in parts)
        if not any(token in part for part, is_user in parts if is_user for token in self.special_tokens):
            return self.tokenizer.encode(prefix + text + self.suffix).ids
        return (self.tokenizer.encode(prefix).ids
                + self.split_tokenizer.encode(text, add_special_tokens=False).ids
                + self.tokenizer.encode(self.suffix, add_special_tokens=False).ids)

    async def generate(self, instruction: str, parts: Parts, max_tokens: int) -> str:
        prompt = self.encode(instruction, parts)
        # vLLM rejects requests where the prompt and max_tokens do not fit into the context
        max_tokens = min(max_tokens, self.max_model_len - len(prompt))
        if max_tokens <= 0:
            raise HTTPException(status_code=413, detail="Input is too long")
        data = {
            "model": self.model,
            "prompt": prompt,
            "max_tokens": max_tokens,
            "temperature": 0.0,
        }
        async with self.semaphore:
            try:
                response = await self.client.post(self.url, json=data)
            except httpx.HTTPError as e:
                LOGGER.error(f"vLLM request failed: {e!r}")
                raise HTTPException(status_code=503, detail="Grammar model is not available")

        if response.status_code != 200:
            LOGGER.error(f"vLLM error {response.status_code}: {response.text}")
            raise HTTPException(status_code=502, detail="Error in grammar model")
        choice = response.json()["choices"][0]
        if choice.get("finish_reason") == "length":
            LOGGER.warning(f"Output cut off at {max_tokens} tokens")
        return choice["text"].strip()
