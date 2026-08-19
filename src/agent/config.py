"""Central configuration, loaded from environment variables (.env supported).

Every tunable of the agent lives here so the rest of the codebase never reads
os.environ directly. This keeps the "what does this run against and how
aggressive is it" decision in one auditable place.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()


def _bool_env(name: str, default: bool) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


def _float_env(name: str, default: float) -> float:
    val = os.getenv(name)
    return float(val) if val else default


def _int_env(name: str, default: int) -> int:
    val = os.getenv(name)
    return int(val) if val else default


@dataclass(frozen=True)
class Config:
    """Runtime configuration for the cost optimization agent."""

    # --- Demo vs. live AWS -------------------------------------------------
    demo_mode: bool = field(default_factory=lambda: _bool_env("DEMO_MODE", True))
    aws_region: str = field(default_factory=lambda: os.getenv("AWS_REGION", "us-east-1"))

    # --- Detection thresholds ------------------------------------------------
    lookback_days: int = field(default_factory=lambda: _int_env("LOOKBACK_DAYS", 14))
    idle_cpu_threshold_pct: float = field(
        default_factory=lambda: _float_env("IDLE_CPU_THRESHOLD_PCT", 10.0)
    )
    oversized_cpu_threshold_pct: float = field(
        default_factory=lambda: _float_env("OVERSIZED_CPU_THRESHOLD_PCT", 40.0)
    )
    idle_network_threshold_bytes_per_sec: float = field(
        default_factory=lambda: _float_env("IDLE_NETWORK_THRESHOLD_BYTES_PER_SEC", 50_000.0)
    )

    # --- Cost calculation ------------------------------------------------
    use_cost_explorer: bool = field(default_factory=lambda: _bool_env("USE_COST_EXPLORER", False))
    hours_per_month: float = field(default_factory=lambda: _float_env("HOURS_PER_MONTH", 730.0))

    # --- GitHub -------------------------------------------------------------
    github_repo: str | None = field(default_factory=lambda: os.getenv("GITHUB_REPO"))
    github_base_branch: str = field(default_factory=lambda: os.getenv("GITHUB_BASE_BRANCH", "main"))
    terraform_file: str = field(
        default_factory=lambda: os.getenv("TERRAFORM_FILE", "terraform/ec2_instances.tf")
    )

    # --- Anthropic (used by the Strands agent's reasoning model) -----------
    anthropic_model_id: str = field(
        default_factory=lambda: os.getenv("ANTHROPIC_MODEL_ID", "claude-sonnet-4-5-20250929")
    )
    anthropic_api_key: str | None = field(default_factory=lambda: os.getenv("ANTHROPIC_API_KEY"))

    # --- Fixtures -------------------------------------------------------------
    fixtures_dir: str = field(
        default_factory=lambda: os.getenv(
            "FIXTURES_DIR", os.path.join(os.path.dirname(__file__), "..", "..", "fixtures")
        )
    )


def load_config() -> Config:
    return Config()
