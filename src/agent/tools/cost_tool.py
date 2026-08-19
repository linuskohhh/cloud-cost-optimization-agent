"""Strands tool: classify instances and calculate exact right-sizing savings."""

from __future__ import annotations

from strands import tool

from ..cost_calculator import build_recommendation
from ..cost_explorer_client import CostExplorerClient
from ..models import UtilizationSample


def make_cost_tool(
    idle_cpu_threshold_pct: float = 10.0,
    oversized_cpu_threshold_pct: float = 40.0,
    idle_network_threshold_bytes_per_sec: float = 50_000.0,
    hours_per_month: float = 730.0,
    cost_explorer_client: CostExplorerClient | None = None,
):
    """Build a `calculate_rightsizing_savings` tool bound to fixed thresholds/pricing."""

    @tool
    def calculate_rightsizing_savings(utilization_records: list[dict]) -> list[dict]:
        """Classify instances as idle/oversized/right-sized and price right-sizing.

        For each utilization record (as returned by query_ec2_utilization),
        determines whether the instance is idle, oversized, or already
        right-sized, and -- for idle/oversized instances -- computes the
        exact recommended smaller instance type and the resulting monthly
        and annual dollar savings using either the account's real Cost
        Explorer effective rate or a static on-demand pricing table.

        Args:
            utilization_records: List of utilization dicts as produced by
                query_ec2_utilization (must include instance_id,
                instance_type, avg_cpu_percent, avg_network_in_bytes_per_sec,
                avg_network_out_bytes_per_sec, lookback_days, region).

        Returns:
            A list of recommendation dicts (one per idle/oversized
            instance -- right-sized instances are omitted), each with
            current_instance_type, recommended_instance_type,
            monthly_savings_usd, annual_savings_usd, verdict, and reasons.
        """
        recommendations = []
        for record in utilization_records:
            sample = UtilizationSample.from_dict(record)
            rec = build_recommendation(
                sample,
                idle_cpu_threshold_pct=idle_cpu_threshold_pct,
                oversized_cpu_threshold_pct=oversized_cpu_threshold_pct,
                idle_network_threshold_bytes_per_sec=idle_network_threshold_bytes_per_sec,
                hours_per_month=hours_per_month,
                cost_explorer_client=cost_explorer_client,
            )
            if rec is not None:
                recommendations.append(rec.to_dict())
        return recommendations

    return calculate_rightsizing_savings
