"""Turns "provider:model" into a Model. Adding a provider means adding one branch here."""

from __future__ import annotations

from ..secrets import ENV_NAMES, get_key
from .base import Model, ModelError
from .openai_compat import PRESETS, OpenAICompatible, list_ollama

PROVIDERS = (*PRESETS, "anthropic", "gemini")


def create_model(spec: str, *, base_url: str = "", vision: bool | None = None, effort: str = "") -> Model:
    """`spec` is "provider:model", for example "ollama:gemma4" or "anthropic:claude-haiku-5-5"."""
    provider, _, model = spec.partition(":")
    provider = provider.strip().casefold()
    if provider not in PROVIDERS:
        raise ModelError(f"unknown provider {provider!r}. Use one of: {', '.join(PROVIDERS)}")

    if provider == "anthropic":
        from .anthropic_sdk import DEFAULT_MODEL, Claude

        key, _ = get_key("anthropic")  # without one, the SDK uses its own sign-in if there is one
        return Claude(model or DEFAULT_MODEL, key=key, base_url=base_url, effort=effort or "low")
    if provider == "gemini":
        from .gemini import BASE_URL, DEFAULT_MODEL, Gemini

        return Gemini(model or DEFAULT_MODEL, key=_need_key("gemini"), base_url=base_url or BASE_URL, thinking=effort)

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
    """The default when nothing is configured: a small local Ollama model, or "" if none fits.

    A paid provider is never chosen on its own, even when a key for it is set.
    """
    usable = []
    for entry in await list_ollama():
        abilities = entry.get("capabilities") or []
        if "completion" in abilities and "tools" in abilities and entry.get("size", 0) < 24e9:
            usable.append(("vision" not in abilities, entry["size"], entry["name"]))
    return f"ollama:{min(usable)[2]}" if usable else ""


def _need_key(provider: str) -> str:
    key, _ = get_key(provider)
    if not key:
        names = " or ".join(ENV_NAMES[provider])
        raise ModelError(f"no API key for {provider}. Set {names}, or run: uv run slipstream key {provider}")
    return key
