"""Generates a Terraform change (a real, minimal, reviewable diff) for a
right-sizing recommendation.

Design choice: rather than pulling in a full HCL parser/writer (which tends
to reformat files wholesale and produce noisy diffs), this does a targeted,
regex-based patch of the `instance_type = "..."` line *inside the specific
`resource "aws_instance" "<name>"` block* that matches the recommendation's
instance ID (matched via the block's `# instance_id:` marker comment -- see
terraform/ec2_instances.tf). This keeps the diff to exactly the lines that
change, which is what you want when a human is about to review it in a PR.
"""

from __future__ import annotations

import re

from .models import RightsizingRecommendation

_RESOURCE_BLOCK_RE = re.compile(
    r'resource\s+"aws_instance"\s+"(?P<name>[\w-]+)"\s*\{(?P<body>.*?)\n\}',
    re.DOTALL,
)
_INSTANCE_ID_COMMENT_RE = re.compile(r'#\s*instance_id:\s*(?P<id>i-[0-9a-fA-F]+)')
_INSTANCE_TYPE_LINE_RE = re.compile(r'(?P<prefix>\binstance_type\s*=\s*")(?P<type>[\w.\-]+)(?P<suffix>")')


class TerraformResourceNotFoundError(ValueError):
    """Raised when no resource block in the file matches the instance ID."""


def apply_rightsizing_to_source(terraform_source: str, recommendation: RightsizingRecommendation) -> str:
    """Return `terraform_source` with the matching resource's instance_type patched.

    Matching is done via a `# instance_id: i-xxxx` marker comment expected
    inside the resource block (see the sample terraform/ec2_instances.tf).
    This mirrors how a real Terraform-import workflow tracks the AWS
    resource ID alongside the HCL resource address.
    """
    match = _find_matching_block(terraform_source, recommendation.instance_id)
    if match is None:
        raise TerraformResourceNotFoundError(
            f"No aws_instance resource block with '# instance_id: {recommendation.instance_id}' "
            "found in the given Terraform source."
        )

    block_start, block_end, body = match
    new_body, replaced = _INSTANCE_TYPE_LINE_RE.subn(
        lambda m: f'{m.group("prefix")}{recommendation.recommended_instance_type}{m.group("suffix")}',
        body,
        count=1,
    )
    if not replaced:
        raise TerraformResourceNotFoundError(
            f"Resource block for {recommendation.instance_id} has no `instance_type` attribute to patch."
        )

    return terraform_source[:block_start] + new_body + terraform_source[block_end:]


def _find_matching_block(source: str, instance_id: str) -> tuple[int, int, str] | None:
    for m in _RESOURCE_BLOCK_RE.finditer(source):
        body = m.group("body")
        id_match = _INSTANCE_ID_COMMENT_RE.search(body)
        if id_match and id_match.group("id") == instance_id:
            body_start, body_end = m.span("body")
            return body_start, body_end, body
    return None


def render_recommendation_comment(recommendation: RightsizingRecommendation) -> str:
    """Human-readable summary block placed above the patched resource, and reused
    as the PR body / commit message context."""
    r = recommendation
    label = r.name_tag or r.instance_id
    lines = [
        f"# --- Right-sizing recommendation for {label} ({r.instance_id}) ---",
        f"# Verdict: {r.verdict.value}",
        f"# {r.current_instance_type} -> {r.recommended_instance_type}",
        f"# Avg CPU over {r.lookback_days}d: {r.avg_cpu_percent:.1f}%  |  "
        f"Avg network: {r.avg_network_bytes_per_sec:,.0f} B/s",
        f"# Estimated savings: ${r.monthly_savings_usd:,.2f}/mo "
        f"(${r.annual_savings_usd:,.2f}/yr, {r.savings_percent:.1f}%)",
        f"# Pricing source: {r.pricing_source}",
    ]
    for reason in r.reasons:
        lines.append(f"#   - {reason}")
    return "\n".join(lines)


def generate_terraform_change(terraform_source: str, recommendation: RightsizingRecommendation) -> str:
    """Return the full patched Terraform source, with a recommendation summary
    comment inserted immediately above the modified resource block."""
    patched = apply_rightsizing_to_source(terraform_source, recommendation)
    match = _find_matching_block(patched, recommendation.instance_id)
    assert match is not None  # apply_rightsizing_to_source already validated this
    block_start, _, _ = match
    # Find the start of the `resource "aws_instance" ...` line itself (not just the body)
    resource_line_start = patched.rfind("resource ", 0, block_start)
    comment = render_recommendation_comment(recommendation)
    return patched[:resource_line_start] + comment + "\n" + patched[resource_line_start:]
