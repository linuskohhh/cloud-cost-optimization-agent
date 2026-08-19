"""Tests for src/agent/cost_calculator.py, pricing.py, and terraform_writer.py."""

from __future__ import annotations

import pytest

from agent.cost_calculator import STATIC_PRICING_SOURCE, build_recommendation
from agent.models import InstanceVerdict, UtilizationSample
from agent.pricing import (
    UnknownInstanceTypeError,
    hourly_price,
    monthly_price,
    step_down_instance_type,
)
from agent.terraform_writer import (
    TerraformResourceNotFoundError,
    apply_rightsizing_to_source,
    generate_terraform_change,
)


def _sample(**overrides) -> UtilizationSample:
    defaults = dict(
        instance_id="i-0a1b2c3d4e5f60001",
        instance_type="m5.2xlarge",
        region="us-east-1",
        lookback_days=14,
        avg_cpu_percent=3.0,
        max_cpu_percent=10.0,
        avg_network_in_bytes_per_sec=1000.0,
        avg_network_out_bytes_per_sec=1000.0,
        datapoint_count=336,
        name_tag="app-server-prod",
    )
    defaults.update(overrides)
    return UtilizationSample(**defaults)


# --- pricing.py --------------------------------------------------------------


def test_hourly_price_known_type():
    assert hourly_price("m5.2xlarge") == pytest.approx(0.384)


def test_hourly_price_unknown_type_raises():
    with pytest.raises(UnknownInstanceTypeError):
        hourly_price("z9.wat")


def test_monthly_price_is_hourly_times_hours():
    assert monthly_price("m5.large", hours_per_month=730) == pytest.approx(0.096 * 730)


def test_step_down_two_sizes():
    assert step_down_instance_type("m5.2xlarge", 2) == "m5.large"


def test_step_down_one_size():
    assert step_down_instance_type("c5.4xlarge", 1) == "c5.2xlarge"


def test_step_down_floors_at_smallest_size():
    # m5.large is already the smallest m5 size -- stepping down further stays put.
    assert step_down_instance_type("m5.large", 2) == "m5.large"


def test_step_down_zero_steps_is_noop():
    assert step_down_instance_type("r5.4xlarge", 0) == "r5.4xlarge"


# --- cost_calculator.py --------------------------------------------------------


def test_idle_instance_produces_recommendation_with_exact_savings():
    sample = _sample(instance_type="m5.2xlarge", avg_cpu_percent=3.0,
                      avg_network_in_bytes_per_sec=1000, avg_network_out_bytes_per_sec=1000)
    rec = build_recommendation(sample)

    assert rec is not None
    assert rec.verdict == InstanceVerdict.IDLE
    assert rec.current_instance_type == "m5.2xlarge"
    assert rec.recommended_instance_type == "m5.large"  # 2 sizes down
    assert rec.pricing_source == STATIC_PRICING_SOURCE

    expected_current = 0.384 * 730
    expected_recommended = 0.096 * 730
    assert rec.current_monthly_cost_usd == pytest.approx(expected_current)
    assert rec.recommended_monthly_cost_usd == pytest.approx(expected_recommended)
    assert rec.monthly_savings_usd == pytest.approx(round(expected_current - expected_recommended, 2))
    assert rec.annual_savings_usd == pytest.approx(rec.monthly_savings_usd * 12)


def test_oversized_instance_steps_down_one_size():
    sample = _sample(instance_type="c5.4xlarge", avg_cpu_percent=25.0,
                      avg_network_in_bytes_per_sec=90_000, avg_network_out_bytes_per_sec=90_000)
    rec = build_recommendation(sample)
    assert rec is not None
    assert rec.verdict == InstanceVerdict.OVERSIZED
    assert rec.recommended_instance_type == "c5.2xlarge"
    assert rec.monthly_savings_usd > 0


def test_right_sized_instance_produces_no_recommendation():
    sample = _sample(instance_type="r5.2xlarge", avg_cpu_percent=55.0,
                      avg_network_in_bytes_per_sec=2_500_000, avg_network_out_bytes_per_sec=2_500_000)
    rec = build_recommendation(sample)
    assert rec is None


def test_already_smallest_size_produces_no_recommendation():
    # Idle by CPU/network, but m5.large can't be stepped down any further.
    sample = _sample(instance_type="m5.large", avg_cpu_percent=2.0,
                      avg_network_in_bytes_per_sec=500, avg_network_out_bytes_per_sec=500)
    rec = build_recommendation(sample)
    assert rec is None


def test_unknown_instance_type_is_skipped_not_raised():
    sample = _sample(instance_type="z9.giant", avg_cpu_percent=1.0,
                      avg_network_in_bytes_per_sec=10, avg_network_out_bytes_per_sec=10)
    rec = build_recommendation(sample)
    assert rec is None


def test_savings_percent_is_consistent_with_dollar_amounts():
    sample = _sample(instance_type="m5.2xlarge", avg_cpu_percent=3.0,
                      avg_network_in_bytes_per_sec=1000, avg_network_out_bytes_per_sec=1000)
    rec = build_recommendation(sample)
    assert rec is not None
    recomputed = round((rec.monthly_savings_usd / rec.current_monthly_cost_usd) * 100, 1)
    assert rec.savings_percent == pytest.approx(recomputed)


# --- terraform_writer.py --------------------------------------------------------

SAMPLE_TF = """\
resource "aws_instance" "app_server" {
  # instance_id: i-0a1b2c3d4e5f60001
  ami           = "ami-0abcdef1234567890"
  instance_type = "m5.2xlarge"

  tags = {
    Name = "app-server-prod"
  }
}

resource "aws_instance" "other" {
  # instance_id: i-0000000000000000f
  ami           = "ami-0abcdef1234567890"
  instance_type = "t3.large"
}
"""


def _rec_for_app_server():
    sample = _sample(instance_type="m5.2xlarge", avg_cpu_percent=3.0,
                      avg_network_in_bytes_per_sec=1000, avg_network_out_bytes_per_sec=1000)
    rec = build_recommendation(sample)
    assert rec is not None
    return rec


def test_patch_only_touches_matching_resource_block():
    rec = _rec_for_app_server()
    patched = apply_rightsizing_to_source(SAMPLE_TF, rec)

    assert 'instance_type = "m5.large"' in patched
    assert 'instance_type = "m5.2xlarge"' not in patched
    # The unrelated "other" resource must be untouched.
    assert 'instance_type = "t3.large"' in patched


def test_patch_raises_when_instance_id_not_found():
    sample = _sample(instance_id="i-doesnotexist")
    rec = build_recommendation(sample)
    assert rec is not None
    with pytest.raises(TerraformResourceNotFoundError):
        apply_rightsizing_to_source(SAMPLE_TF, rec)


def test_generate_terraform_change_inserts_summary_comment():
    rec = _rec_for_app_server()
    patched = generate_terraform_change(SAMPLE_TF, rec)

    assert "Right-sizing recommendation" in patched
    assert "app-server-prod" in patched
    assert f"${rec.monthly_savings_usd:,.2f}" in patched
    # Comment must appear before the resource block it documents.
    comment_index = patched.index("Right-sizing recommendation")
    resource_index = patched.index('resource "aws_instance" "app_server"')
    assert comment_index < resource_index
