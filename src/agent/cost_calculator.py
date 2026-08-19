"""Turns a classified instance into an exact-dollar RightsizingRecommendation.

Pricing strategy:
1. If Cost Explorer is enabled and reachable, use the account's actual
   effective hourly rate for the *current* instance type (this captures
   Savings Plan / RI discounts that the static list price can't see), and
   apply that same discount ratio to the static list price of the
   recommended type.
2. Otherwise, fall back to pure static on-demand list pricing for both.

Either way the function is deterministic given its inputs, which is what
makes it unit-testable without touching AWS at all (see
tests/test_cost_calculation.py).
"""

from __future__ import annotations

import logging

from .cost_explorer_client import CostExplorerClient, CostExplorerUnavailableError
from .detection import classify_instance, rightsizing_steps_for_verdict
from .models import InstanceVerdict, RightsizingRecommendation, UtilizationSample
from .pricing import UnknownInstanceTypeError, hourly_price, step_down_instance_type

logger = logging.getLogger(__name__)

STATIC_PRICING_SOURCE = "static_reference_table"
COST_EXPLORER_PRICING_SOURCE = "cost_explorer_effective_rate"


def build_recommendation(
    sample: UtilizationSample,
    idle_cpu_threshold_pct: float = 10.0,
    oversized_cpu_threshold_pct: float = 40.0,
    idle_network_threshold_bytes_per_sec: float = 50_000.0,
    hours_per_month: float = 730.0,
    cost_explorer_client: CostExplorerClient | None = None,
) -> RightsizingRecommendation | None:
    """Classify `sample` and, if it's idle/oversized, price the right-sizing.

    Returns None if the instance is right-sized (nothing to recommend) or if
    the instance type isn't in our pricing table / size ladder (can't safely
    compute a recommendation -- logged, not raised, so one unknown type
    doesn't blow up a whole fleet scan).
    """
    verdict, reasons = classify_instance(
        sample,
        idle_cpu_threshold_pct=idle_cpu_threshold_pct,
        oversized_cpu_threshold_pct=oversized_cpu_threshold_pct,
        idle_network_threshold_bytes_per_sec=idle_network_threshold_bytes_per_sec,
    )

    if verdict == InstanceVerdict.RIGHT_SIZED:
        return None

    steps = rightsizing_steps_for_verdict(verdict)
    try:
        recommended_type = step_down_instance_type(sample.instance_type, steps)
    except UnknownInstanceTypeError as exc:
        logger.warning(
            "Skipping recommendation for %s (%s): %s", sample.instance_id, sample.instance_type, exc
        )
        return None

    if recommended_type == sample.instance_type:
        # Already at the smallest size in its family -- nothing more to recommend.
        return None

    current_hourly, recommended_hourly, pricing_source = _price_both(
        sample.instance_type, recommended_type, sample.lookback_days, cost_explorer_client
    )

    return RightsizingRecommendation(
        instance_id=sample.instance_id,
        name_tag=sample.name_tag,
        region=sample.region,
        verdict=verdict,
        current_instance_type=sample.instance_type,
        recommended_instance_type=recommended_type,
        current_monthly_cost_usd=current_hourly * hours_per_month,
        recommended_monthly_cost_usd=recommended_hourly * hours_per_month,
        avg_cpu_percent=sample.avg_cpu_percent,
        avg_network_bytes_per_sec=sample.avg_network_bytes_per_sec,
        lookback_days=sample.lookback_days,
        pricing_source=pricing_source,
        reasons=reasons,
    )


def _price_both(
    current_type: str,
    recommended_type: str,
    lookback_days: int,
    cost_explorer_client: CostExplorerClient | None,
) -> tuple[float, float, str]:
    static_current = hourly_price(current_type)
    static_recommended = hourly_price(recommended_type)

    if cost_explorer_client is None:
        return static_current, static_recommended, STATIC_PRICING_SOURCE

    try:
        effective_current = cost_explorer_client.get_effective_hourly_rate(current_type, lookback_days)
    except CostExplorerUnavailableError as exc:
        logger.info("Cost Explorer unavailable for %s, using static pricing: %s", current_type, exc)
        return static_current, static_recommended, STATIC_PRICING_SOURCE

    # Apply the account's actual discount ratio (effective / list) for the
    # current type to the recommended type's list price, since Cost Explorer
    # has no usage history for a resize that hasn't happened yet.
    discount_ratio = effective_current / static_current if static_current else 1.0
    effective_recommended = static_recommended * discount_ratio
    return effective_current, effective_recommended, COST_EXPLORER_PRICING_SOURCE
