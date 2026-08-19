"""Plain-data types shared across the agent's tools.

Kept dependency-free (stdlib dataclasses only) so they can be imported by
tools, tests, and the Terraform writer without pulling in boto3 or Strands.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class InstanceVerdict(str, Enum):
    IDLE = "idle"
    OVERSIZED = "oversized"
    RIGHT_SIZED = "right_sized"


@dataclass(frozen=True)
class UtilizationSample:
    """CPU/network statistics for one instance over the lookback window."""

    instance_id: str
    instance_type: str
    region: str
    lookback_days: int
    avg_cpu_percent: float
    max_cpu_percent: float
    avg_network_in_bytes_per_sec: float
    avg_network_out_bytes_per_sec: float
    datapoint_count: int
    name_tag: str | None = None

    @property
    def avg_network_bytes_per_sec(self) -> float:
        return self.avg_network_in_bytes_per_sec + self.avg_network_out_bytes_per_sec

    def to_dict(self) -> dict:
        return {
            "instance_id": self.instance_id,
            "instance_type": self.instance_type,
            "region": self.region,
            "lookback_days": self.lookback_days,
            "avg_cpu_percent": self.avg_cpu_percent,
            "max_cpu_percent": self.max_cpu_percent,
            "avg_network_in_bytes_per_sec": self.avg_network_in_bytes_per_sec,
            "avg_network_out_bytes_per_sec": self.avg_network_out_bytes_per_sec,
            "datapoint_count": self.datapoint_count,
            "name_tag": self.name_tag,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "UtilizationSample":
        return cls(**{k: v for k, v in data.items() if not k.startswith("_")})


@dataclass(frozen=True)
class RightsizingRecommendation:
    """The concrete "change X to Y, save $Z/mo" recommendation for one instance."""

    instance_id: str
    name_tag: str | None
    region: str
    verdict: InstanceVerdict
    current_instance_type: str
    recommended_instance_type: str
    current_monthly_cost_usd: float
    recommended_monthly_cost_usd: float
    avg_cpu_percent: float
    avg_network_bytes_per_sec: float
    lookback_days: int
    pricing_source: str
    reasons: list[str] = field(default_factory=list)

    @property
    def monthly_savings_usd(self) -> float:
        return round(self.current_monthly_cost_usd - self.recommended_monthly_cost_usd, 2)

    @property
    def annual_savings_usd(self) -> float:
        return round(self.monthly_savings_usd * 12, 2)

    @property
    def savings_percent(self) -> float:
        if self.current_monthly_cost_usd <= 0:
            return 0.0
        return round((self.monthly_savings_usd / self.current_monthly_cost_usd) * 100, 1)

    def to_dict(self) -> dict:
        return {
            "instance_id": self.instance_id,
            "name_tag": self.name_tag,
            "region": self.region,
            "verdict": self.verdict.value,
            "current_instance_type": self.current_instance_type,
            "recommended_instance_type": self.recommended_instance_type,
            "current_monthly_cost_usd": round(self.current_monthly_cost_usd, 2),
            "recommended_monthly_cost_usd": round(self.recommended_monthly_cost_usd, 2),
            "monthly_savings_usd": self.monthly_savings_usd,
            "annual_savings_usd": self.annual_savings_usd,
            "savings_percent": self.savings_percent,
            "avg_cpu_percent": round(self.avg_cpu_percent, 2),
            "avg_network_bytes_per_sec": round(self.avg_network_bytes_per_sec, 2),
            "lookback_days": self.lookback_days,
            "pricing_source": self.pricing_source,
            "reasons": self.reasons,
        }
