from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class Info:
    title: str
    version: str
    description: str | None = None

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> "Info":
        for key in ("title", "version",):
            if not isinstance(data.get(key), str):
                raise ValueError(f"{key}: expected a string")
        if data.get("description") is not None and not isinstance(data["description"], str):
            raise ValueError("description: expected a string")
        return cls(
            title=data["title"],
            version=data["version"],
            description=data.get("description"),
        )

    def to_json(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"title": self.title, "version": self.version}
        if self.description is not None:
            payload["description"] = self.description
        return payload
