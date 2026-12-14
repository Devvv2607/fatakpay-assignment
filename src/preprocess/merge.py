"""Merged views of adjacent same-speaker utterances (catches words split across lines, E08)."""
from __future__ import annotations

from dataclasses import dataclass

from src.core.types import Call


@dataclass
class MergedView:
    """Concatenation of a run of consecutive same-speaker utterances."""

    speaker: str
    idxs: list[int]
    text: str
    starts: list[int]  # char offset of each utterance inside ``text``

    def locate(self, pos: int) -> int:
        """Return the utterance idx that contains character ``pos`` of the merged text."""
        owner = self.idxs[0]
        for i, st in zip(self.idxs, self.starts):
            if pos >= st:
                owner = i
        return owner


def merged_views(call: Call, sep: str = " ") -> list[MergedView]:
    """Return one view per run of >= 2 consecutive utterances by the same known speaker."""
    views: list[MergedView] = []
    run: list = []
    for u in call.utterances + [None]:
        if run and (u is None or u.speaker != run[-1].speaker or u.speaker == "Unknown"):
            if len(run) >= 2:
                text, starts = "", []
                for r in run:
                    if text:
                        text += sep
                    starts.append(len(text))
                    text += r.text
                views.append(MergedView(run[0].speaker, [r.idx for r in run], text, starts))
            run = []
        if u is not None:
            run.append(u)
    return views
