from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .schema import Schema, SchemaResolver


@dataclass
class Return:
    name: str
    schema: Schema
    description: str | None = None

    @classmethod
    def from_json(cls, data: dict[str, Any], *, schema_resolver: SchemaResolver | None = None) -> "Return":
        if not isinstance(data.get("name"), str):
            raise ValueError("name: expected a string")
        if data.get("description") is not None and not isinstance(data["description"], str):
            raise ValueError("description: expected a string")
        return cls(
            name=data["name"],
            schema=Schema.from_json(data["schema"], resolver=schema_resolver),
            description=data.get("description"),
        )

    def to_json(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"name": self.name, "schema": self.schema.to_json()}
        if self.description is not None:
            payload["description"] = self.description
        return payload
