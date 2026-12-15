"""Turns "provider:model" into a Model. Adding a provider means adding one branch here."""

from __future__ import annotations

import asyncio

from ..config import HOME
from ..secrets import ENV_NAMES, get_key
from .base import Model, ModelError
from .ollama import Ollama, choose, gpu_bytes, list_models
from .openai_compat import PRESETS, OpenAICompatible

PROVIDERS = ("ollama", *PRESETS, "claude", "anthropic", "gemini")


def create_model(
    spec: str, *, base_url: str = "", vision: bool | None = None, effort: str = "", subscription: bool = False
) -> Model:
    """`spec` is "provider:model", for example "ollama:gemma4" or "anthropic:claude-haiku-5-5".
    `subscription`: the user has allowed the use of their own Claude plan."""
    provider, _, model = spec.partition(":")
    provider = provider.strip().casefold()
    if provider not in PROVIDERS:
        raise ModelError(f"unknown provider {provider!r}. Use one of: {', '.join(PROVIDERS)}")

    if provider == "claude":
        if not subscription:
            raise ModelError(
                "using your own Claude plan is off. It is for personal use only, see the README. "
                f'To allow it, put claude_subscription = true in {HOME / "config.toml"}'
            )
        from . import claude_code

        return claude_code.ClaudeCode(model or claude_code.DEFAULT_MODEL, effort=effort or "low")
    if provider == "anthropic":
        from .anthropic_sdk import DEFAULT_MODEL, Claude

        key, _ = get_key("anthropic")  # without one, the SDK uses its own sign-in if there is one
        return Claude(model or DEFAULT_MODEL, key=key, base_url=base_url, effort=effort or "low")
    if provider == "gemini":
        from .gemini import BASE_URL, DEFAULT_MODEL, Gemini

        return Gemini(model or DEFAULT_MODEL, key=_need_key("gemini"), base_url=base_url or BASE_URL, thinking=effort)

    if provider == "ollama":
        if not model:
            raise ModelError("say which model, for example ollama:gemma4:26b")
        return Ollama(model, base_url=base_url, vision=vision, effort=effort)

    preset = PRESETS[provider]
    if not (base_url or preset.base_url):
        raise ModelError('the "custom" provider needs --base-url')
    if not (model or preset.default_model):
        raise ModelError(f"say which model, for example {provider}:my-model")
    key = _need_key(preset.key_name) if preset.paid else (get_key(preset.key_name)[0] if preset.key_name else "")
    return OpenAICompatible(
        preset, model or preset.default_model, key=key, base_url=base_url, vision=vision, effort=effort
    )


async def pick_local_model() -> str:
    """The default when nothing is configured: a local Ollama model, or "" if there is none.

    A paid provider is never chosen on its own, even when a key for it is set.
    """
    name = choose(await list_models(), await asyncio.to_thread(gpu_bytes))
    return f"ollama:{name}" if name else ""


def _need_key(provider: str) -> str:
    key, _ = get_key(provider)
    if not key:
        names = " or ".join(ENV_NAMES[provider])
        raise ModelError(f"no API key for {provider}. Set {names}, or run: uv run groundjump key {provider}")
    return key
