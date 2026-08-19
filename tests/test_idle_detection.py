"""Tests for src/agent/detection.py -- the idle/oversized/right-sized classifier."""

from __future__ import annotations

from agent.detection import classify_instance, rightsizing_steps_for_verdict
from agent.models import InstanceVerdict, UtilizationSample


def _sample(**overrides) -> UtilizationSample:
    defaults = dict(
        instance_id="i-test",
        instance_type="m5.2xlarge",
        region="us-east-1",
        lookback_days=14,
        avg_cpu_percent=3.0,
        max_cpu_percent=10.0,
        avg_network_in_bytes_per_sec=1000.0,
        avg_network_out_bytes_per_sec=1000.0,
        datapoint_count=336,
        name_tag="test",
    )
    defaults.update(overrides)
    return UtilizationSample(**defaults)


def test_low_cpu_low_network_is_idle():
    sample = _sample(avg_cpu_percent=2.0, avg_network_in_bytes_per_sec=500, avg_network_out_bytes_per_sec=500)
    verdict, reasons = classify_instance(sample)
    assert verdict == InstanceVerdict.IDLE
    assert reasons


def test_low_cpu_high_network_is_oversized_not_idle():
    """A NAT/proxy-style box: CPU alone looks idle, but real traffic means it's doing work."""
    sample = _sample(
        avg_cpu_percent=4.0, avg_network_in_bytes_per_sec=600_000, avg_network_out_bytes_per_sec=600_000
    )
    verdict, reasons = classify_instance(sample, idle_network_threshold_bytes_per_sec=50_000)
    assert verdict == InstanceVerdict.OVERSIZED
    assert any("network" in r.lower() for r in reasons)


def test_moderate_cpu_is_oversized():
    sample = _sample(avg_cpu_percent=25.0, avg_network_in_bytes_per_sec=1000, avg_network_out_bytes_per_sec=1000)
    verdict, _ = classify_instance(sample, idle_cpu_threshold_pct=10.0, oversized_cpu_threshold_pct=40.0)
    assert verdict == InstanceVerdict.OVERSIZED


def test_high_cpu_is_right_sized():
    sample = _sample(avg_cpu_percent=55.0, avg_network_in_bytes_per_sec=5_000_000, avg_network_out_bytes_per_sec=5_000_000)
    verdict, _ = classify_instance(sample)
    assert verdict == InstanceVerdict.RIGHT_SIZED


def test_boundary_exactly_at_idle_threshold_is_not_idle():
    """avg_cpu_percent == threshold should NOT count as below it (strict <)."""
    sample = _sample(avg_cpu_percent=10.0, avg_network_in_bytes_per_sec=100, avg_network_out_bytes_per_sec=100)
    verdict, _ = classify_instance(sample, idle_cpu_threshold_pct=10.0, oversized_cpu_threshold_pct=40.0)
    assert verdict == InstanceVerdict.OVERSIZED


def test_boundary_exactly_at_oversized_threshold_is_right_sized():
    sample = _sample(avg_cpu_percent=40.0)
    verdict, _ = classify_instance(sample, idle_cpu_threshold_pct=10.0, oversized_cpu_threshold_pct=40.0)
    assert verdict == InstanceVerdict.RIGHT_SIZED


def test_custom_thresholds_are_respected():
    sample = _sample(avg_cpu_percent=15.0, avg_network_in_bytes_per_sec=100, avg_network_out_bytes_per_sec=100)
    # With a permissive 20% idle threshold, 15% CPU now counts as idle.
    verdict, _ = classify_instance(sample, idle_cpu_threshold_pct=20.0, oversized_cpu_threshold_pct=40.0)
    assert verdict == InstanceVerdict.IDLE


def test_rightsizing_steps_idle_is_more_aggressive_than_oversized():
    assert rightsizing_steps_for_verdict(InstanceVerdict.IDLE) == 2
    assert rightsizing_steps_for_verdict(InstanceVerdict.OVERSIZED) == 1
    assert rightsizing_steps_for_verdict(InstanceVerdict.RIGHT_SIZED) == 0
