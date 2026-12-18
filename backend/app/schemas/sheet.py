from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class SheetCellRead(BaseModel):
    """One non-empty (or styled/commented) cell addressed in A1 notation."""

    address: str
    row: int
    col: int
    value: Any = None
    formula: str | None = None
    # T3: approximate value of a simple formula (never authoritative).
    computed_value: Any = None
    computed_status: Literal["ok", "unsupported", "error"] | None = None
    type: str = "empty"
    bold: bool = False
    italic: bool = False
    align: str | None = None
    number_format: str | None = None


class SheetCommentRead(BaseModel):
    address: str
    text: str


class SheetRead(BaseModel):
    name: str
    rows: int
    cols: int
    column_widths: dict[str, float] = Field(default_factory=dict)
    merged_ranges: list[str] = Field(default_factory=list)
    comments: list[SheetCommentRead] = Field(default_factory=list)
    cells: list[SheetCellRead] = Field(default_factory=list)
    truncated: bool = False


class SheetViewerResponse(BaseModel):
    filename: str
    format: str
    sheets: list[SheetRead]
    truncated: bool = False
