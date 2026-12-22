from __future__ import annotations

from dataclasses import dataclass, field

DISCLAIMER = (
    "Advisory only: never places orders, never overrides risk and never invents data."
)


@dataclass(frozen=True)
class AdvisoryNote:
    category: str
    severity: str
    message: str
    evidence: dict[str, object] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        return {
            "category": self.category,
            "severity": self.severity,
            "message": self.message,
            "evidence": dict(self.evidence),
        }


@dataclass(frozen=True)
class AdvisoryReport:
    symbol: str
    generated_at: int
    notes: tuple[AdvisoryNote, ...]
    health_ok: bool
    deployment_ready: bool
    disclaimer: str = DISCLAIMER

    def to_dict(self) -> dict[str, object]:
        return {
            "symbol": self.symbol,
            "generated_at": self.generated_at,
            "health_ok": self.health_ok,
            "deployment_ready": self.deployment_ready,
            "disclaimer": self.disclaimer,
            "notes": [note.to_dict() for note in self.notes],
        }
