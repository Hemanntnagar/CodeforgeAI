import hashlib
import logging
import os
import re
import time
from collections import OrderedDict
from importlib.util import find_spec
import json
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[3]
load_dotenv(ROOT / ".env")


logger = logging.getLogger(__name__)
TRANSPORT_ERRORS = (httpx.TransportError, TimeoutError, ConnectionError)
if find_spec("httpx2") is not None:
    import httpx2

    TRANSPORT_ERRORS += (httpx2.TransportError,)


class AIResponseError(RuntimeError):
    pass


class AIRequestError(RuntimeError):
    pass


DEFAULT_MODEL = {
    "gemini": "gemini-2.5-flash",
    "cursor": "composer-2.5",
    "openai": "gpt-4.1",
    "anthropic": "claude-sonnet-4-20250514",
}


class AIProvider:

    def __init__(self, *, max_retries=None, cache_size=128, disk_cache=None):
        self.provider = os.getenv("AI_PROVIDER", "gemini").lower()
        self.model = os.getenv("AI_MODEL") or DEFAULT_MODEL.get(
            self.provider, "gemini-2.5-flash"
        )
        self.max_retries = (
            int(os.getenv("AI_MAX_RETRIES", "2")) if max_retries is None else max_retries
        )
        if min(self.max_retries, cache_size) < 0:
            raise ValueError("Retry limit and cache size must be nonnegative")
        self.thinking_budget = os.getenv("GEMINI_THINKING_BUDGET")
        self.cache_size = cache_size
        self._cache = OrderedDict()
        self.disk_cache_enabled = (
            os.getenv("AI_DISK_CACHE", "0") == "1" if disk_cache is None else disk_cache
        )
        self._disk_cache = ROOT / ".cache" / "ai"
        if self.disk_cache_enabled:
            self._disk_cache.mkdir(parents=True, exist_ok=True)
        self.temperature = float(
            os.getenv("AI_TEMPERATURE", "0.3")
        )

        if self.provider == "gemini":
            from google import genai

            self.client = genai.Client(
                api_key=os.environ["GEMINI_API_KEY"],
                http_options={
                    "api_version": "v1beta",
                    "timeout": 90000,
                    "retry_options": {"attempts": 1},
                },
            )

        elif self.provider == "cursor":
            if not os.getenv("CURSOR_API_KEY"):
                raise ValueError("Set CURSOR_API_KEY for the cursor AI provider.")

        elif self.provider == "openai":
            from openai import OpenAI

            api_key = os.getenv("CURSOR_API_KEY") or os.getenv("OPENAI_API_KEY")
            if not api_key:
                raise ValueError(
                    "Set CURSOR_API_KEY or OPENAI_API_KEY for the openai AI provider."
                )
            kwargs = {"api_key": api_key, "max_retries": 0, "timeout": 90.0}
            if base_url := os.getenv("OPENAI_BASE_URL"):
                kwargs["base_url"] = base_url
            self.client = OpenAI(**kwargs)

        elif self.provider == "anthropic":
            from anthropic import Anthropic

            self.client = Anthropic(
                api_key=os.environ["ANTHROPIC_API_KEY"], max_retries=0, timeout=90.0
            )

        else:
            raise ValueError(
                f"Unsupported provider: {self.provider}"
            )

    def _request(self, prompt, *, json_mode=False):

        if self.provider == "gemini":
            from google.genai import types

            thinking_config = None
            if self.thinking_budget is not None:
                thinking_config = types.ThinkingConfig(thinking_budget=int(self.thinking_budget))
            response = self.client.models.generate_content(
                model=self.model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=self.temperature,
                    thinking_config=thinking_config,
                    response_mime_type="application/json" if json_mode else None,
                )
            )

            result = response.text

        elif self.provider == "cursor":
            from cursor_sdk import Agent, AgentOptions, LocalAgentOptions

            run = Agent.prompt(
                prompt,
                AgentOptions(
                    api_key=os.environ["CURSOR_API_KEY"],
                    model=self.model,
                    local=LocalAgentOptions(cwd=str(ROOT)),
                ),
            )
            if run.status != "finished":
                raise AIResponseError(f"Cursor agent run ended with status {run.status!r}")
            result = run.result

        elif self.provider == "openai":
            if os.getenv("OPENAI_BASE_URL"):
                response = self.client.chat.completions.create(
                    model=self.model,
                    messages=[{"role": "user", "content": prompt}],
                    temperature=self.temperature,
                )
                result = response.choices[0].message.content or ""
            else:
                response = self.client.responses.create(
                    model=self.model,
                    input=prompt,
                )
                result = response.output_text

        elif self.provider == "anthropic":

            response = self.client.messages.create(
                model=self.model,
                max_tokens=8192,
                temperature=self.temperature,
                messages=[
                    {"role": "user", "content": prompt}
                ]
            )

            result = "\n".join(
                block.text
                for block in response.content
                if block.type == "text"
            )

        if not result:
            raise AIResponseError("AI returned an empty response")

        return result

    def _cache_key(self, prompt, json_mode, schema):
        schema_name = getattr(schema, "__name__", str(schema))
        material = "|".join(
            map(str, [self.provider, self.model, self.temperature, self.thinking_budget, json_mode, schema_name, prompt])
        )
        return hashlib.sha256(material.encode("utf-8")).hexdigest()

    def _execute(self, prompt, *, schema=None, json_mode=False):
        key = (self.provider, self.model, self.temperature, self.thinking_budget, prompt, json_mode, schema)
        disk_key = self._cache_key(prompt, json_mode, schema)
        disk_path = self._disk_cache / f"{disk_key}.txt"
        if key in self._cache:
            self._cache.move_to_end(key)
            logger.info("AI cache hit for %s/%s", self.provider, self.model)
            response = self._cache[key]
        elif self.disk_cache_enabled and disk_path.exists():
            logger.info("AI disk cache hit for %s/%s", self.provider, self.model)
            response = disk_path.read_text(encoding="utf-8")
            self._cache[key] = response
        else:
            response = None
            last_response_error = None
            for attempt in range(self.max_retries + 1):
                logger.info("AI request %s/%s, attempt %d", self.provider, self.model, attempt + 1)
                try:
                    response = self._request(prompt, json_mode=json_mode)
                    last_response_error = None
                    break
                except AIResponseError as exc:
                    last_response_error = exc
                    if attempt == self.max_retries:
                        raise
                    time.sleep(min(2 ** attempt, 30))
                except Exception as exc:
                    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
                    if not isinstance(status, int):
                        status = None
                    transient = (
                        status in {408, 429} or (status is not None and 500 <= status <= 599)
                        or isinstance(exc, TRANSPORT_ERRORS)
                        or type(exc).__name__ in {"APIConnectionError", "APITimeoutError"}
                    )
                    reason = f"HTTP {status}" if status is not None else type(exc).__name__
                    logger.warning("AI request failed (%s)", reason)
                    if not transient or attempt == self.max_retries:
                        raise AIRequestError(f"AI request failed ({reason})") from None
                    delay = min(2 ** attempt, 60)
                    if status == 429:
                        delay = min(30 * (attempt + 1), 120)
                    time.sleep(delay)
            if response is None and last_response_error:
                raise last_response_error

        result = response
        if json_mode:
            fence = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", response.strip(), re.S | re.I)
            try:
                result = json.loads(fence[1] if fence else response)
                if schema is not None:
                    result = schema.model_validate(result)
            except ValueError:
                logger.warning("AI response did not match the requested JSON format")
                raise AIResponseError("AI response did not match the requested JSON format") from None

        if self.cache_size:
            self._cache[key] = response
            if len(self._cache) > self.cache_size:
                self._cache.popitem(last=False)
        if self.disk_cache_enabled and isinstance(response, str) and not disk_path.exists():
            disk_path.write_text(response, encoding="utf-8")
        return result

    def generate(self, prompt):
        return self._execute(prompt)

    def generate_json(self, prompt, schema=None):
        prompt += "\nReturn only valid JSON without markdown."
        if schema is not None:
            prompt += "\nFollow this JSON schema:\n" + json.dumps(schema.model_json_schema())
        return self._execute(prompt, schema=schema, json_mode=True)


if __name__ == "__main__":

    ai = AIProvider()

    print("Provider:", ai.provider)
    print("Model:", ai.model)

    result = ai.generate_json(
        'Return a JSON object with status "success" '
        'and project "CodeForgeAI".'
    )

    print(json.dumps(result, indent=2))
