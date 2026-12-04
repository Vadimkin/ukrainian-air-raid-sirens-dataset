"""Ukrainian -> English place names for the *_en.csv files.

Same rules the Telegram-era parser used (translitua 1.3.1, Kyiv city -> "Kyiv City"), so names
stay identical to the history already in the files. Pin translitua: another version may spell differently."""

from functools import lru_cache

from translitua import translit

_SPECIAL = {
    # Official naming
    "м. Київ": "Kyiv City",
    # Volunteer naming
    "Київ": "Kyiv City",
}


@lru_cache(maxsize=None)
def to_en(name: str) -> str:
    if not name:
        return name
    if name in _SPECIAL:
        return _SPECIAL[name]
    return translit(name)
