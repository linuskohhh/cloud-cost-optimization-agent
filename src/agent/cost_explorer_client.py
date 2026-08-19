"""Optional AWS Cost Explorer integration.

Cost Explorer can tell us the account's *actual effective* hourly cost for
an instance type (accounting for Savings Plans / Reserved Instance discounts),
which is more accurate than the static on-demand list price in pricing.py.

This is intentionally best-effort: Cost Explorer requires a paid/billing-
enabled account and specific IAM permissions (ce:GetCostAndUsage), which most
sandbox/demo accounts don't have. Any failure here falls back to static
pricing -- see `cost_calculator.py`.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)


class CostExplorerUnavailableError(RuntimeError):
    """Raised when Cost Explorer can't answer (no access, no data, disabled)."""


class CostExplorerClient:
    """Thin wrapper around boto3's Cost Explorer (`ce`) client."""

    def __init__(self, region: str = "us-east-1"):
        # Cost Explorer is a global endpoint but the SDK still wants a region.
        self.region = region
        self._client = None

    def _ce(self):
        if self._client is None:
            import boto3

            self._client = boto3.client("ce", region_name=self.region)
        return self._client

    def get_effective_hourly_rate(self, instance_type: str, lookback_days: int) -> float:
        """Return $/hr this account actually paid for `instance_type` recently.

        Computed as (unblended cost over the window) / (usage hours over the
        window), grouped by instance type via the RECORD_TYPE=Usage cost and
        usage report. Raises CostExplorerUnavailableError if Cost Explorer is
        inaccessible or has no usage data for this instance type.
        """
        ce = self._ce()
        end = datetime.now(timezone.utc).date()
        start = end - timedelta(days=lookback_days)

        try:
            resp = ce.get_cost_and_usage(
                TimePeriod={"Start": start.isoformat(), "End": end.isoformat()},
                Granularity="DAILY",
                Metrics=["UnblendedCost", "UsageQuantity"],
                Filter={
                    "And": [
                        {
                            "Dimensions": {
                                "Key": "SERVICE",
                                "Values": ["Amazon Elastic Compute Cloud - Compute"],
                            }
                        },
                        {"Dimensions": {"Key": "INSTANCE_TYPE", "Values": [instance_type]}},
                    ]
                },
                GroupBy=[{"Type": "DIMENSION", "Key": "INSTANCE_TYPE"}],
            )
        except Exception as exc:  # noqa: BLE001 - any CE failure degrades to static pricing
            raise CostExplorerUnavailableError(str(exc)) from exc

        total_cost = 0.0
        total_hours = 0.0
        for day in resp.get("ResultsByTime", []):
            for group in day.get("Groups", []):
                total_cost += float(group["Metrics"]["UnblendedCost"]["Amount"])
                total_hours += float(group["Metrics"]["UsageQuantity"]["Amount"])

        if total_hours <= 0:
            raise CostExplorerUnavailableError(
                f"Cost Explorer returned no usage hours for {instance_type!r} "
                f"in the last {lookback_days} days."
            )
        return total_cost / total_hours
