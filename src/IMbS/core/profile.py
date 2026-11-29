"""Run profile: generation inputs that come from the save file, not from the seed."""

from __future__ import annotations

import os
from dataclasses import dataclass

PROFILE_ENV_VAR = "ISAAC_MAP_GENERATION_PROFILE"


@dataclass(frozen=True)
class GenerationProfile:
    """Curse chance denominators (1 in N) for Normal and Hard.

    The executable holds four pairs picked by save progress (``core.progress.SaveProgress.curse_rates``); the named
    profiles are those pairs for runs without a readable save.
    """

    name: str
    normal_curse_rate: int
    hard_curse_rate: int
    first_floor_curses: bool = True  # False before "Everything Is Terrible!!!": no curse roll on level 1 at all

    def curse_rate(self, difficulty: str) -> int:
        if difficulty == "NORMAL":
            return self.normal_curse_rate
        if difficulty == "HARD":
            return self.hard_curse_rate
        raise ValueError("difficulty must be NORMAL or HARD")


PROFILES = {
    profile.name: profile
    for profile in (
        GenerationProfile("BASE_80_40", 80, 40),
        GenerationProfile("RATE_30_20", 30, 20),
        GenerationProfile("RATE_10_6", 10, 6),
        GenerationProfile("RATE_5_3", 5, 3),  # progressed save; matches in-game dumps
    )
}
# Every in-game dump so far (the user's progressed save) fits RATE_5_3 only; BASE_80_40 gave the app wrong curses.
DEFAULT_PROFILE = PROFILES["RATE_5_3"]


def resolve_profile(value: GenerationProfile | str | None = None) -> GenerationProfile:
    """An explicit profile, a profile name, or the one named by the environment variable."""

    if isinstance(value, GenerationProfile):
        return value
    name = value if value is not None else os.environ.get(PROFILE_ENV_VAR, DEFAULT_PROFILE.name)
    profile = PROFILES.get(str(name).strip().upper())
    if profile is None:
        raise ValueError(f"unknown generation profile {name!r}; expected one of: {', '.join(PROFILES)}")
    return profile
