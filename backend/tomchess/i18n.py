"""Account language: Czech by default, English as a per-account choice in Settings.

Server-written text (the coach, lessons, opening names) follows the language stored on the player's profile.
"""

from __future__ import annotations

LANGS = ("cs", "en")
DEFAULT_LANG = "cs"
PROFILE_ID = "profile"


def norm(lang: object) -> str:
    return lang if lang in LANGS else DEFAULT_LANG  # type: ignore[return-value]


def profile_lang(profile: dict | None) -> str:
    return norm(((profile or {}).get("settings") or {}).get("language"))


async def account_lang(repo, user_id: str) -> str:
    """The language of the account; profiles from before the setting existed are Czech."""
    found = await repo.get(user_id, PROFILE_ID)
    return profile_lang(found[0] if found else None)
