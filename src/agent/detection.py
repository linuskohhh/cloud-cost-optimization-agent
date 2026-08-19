"""Idle / oversized instance detection.

Pure functions over `UtilizationSample` -- no AWS calls here, which is what
makes this module trivially unit-testable (see tests/test_idle_detection.py).
"""

from __future__ import annotations

from .models import InstanceVerdict, UtilizationSample


def classify_instance(
    sample: UtilizationSample,
    idle_cpu_threshold_pct: float = 10.0,
    oversized_cpu_threshold_pct: float = 40.0,
    idle_network_threshold_bytes_per_sec: float = 50_000.0,
) -> tuple[InstanceVerdict, list[str]]:
    """Classify one instance as idle / oversized / right_sized.

    - IDLE: average CPU is below `idle_cpu_threshold_pct` *and* average
      network throughput is below `idle_network_threshold_bytes_per_sec`.
      Both signals are required so we don't flag a genuinely low-CPU but
      network-bound workload (e.g. a proxy) as idle.
    - OVERSIZED: average CPU is below `oversized_cpu_threshold_pct` but not
      low enough (or network-quiet enough) to count as idle -- the instance
      is doing real work, just not enough to justify its current size.
    - RIGHT_SIZED: everything else.

    Returns (verdict, human_readable_reasons).
    """
    reasons: list[str] = []

    is_cpu_idle = sample.avg_cpu_percent < idle_cpu_threshold_pct
    is_network_idle = sample.avg_network_bytes_per_sec < idle_network_threshold_bytes_per_sec

    if is_cpu_idle and is_network_idle:
        reasons.append(
            f"Average CPU {sample.avg_cpu_percent:.1f}% is below the idle threshold "
            f"({idle_cpu_threshold_pct:.1f}%) over the last {sample.lookback_days} days."
        )
        reasons.append(
            f"Average network throughput {sample.avg_network_bytes_per_sec:,.0f} B/s is below the "
            f"idle threshold ({idle_network_threshold_bytes_per_sec:,.0f} B/s)."
        )
        return InstanceVerdict.IDLE, reasons

    if sample.avg_cpu_percent < oversized_cpu_threshold_pct:
        reasons.append(
            f"Average CPU {sample.avg_cpu_percent:.1f}% is below the oversized threshold "
            f"({oversized_cpu_threshold_pct:.1f}%) over the last {sample.lookback_days} days."
        )
        if is_cpu_idle and not is_network_idle:
            reasons.append(
                f"CPU alone looks idle, but average network throughput "
                f"{sample.avg_network_bytes_per_sec:,.0f} B/s is at or above the idle threshold "
                f"({idle_network_threshold_bytes_per_sec:,.0f} B/s) -- treating as oversized, not idle."
            )
        return InstanceVerdict.OVERSIZED, reasons

    reasons.append(
        f"Average CPU {sample.avg_cpu_percent:.1f}% is at or above the oversized threshold "
        f"({oversized_cpu_threshold_pct:.1f}%) -- instance appears right-sized."
    )
    return InstanceVerdict.RIGHT_SIZED, reasons


def rightsizing_steps_for_verdict(verdict: InstanceVerdict) -> int:
    """How many instance sizes to step down for a given verdict.

    Idle instances are aggressively right-sized (2 sizes down, floor at the
    smallest size in the family); merely oversized instances get a single
    conservative step down.
    """
    if verdict == InstanceVerdict.IDLE:
        return 2
    if verdict == InstanceVerdict.OVERSIZED:
        return 1
    return 0
