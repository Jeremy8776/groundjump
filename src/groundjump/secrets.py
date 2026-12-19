"""API keys: from the environment first, then from the OS credential store.

Keys are never printed, logged, or written to a file by Groundjump.
"""

from __future__ import annotations

import os

SERVICE = "groundjump"
ENV_NAMES = {
    "openai": ("OPENAI_API_KEY",),
    "anthropic": ("ANTHROPIC_API_KEY",),
    "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "custom": ("GROUNDJUMP_API_KEY",),
    # For the Muse voice only, see voice/muse.py. It is no model provider. Meta's own examples use MODEL_API_KEY,
    # which is not read: a name that says no company could hold another company's key.
    "meta": ("META_MODEL_API_KEY",),
}


def get_key(provider: str) -> tuple[str, str]:
    """Returns (key, where it came from). Both are empty when there is no key."""
    for name in ENV_NAMES.get(provider, ()):
        if value := os.environ.get(name, "").strip():
            return value, f"environment variable {name}"
    try:
        import keyring

        value = keyring.get_password(SERVICE, provider)
    except Exception:  # noqa: BLE001  (no usable credential store is the same as no key)
        value = None
    return (value, "the OS credential store") if value else ("", "")


def store_key(provider: str, key: str) -> None:
    import keyring

    keyring.set_password(SERVICE, provider, key)


def delete_key(provider: str) -> None:
    import keyring
    import keyring.errors

    try:
        keyring.delete_password(SERVICE, provider)
    except keyring.errors.PasswordDeleteError:
        pass
