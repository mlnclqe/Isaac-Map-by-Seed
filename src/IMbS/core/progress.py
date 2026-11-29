"""Save-file progress that changes floor generation (achievements and event counters).

Every check here was found in isaac-ng.exe. The game reads its PersistentGameData at Manager+0x14: achievements are a
byte per id at +0x38 (so ``[Manager + 0x4C + id]``), event counters an int each at +0x2BC. ``FULL_PROGRESS`` is a
save with everything unlocked, which is what the generator assumed before it could read a save.
"""

from __future__ import annotations

from dataclasses import dataclass

from .profile import GenerationProfile

# Achievement ids.
THE_WOMB = 4  # curses and "super" sins become more common (exe 0x344DC6, 0x33B41C)
EVERYTHING_IS_TERRIBLE = 33  # ... more common again; curses can also hit Basement I (0x344E59, 0x33B458)
STORE_UPGRADES = (151, 152, 153, 154)  # donation machine: shop levels (0x339CD7) and Library layouts (0x33AE94)
PLANETARIUMS = 406  # a rolled Planetarium is only placed once unlocked (0x33AACF)
STRANGE_DOOR = 635  # Depths II keeps the Strange Door cell and its way into Mausoleum/Gehenna (0x3418D9, 0x33C663)
THE_HARBINGERS = 5  # the Horsemen can replace a chapter boss (0x22AA2)
A_FORGOTTEN_HORSEMAN = 66  # Conquest can replace Death (0x22A53)
IT_LIVES = 34  # Womb II has It Lives instead of Mom's Heart (0x2292A)
THE_FORGOTTEN = 390  # the Dark Room grave room can be one of the "bonus" graves (0x33C863)
# Stage type choice (0x346D3D..0x346FB3; the checks read PersistentGameData = Manager+0x14, so id = offset - 0x38).
# level stage -> achievement; stage 7/8 WotL (Utero) needs none.
_STAGE_TYPE_ACHIEVEMENTS = {
    1: {1: 86, 2: 86, 3: 87, 4: 87, 5: 88, 6: 88},  # The Cellar, The Catacombs, The Necropolis
    2: {1: 342, 2: 342, 3: 343, 4: 343, 5: 344, 6: 344, 7: 345, 8: 345},  # Burning / Flooded / Dank / Scarred
    5: {1: 412, 2: 412, 3: 413, 4: 413, 5: 414, 6: 414},  # Dross, Ashpit, Gehenna
}
# Double Trouble arenas are re-rolled while they hold a locked boss (0x3390E3): achievement -> boss subtypes.
_DOUBLE_TROUBLE_LOCKS = {
    16: (20,),  # Steven
    17: (21,),  # C.H.A.D.
    18: (19,),  # Gish
    68: (42,),  # Triachnid
    346: tuple(range(57, 67)),  # Something wicked this way comes!
    347: tuple(range(67, 73)),  # Something wicked this way comes+!
}
# Event counter ids (> 0 counts).
_CURSE_COUNTER = 11  # Manager+0x2FC (0x344E2E): curses at their most common
_SUPER_SIN_COUNTERS = (24, 25)  # Manager+0x330 / +0x334 (0x33B475): "super" sins at 1 in 5


@dataclass(frozen=True)
class SaveProgress:
    achievements: frozenset[int] | None = None  # None: every achievement unlocked
    counters: tuple[int, ...] = ()  # empty: every counter treated as reached
    source: str = ""  # file it was read from, for the status line

    def unlocked(self, achievement: int) -> bool:
        return self.achievements is None or achievement in self.achievements

    def counter(self, index: int) -> int:
        if not self.counters:
            return 1
        return self.counters[index] if 0 <= index < len(self.counters) else 0

    # --- the checks ------------------------------------------------------------

    def curse_rates(self) -> tuple[int, int]:
        """(Normal, Hard) 1-in-N curse chance, exe 0x344D75..0x344E4F."""

        rates = (80, 40)
        if self.unlocked(THE_WOMB):
            rates = (30, 20)
        if self.unlocked(EVERYTHING_IS_TERRIBLE):
            rates = (10, 6)
        if self.counter(_CURSE_COUNTER) > 0:
            rates = (5, 3)
        return rates

    def profile(self) -> GenerationProfile:
        normal, hard = self.curse_rates()
        return GenerationProfile(f"SAVE_{normal}_{hard}", normal, hard,
                                 first_floor_curses=self.unlocked(EVERYTHING_IS_TERRIBLE))

    def super_miniboss_odds(self) -> int:
        odds = 80
        if self.unlocked(THE_WOMB):
            odds = 30
        if self.unlocked(EVERYTHING_IS_TERRIBLE):
            odds = 10
        if any(self.counter(index) for index in _SUPER_SIN_COUNTERS):
            odds = 5
        return odds

    def shop_levels(self) -> tuple[int, int]:
        lv1, lv2, lv3, lv4 = (self.unlocked(a) for a in STORE_UPGRADES)
        return 1 + lv1 + lv3, 1 + lv2 + lv4

    def library_choices(self) -> int:
        """The Library layout subtype is RandomInt(this): 1 + the highest store upgrade (the checks overwrite)."""

        level = 0
        for number, achievement in enumerate(STORE_UPGRADES, start=1):
            if self.unlocked(achievement):
                level = number
        return level + 1

    @property
    def planetariums(self) -> bool:
        return self.unlocked(PLANETARIUMS)

    @property
    def strange_door(self) -> bool:
        return self.unlocked(STRANGE_DOOR)

    def stage_type_unlocked(self, level_stage: int, stage_type: int) -> bool:
        """Whether the floor variant can be chosen: stage type 1 / 2 / 5 at that level (0 and 4 always can)."""

        achievement = _STAGE_TYPE_ACHIEVEMENTS.get(stage_type, {}).get(level_stage)
        return achievement is None or self.unlocked(achievement)

    def double_trouble_locked(self) -> frozenset[int]:
        """Boss subtypes a Double Trouble arena may not hold yet."""

        return frozenset(boss for achievement, bosses in _DOUBLE_TROUBLE_LOCKS.items()
                         if not self.unlocked(achievement) for boss in bosses)

    @property
    def horsemen(self) -> bool:
        return self.unlocked(THE_HARBINGERS)

    @property
    def conquest(self) -> bool:
        return self.unlocked(A_FORGOTTEN_HORSEMAN)

    @property
    def it_lives(self) -> bool:
        return self.unlocked(IT_LIVES)

    @property
    def forgotten_graves(self) -> bool:
        return self.unlocked(THE_FORGOTTEN)

    @property
    def is_full(self) -> bool:
        return self.achievements is None and not self.counters


FULL_PROGRESS = SaveProgress()
