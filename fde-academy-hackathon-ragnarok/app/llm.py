"""The model chain: OpenAI-compatible chat calls, tried in LLM_CHAIN order until one answers.

Same behaviour as the starter's llm(): a model whose key variable is empty is skipped (a key named
NONE needs no key), any failure moves on to the next model, and LLM_MOCK returns the CONTEXT part of
the prompt without a call (None for an image, so mock text is never cached as a reading). Unlike the
starter, it returns None when no model answered, so the caller never mistakes an error message for an
answer. Keys are read by name from the environment at call time and never stored or logged.
"""
import base64
import logging
import os
import time

from openai import OpenAI

log = logging.getLogger(__name__)

CALL_TIMEOUT = 20  # seconds for one model call; the caller's deadline can make it shorter
MIN_CALL_TIME = 1  # seconds; with less time left than this, no call is made


class Chain:
    def __init__(self, models: list[tuple[str, str, str]], timeout: float = CALL_TIMEOUT):
        self.models = models  # (base_url, model, name of the key variable)
        self.timeout = timeout  # seconds for one model call
        self.answered_by: str | None = None  # the model named in the last reply, or the requested id

    def __call__(self, prompt: str, *, system: str | None = None, max_tokens: int = 400,
                 deadline: float | None = None, image: tuple[bytes, str] | None = None) -> str | None:
        """The first model's reply, or None. deadline is a time.monotonic() value. image is (bytes, MIME
        type), sent with the prompt to a model that reads images."""
        if os.environ.get("LLM_MOCK"):
            # offline mode for testing the plumbing only
            return None if image else prompt.split("CONTEXT:\n", 1)[-1][:300]
        content = prompt
        if image:
            url = f"data:{image[1]};base64,{base64.b64encode(image[0]).decode('ascii')}"
            content = [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": url}}]
        messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": content}]
        errors = []
        for base_url, model, key_env in self.models:
            key = os.environ.get(key_env, "")
            if key_env != "NONE" and not key:
                errors.append(f"{model}: {key_env} is empty")
                continue
            timeout = self.timeout if deadline is None else min(self.timeout, deadline - time.monotonic())
            if timeout < MIN_CALL_TIME:
                errors.append(f"{model}: no time left")
                break
            try:
                client = OpenAI(base_url=base_url, api_key=key or "none", timeout=timeout, max_retries=0)
                out = client.chat.completions.create(model=model, messages=messages, max_tokens=max_tokens)
                text = out.choices[0].message.content
                if text and text.strip():
                    self.answered_by = getattr(out, "model", None) or f"{model} (requested)"
                    return text
                errors.append(f"{model}: empty reply")
            except Exception as e:  # rate limit, network error or timeout: try the next model
                errors.append(f"{model}: {type(e).__name__}")
        log.warning("no model answered (%s)", "; ".join(errors) or "LLM_CHAIN is empty")
        return None
