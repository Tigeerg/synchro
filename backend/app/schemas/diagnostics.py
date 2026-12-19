from __future__ import annotations

from pydantic import BaseModel


class DiagnosticsMemory(BaseModel):
    total_bytes: int
    used_bytes: int
    available_bytes: int
    swap_total_bytes: int
    swap_used_bytes: int


class DiagnosticsDisk(BaseModel):
    total_bytes: int
    used_bytes: int
    available_bytes: int
    use_percent: str


class DiagnosticsHost(BaseModel):
    uptime_seconds: float
    cpu_count: int
    cpu_percent: float = 0.0
    load: list[float]
    memory: DiagnosticsMemory
    disk: DiagnosticsDisk


class DiagnosticsContainer(BaseModel):
    name: str
    cpu_percent: float
    memory: str
    state: str


class DiagnosticsApp(BaseModel):
    version: str
    migration: str
    provider: str


class DiagnosticsDb(BaseModel):
    size_bytes: int
    users: int
    conversations: int
    messages: int


class DiagnosticsSnapshot(BaseModel):
    collected_at: str
    stale: bool
    host: DiagnosticsHost
    containers: list[DiagnosticsContainer]
    app: DiagnosticsApp
    db: DiagnosticsDb


class DiagnosticsWorkers(BaseModel):
    at: str
    limit: int
    memory_limit_mb: int
    queue_timeout_seconds: float
    active: int
    waiting: int
    peak_active: int
    peak_waiting: int
    total: int
    rejected: int
    failed: int
    warning: str | None = None


class DiagnosticsSample(BaseModel):
    t: str
    load1: float
    load5: float
    load15: float
    cpu_count: int
    cpu_percent: float = 0.0
    memory_percent: float
    swap_percent: float
    disk_percent: float
    container_cpu_max: float


class DiagnosticsPeaks(BaseModel):
    load1: float
    load5: float
    load15: float
    cpu_percent: float = 0.0
    memory_percent: float
    disk_percent: float
    container_cpu_max: float


class DiagnosticsHistory(BaseModel):
    hours: int
    points: int
    samples: list[DiagnosticsSample]
    peaks: DiagnosticsPeaks


class DiagnosticsLogs(BaseModel):
    service: str
    text: str
