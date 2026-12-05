"""
Flavour: the little bits of personality sprinkled on top of her normal lines.

  * pet names   "Docked, Commander."  ->  "Docked, Sweetheart."
  * remarks     a short extra comment after the line, e.g. "Docked. || Try not to scratch the paint."

What she says depends on her mood:
    Neutral            calm, professional, dry remarks
    Friendly / Close   cute remarks and sweet pet names
    Sarcastic          snide remarks (and a little swearing if strong language is on)
    Frustrated         snide and sweary remarks
    Friendly or Close + "Flirty and naughty" switched on (dashboard)   cheeky innuendo
    Rich (see below)   if you carry more than `personality.affection_credits` of exobiology data
                       she gets very affectionate

SAFETY: critical warnings are never touched, and nothing is added in "info" style.
All the words live in voicepacks/default/personality.json - edit them freely.
"""

import random
import re

from personality import moods
from personality.australian import australian_on
from personality.mood_engine import effective_level, effective_mood
import time

from core.identity import sex_label

REMARK_CHANCE = {"off": 0.0, "rare": 0.08, "sometimes": 0.18, "often": 0.32}
PET_NAME_CHANCE = 0.35
REMARK_COOLDOWN_SECONDS = 40
MAX_LINE_CHARS = 150            # long lines (exobiology numbers etc.) are left alone
_COMMANDER = re.compile(r"\bCommander\b(?!\s+[A-Z])")
GOOD_MOODS = ("Friendly", "Close", "Infatuated")
BAD_MOODS = ("Sarcastic", "Frustrated", "Upset")
DRY_CHANCE = 0.35              # of the other remarks, about a third are plain and dry
TONE_CHANCE = 0.45               # of the remarks she makes, this share come from her mood-and-level lines (Tone_<Mood>_L<1-5>)
NEUTRAL_BOOST = 1.6              # she keeps her personality when calm: Neutral makes remarks this much more often
AUSSIE_PET_CHANCE = 0.5            # Australian mode: this share of pet names are Australian (Mate, Legend...)
AUSSIE_REMARK_CHANCE = 0.4         # Australian mode: this share of her remarks are Australian
AUSSIE_FRAME_CHANCE = 0.12         # Australian mode: this share of ordinary lines get a short Australian word at the start or end
AUSSIE_MIN_GAP = 3                 # ...but never two lines in a row, nor again within this many ordinary lines
AUSSIE_REMEMBER = 8                # ...and a word is not used again until this many other frames have been said (a tester heard "She'll be right" over and over)
DARK_HUMOUR_CHANCE = 0.2          # of the remarks she makes, about one in five is gallows humour


