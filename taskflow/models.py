from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Optional


@dataclass
class Task:
    id: int
    title: str
    due: Optional[date] = None
    done: bool = False
    tags: list[str] = field(default_factory=list)
    every: Optional[str] = None

    def to_dict(self) -> dict:
        data = asdict(self)
        data["due"] = self.due.isoformat() if self.due else None
        if self.every is None:
            del data["every"]  # keep non-recurring tasks in the original file format
        return data

    @classmethod
    def from_dict(cls, data: dict) -> "Task":
        due = data.get("due")
        return cls(
            id=data["id"],
            title=data["title"],
            due=date.fromisoformat(due) if due else None,
            done=data.get("done", False),
            tags=list(data.get("tags", [])),
            every=data.get("every"),
        )
