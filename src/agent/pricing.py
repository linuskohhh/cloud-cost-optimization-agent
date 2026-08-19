"""Static on-demand EC2 pricing table and right-sizing step-down logic.

The table below is a small, hand-curated reference of us-east-1 Linux
on-demand hourly prices (USD) as published by AWS, used as a fallback when
the AWS Cost Explorer API is unavailable (e.g. in a sandbox/demo account with
no billing access). Prices drift over time -- for a real deployment, refresh
this from the AWS Price List API (see `cost_explorer_client.py` for the
Cost-Explorer-backed alternative, which is preferred when available because
it reflects the account's actual negotiated/discounted rate).

Each family is ordered smallest -> largest so "step down N sizes" is just
list indexing.
"""

from __future__ import annotations

# Hourly on-demand USD, us-east-1, Linux, as of the table's last refresh.
# Source: https://aws.amazon.com/ec2/pricing/on-demand/ (manually curated).
EC2_ONDEMAND_HOURLY_USD_US_EAST_1: dict[str, float] = {
    # Burstable general purpose
    "t3.nano": 0.0052,
    "t3.micro": 0.0104,
    "t3.small": 0.0208,
    "t3.medium": 0.0416,
    "t3.large": 0.0832,
    "t3.xlarge": 0.1664,
    "t3.2xlarge": 0.3328,
    # General purpose
    "m5.large": 0.096,
    "m5.xlarge": 0.192,
    "m5.2xlarge": 0.384,
    "m5.4xlarge": 0.768,
    "m5.8xlarge": 1.536,
    "m5.12xlarge": 2.304,
    "m5.16xlarge": 3.072,
    "m5.24xlarge": 4.608,
    # Compute optimized
    "c5.large": 0.085,
    "c5.xlarge": 0.17,
    "c5.2xlarge": 0.34,
    "c5.4xlarge": 0.68,
    "c5.9xlarge": 1.53,
    "c5.12xlarge": 2.04,
    "c5.18xlarge": 3.06,
    "c5.24xlarge": 4.08,
    # Memory optimized
    "r5.large": 0.126,
    "r5.xlarge": 0.252,
    "r5.2xlarge": 0.504,
    "r5.4xlarge": 1.008,
    "r5.8xlarge": 2.016,
    "r5.12xlarge": 3.024,
    "r5.16xlarge": 4.032,
    "r5.24xlarge": 6.048,
}

# Ordered size progression per instance family, smallest first. Used to find
# "one size down" / "two sizes down" candidates within the SAME family so we
# never recommend crossing families (which could change CPU architecture,
# EBS-optimization defaults, network baseline, etc. -- a human should decide
# a cross-family move, not the agent).
_FAMILY_SIZE_ORDER: dict[str, list[str]] = {
    "t3": ["nano", "micro", "small", "medium", "large", "xlarge", "2xlarge"],
    "m5": ["large", "xlarge", "2xlarge", "4xlarge", "8xlarge", "12xlarge", "16xlarge", "24xlarge"],
    "c5": ["large", "xlarge", "2xlarge", "4xlarge", "9xlarge", "12xlarge", "18xlarge", "24xlarge"],
    "r5": ["large", "xlarge", "2xlarge", "4xlarge", "8xlarge", "12xlarge", "16xlarge", "24xlarge"],
}


class UnknownInstanceTypeError(ValueError):
    """Raised when an instance type isn't in our reference pricing table."""


def _split_instance_type(instance_type: str) -> tuple[str, str]:
    if "." not in instance_type:
        raise UnknownInstanceTypeError(f"Malformed instance type: {instance_type!r}")
    family, size = instance_type.split(".", 1)
    return family, size


def hourly_price(instance_type: str) -> float:
    """Look up the static reference hourly on-demand price for an instance type."""
    try:
        return EC2_ONDEMAND_HOURLY_USD_US_EAST_1[instance_type]
    except KeyError as exc:
        raise UnknownInstanceTypeError(
            f"No static pricing entry for {instance_type!r}. "
            "Add it to EC2_ONDEMAND_HOURLY_USD_US_EAST_1 in pricing.py."
        ) from exc


def monthly_price(instance_type: str, hours_per_month: float = 730.0) -> float:
    return hourly_price(instance_type) * hours_per_month


def step_down_instance_type(instance_type: str, steps: int) -> str:
    """Return the instance type `steps` sizes smaller in the same family.

    Never returns anything smaller than the smallest size in the family --
    right-sizing recommends the smallest available size in that case, it
    never suggests eliminating the instance (that's a separate, human,
    "do we still need this workload at all" decision).
    """
    if steps <= 0:
        return instance_type

    family, size = _split_instance_type(instance_type)
    order = _FAMILY_SIZE_ORDER.get(family)
    if order is None or size not in order:
        # Unknown family/size shape (e.g. a family we haven't curated a size
        # ladder for) -- can't safely step down, so recommend no change.
        raise UnknownInstanceTypeError(
            f"No size ladder known for family {family!r} (instance type {instance_type!r})."
        )

    current_index = order.index(size)
    new_index = max(0, current_index - steps)
    return f"{family}.{order[new_index]}"
