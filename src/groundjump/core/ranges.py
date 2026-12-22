"""Sliders in words: what one says to the model, and which number an order means. Pure, for any system.

Invariants: a number is never guessed. One outside the range, or a percentage on a scale that is not known to count in
percent, is a ValueError that names the range, so that the model can write the number it means.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

_NUMBER = re.compile(r"([-+]?\d+(?:\.\d+)?)\s*(%|per ?cent)?", re.I)
_LEADING = re.compile(r"\s*([-+]?\d+(?:\.\d+)?)(?![\d.,:])")


@dataclass(frozen=True)
class Range:
    value: float
    low: float
    high: float
    step: float = 0.0  # the smallest move the app names. 0: it does not say
    label: str = ""  # what the app itself says for this value, such as "40%" or "Medium"

    @property
    def usable(self) -> bool:
        return all(map(math.isfinite, (self.value, self.low, self.high))) and self.low < self.high

    @property
    def between(self) -> str:
        return f"{plain(self.low)} to {plain(self.high)}"

    def words(self) -> str:
        """For the list of elements: "40% (0 to 100)", or "Medium = 2 (0 to 3)" when the label is no number."""
        label = " ".join(self.label.split())
        if not label:
            label = plain(self.value)
        elif not self._labelled_by_value():
            label += f" = {plain(self.value)}"
        return f"{label} ({self.between})"

    def wanted(self, text: str) -> float:
        """The place on the scale that `text` names, such as "40" or "40%"."""
        found = _NUMBER.fullmatch(text.strip())
        if not found:
            raise ValueError(f"it only takes a number from {self.between}")
        number = float(found[1])
        if found[2]:
            if (self.low, self.high) == (0, 1):
                number /= 100
            elif (self.low, self.high) != (0, 100) and not ("%" in self.label and self._labelled_by_value()):
                raise ValueError(f"it does not count in percent. Give a plain number from {self.between}")
        if not self.low <= number <= self.high:
            raise ValueError(f"it only goes from {self.between}")
        return number

    def _labelled_by_value(self) -> bool:
        found = _LEADING.match(self.label)
        return bool(found) and abs(float(found[1]) - self.value) < 1


def plain(number: float) -> str:
    """Without a needless ".0", and without the noise of a float: 0.30000001 is 0.3."""
    return f"{round(number, 3) + 0.0:.12g}"
