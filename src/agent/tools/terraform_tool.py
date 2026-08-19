"""Strands tool: generate the Terraform right-sizing change file/diff."""

from __future__ import annotations

import difflib

from strands import tool

from ..models import RightsizingRecommendation
from ..terraform_writer import generate_terraform_change


def make_terraform_tool(default_terraform_file: str):
    """Build a `generate_terraform_diff` tool bound to a default .tf file path.

    Writing the patched file back to disk (in place) is deliberate and safe:
    this only ever runs against a checked-out feature branch that is about to
    become a Pull Request diff -- it never touches real infrastructure. The
    actual `terraform apply` is a completely separate, human-gated step (see
    .github/workflows/terraform-apply.yml).
    """

    @tool
    def generate_terraform_diff(recommendation: dict, terraform_file_path: str = default_terraform_file) -> dict:
        """Patch a Terraform file's instance_type for one right-sizing recommendation.

        Locates the `aws_instance` resource block whose `# instance_id: ...`
        marker comment matches the recommendation's instance_id, updates its
        `instance_type` to the recommended value, and inserts a comment
        summarizing the recommendation (verdict, CPU/network evidence,
        dollar savings) directly above the resource block. Writes the result
        back to `terraform_file_path` and returns a unified diff.

        Args:
            recommendation: A recommendation dict as produced by
                calculate_rightsizing_savings.
            terraform_file_path: Path to the .tf file containing the
                matching aws_instance resource.

        Returns:
            A dict with file_path, unified_diff (str), and
            instance_type_change (e.g. "m5.2xlarge -> m5.large").
        """
        rec = _recommendation_from_dict(recommendation)

        with open(terraform_file_path, "r", encoding="utf-8") as fh:
            original = fh.read()

        patched = generate_terraform_change(original, rec)

        with open(terraform_file_path, "w", encoding="utf-8") as fh:
            fh.write(patched)

        diff = "".join(
            difflib.unified_diff(
                original.splitlines(keepends=True),
                patched.splitlines(keepends=True),
                fromfile=f"a/{terraform_file_path}",
                tofile=f"b/{terraform_file_path}",
            )
        )

        return {
            "file_path": terraform_file_path,
            "unified_diff": diff,
            "instance_type_change": f"{rec.current_instance_type} -> {rec.recommended_instance_type}",
            "monthly_savings_usd": rec.monthly_savings_usd,
        }

    return generate_terraform_diff


def _recommendation_from_dict(data: dict) -> RightsizingRecommendation:
    from ..models import InstanceVerdict

    return RightsizingRecommendation(
        instance_id=data["instance_id"],
        name_tag=data.get("name_tag"),
        region=data["region"],
        verdict=InstanceVerdict(data["verdict"]),
        current_instance_type=data["current_instance_type"],
        recommended_instance_type=data["recommended_instance_type"],
        current_monthly_cost_usd=data["current_monthly_cost_usd"],
        recommended_monthly_cost_usd=data["recommended_monthly_cost_usd"],
        avg_cpu_percent=data["avg_cpu_percent"],
        avg_network_bytes_per_sec=data["avg_network_bytes_per_sec"],
        lookback_days=data["lookback_days"],
        pricing_source=data["pricing_source"],
        reasons=data.get("reasons", []),
    )