class Flavour:
    def __init__(self, dialogue, settings, carried_provider=None, rng=None, clock=time.monotonic, combat_provider=None):
        self.dialogue = dialogue
        self.settings = settings
        self.carried_provider = carried_provider or (lambda: 0)
        self.rng = rng or random.Random()
        self.clock = clock
        self._last_remark = None
        self._aussie_recent = []            # the last few Australian words used (not repeated soon)
        self._aussie_since = AUSSIE_MIN_GAP
        self.combat_provider = combat_provider      # () -> True while you are in a fight: no pet names or remarks then

    def in_combat(self):
        try:
            return bool(self.combat_provider()) if self.combat_provider is not None else False
        except Exception:
            return False

    def quiet_now(self):
        """True in red alert or a fight: no extras of any kind."""
        return bool(getattr(self, "red_alert", False)) or self.in_combat()

    # ---- what is she like right now? ----
    def active(self):
        return self.settings.get("personality.style", "personality") == "personality"

    def rich(self):
        try:
            limit = float(self.settings.get("personality.affection_credits", 500000000))
            return limit > 0 and float(self.carried_provider() or 0) >= limit
        except (TypeError, ValueError):
            return False

    def innuendo_on(self, mood):
        """The dashboard switch is on, and she is Friendly or Close (flirty), Sarcastic or Frustrated (rude), or calm and rich-in-cargo."""
        if not self.settings.get("personality.innuendo", False):
            return False
        return mood in ("Infatuated", "Close", "Friendly", "Sarcastic", "Frustrated", "Upset") or (self.rich() and mood == "Neutral")

    def _innuendo_chance(self, mood, close_chance):
        """Cheekiest when she is Close; less often when Friendly, and when she is in a bad mood."""
        if mood in ("Close", "Infatuated"):
            return close_chance * 0.7                    # less often than before: she should not be flirty all the time
        return close_chance * (0.4 if mood == "Friendly" else 0.4)

    def _dark_remark(self, mood):
        """A little gallows humour, in every mood. Uses the mood's own lines when there are some."""
        if not self.settings.get("personality.dark_humour", True):
            return None
        mature = self._mature()
        key = "Remark_Dark_%s" % moods.base(mood)
        pool = self.dialogue.pool(key, "", mature, False)
        if pool and self.rng.random() < 0.6:
            return self._pick(key)
        return self._pick("Remark_Dark")

    def _mature(self):
        return bool(self.settings.get("speech.allow_mature", False))

    def _pick(self, key):
        # "Male" / "Female" pulls in the Key_Male / Key_Female lines too (handsome, beautiful...)
        line = self.dialogue.pick(key, sex_label(self.settings), self._mature(), False)
        return line.text if line is not None else None

    # ---- pet names ----
    def custom_names(self):
        """The names you typed in the Personality page (comma separated)."""
        raw = self.settings.get("personality.custom_pet_names", "")
        if not isinstance(raw, str):
            return []
        return [n.strip() for n in raw.replace(";", ",").replace("\n", ",").split(",") if n.strip()][:30]

    def _pet_name(self, mood):
        mine = self.custom_names()
        if mine and self.rng.random() < (0.15 if mood in ("Frustrated", "Upset") else 0.55):
            return self.rng.choice(mine)
        if australian_on(self.settings) and self.rng.random() < AUSSIE_PET_CHANCE:
            name = self._pick("PetName_Aussie")
            if name:
                return name
        if self.innuendo_on(mood) and self.rng.random() < self._innuendo_chance(mood, 0.4):
            name = self._pick("PetName_Naughty_Grumpy" if mood in BAD_MOODS else "PetName_Naughty")
            if name:
                return name
        if self.rich() and (mood not in ("Frustrated", "Upset") or self.rng.random() < 0.4):
            return self._pick("PetName_Affection")
        if mood == "Neutral":
            return self._pick("PetName_Neutral")
        if mood in GOOD_MOODS:
            return self._pick("PetName_Cute") if self.rng.random() < 0.5 else self._pick("PetName_Neutral")
        if mood in ("Frustrated", "Upset") and self._mature() and self.rng.random() < 0.5:
            return self._pick("PetName_Sweary")
        return self._pick("PetName_Snide")

    # ---- remarks ----
    def level_factor(self, mood):
        """How chatty her remarks are at this level: warmer = a bit more, and the bad moods are snippiest at level 1."""
        level = effective_level(self.settings)
        if mood in BAD_MOODS:
            return 1.3 - 0.075 * (level - 1)           # level 1: 1.3, level 5: 1.0
        if mood == "Neutral":
            return NEUTRAL_BOOST
        return 0.9 + 0.1 * (level - 1)                 # level 1: 0.9, level 5: 1.3

    def _tone(self, mood):
        """A short aside written for her mood AND level, so each of the 5 steps in a mood sounds a little different."""
        level = effective_level(self.settings)
        # her own level most of the time, but also the levels either side (same mood, nearly the same feeling): three times the lines
        levels = [level, level] + [n for n in (level - 1, level + 1) if 1 <= n <= 5]
        key = "Tone_%s_L%d" % (mood, self.rng.choice(levels))
        return self._pick(key) or self._pick("Tone_%s_L%d" % (mood, level))

    def _remark(self, mood):
        if australian_on(self.settings) and self.rng.random() < AUSSIE_REMARK_CHANCE:
            remark = self._pick("Remark_Aussie")
            if remark:
                return remark
        if self.rng.random() < TONE_CHANCE:
            tone = self._tone(mood)
            if tone:
                return tone
        if self.innuendo_on(mood) and self.rng.random() < self._innuendo_chance(mood, 0.55):
            remark = self._pick("Remark_Innuendo_Grumpy" if mood in BAD_MOODS else "Remark_Innuendo")
            if remark:
                return remark
        if self.rng.random() < DARK_HUMOUR_CHANCE:
            remark = self._dark_remark(mood)
            if remark:
                return remark
        if self.rich() and (mood not in ("Frustrated", "Upset") or self.rng.random() < 0.4):
            return self._pick("Remark_Affection")
        sweary_chance = 0.6 if mood in ("Frustrated", "Upset") else 0.3
        if mood in BAD_MOODS and self._mature() and self.rng.random() < sweary_chance:
            return self._pick("Remark_Sweary")
        if self.rng.random() < DRY_CHANCE:                  # plain, dry remarks in every mood (not everything is a compliment)
            dry = self._pick("Remark_Dry")
            if dry:
                return dry
        if mood == "Neutral":
            return self._pick("Remark_Neutral")
        if mood in GOOD_MOODS:
            if mood in ("Close", "Infatuated") and self.rng.random() < 0.3:
                return self._pick("Remark_Affection") if self.rich() else self._pick("Remark_Cute")
            return self._pick("Remark_Cute")
        return self._pick("Remark_Snide")

    def rename(self, text, always=False):
        """Maybe swap "Commander" for a pet name (no remarks). always=True skips the dice roll."""
        if not self.active() or not text or not self.settings.get("personality.pet_names", True) or self.in_combat():
            return text
        if not _COMMANDER.search(text):
            return text
        chance = 0.7 if self.rich() else PET_NAME_CHANCE
        if always or self.rng.random() < chance:
            name = self._pet_name(effective_mood(self.settings))
            if name:
                return _COMMANDER.sub(name, text, count=1)
        return text

    def _aussie_frame(self, text):
        """Australian mode: a short Australian word before the line, or after it (never after a question)."""
        self._aussie_since += 1
        if self._aussie_since <= AUSSIE_MIN_GAP or self.rng.random() >= AUSSIE_FRAME_CHANCE:
            return text
        opening = text.rstrip().endswith("?") or self.rng.random() < 0.5
        word = self._fresh_aussie_word("Aussie_Open" if opening else "Aussie_Close")
        if not word:
            return text
        self._aussie_since = 0
        return "%s %s" % (word, text.lstrip()) if opening else "%s %s" % (text.rstrip(), word)

    def _fresh_aussie_word(self, key):
        """An Australian word she has not used lately (a few tries; if the pool is tiny, any word but the very last one)."""
        word = None
        for _ in range(8):
            word = self._pick(key)
            if word and word not in self._aussie_recent:
                break
        else:
            if word and self._aussie_recent and word == self._aussie_recent[-1]:
                return None
        if word:
            self._aussie_recent.append(word)
            del self._aussie_recent[:-AUSSIE_REMEMBER]
        return word

    # ---- the one call the speaker makes ----
    def apply(self, text, priority="normal"):
        """Return `text`, possibly with a pet name and/or a remark added."""
        if priority == "critical" or not self.active() or not text or getattr(self, "red_alert", False) or self.in_combat():
            return text                                   # red alert or a fight: no pet names, no remarks
        mood = effective_mood(self.settings)
        text = self.rename(text)

        if "||" in text or len(text) > MAX_LINE_CHARS or "{" in text:
            return text
        if australian_on(self.settings):
            text = self._aussie_frame(text)
        chance = REMARK_CHANCE.get(str(self.settings.get("personality.remarks", "sometimes")).lower(), 0.18)
        if chance > 0:
            chance = min(0.7, chance * self.level_factor(mood))
        if self.rich():
            chance = min(0.6, chance * 2)
        now = self.clock()
        if chance > 0 and (self._last_remark is None or now - self._last_remark >= REMARK_COOLDOWN_SECONDS):
            if self.rng.random() < chance:
                remark = self._remark(mood)
                if remark:
                    self._last_remark = now
                    text = "%s || %s" % (text.rstrip(), remark)
        return text
