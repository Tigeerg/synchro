from __future__ import annotations

from pydantic import BaseModel, Field


class ImportReport(BaseModel):
    """Result of importing a .synchro archive into an account.

    Every counter reflects freshly created entities; ``skipped`` lists human-
    readable reasons for entries the importer could not restore (for example a
    file whose checksum did not match).
    """

    projects: int = 0
    conversations: int = 0
    messages: int = 0
    branches: int = 0
    flow_notes: int = 0
    files: int = 0
    provider_profiles: int = 0
    attachments: int = 0
    skipped: list[str] = Field(default_factory=list)
