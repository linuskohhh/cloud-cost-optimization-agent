"""Command-line entrypoint.

Two ways to drive this project:

  ccoa scan                     Deterministic pipeline (no LLM needed at all):
                                 CloudWatch -> classify -> price -> print table.
                                 This is what demo mode is built around.

  ccoa open-pr --instance-id X  Run the deterministic pipeline, generate the
                                 Terraform diff for one flagged instance, and
                                 open a GitHub PR (or --dry-run to just print
                                 what would happen).

  ccoa agent "<request>"        Hand a natural-language request to the Strands
                                 LLM agent, which decides which tools to call.
                                 Requires ANTHROPIC_API_KEY.

Demo mode (the default) never touches AWS or GitHub credentials for `scan`;
`open-pr` still needs `gh` to be authenticated since opening a PR is
inherently a real GitHub action.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys

from .cloudwatch_client import CloudWatchClient
from .config import load_config
from .cost_calculator import build_recommendation
from .cost_explorer_client import CostExplorerClient
from .github_pr import GitHubPRError, open_rightsizing_pr
from .models import RightsizingRecommendation, UtilizationSample
from .terraform_writer import generate_terraform_change

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("agent.cli")


def run_scan() -> list[RightsizingRecommendation]:
    config = load_config()
    cw = CloudWatchClient(demo_mode=config.demo_mode, region=config.aws_region, fixtures_dir=config.fixtures_dir)
    ce = CostExplorerClient(region=config.aws_region) if config.use_cost_explorer else None

    recommendations: list[RightsizingRecommendation] = []
    for instance in cw.list_running_instances():
        sample: UtilizationSample = cw.get_utilization(
            instance_id=instance["instance_id"],
            instance_type=instance["instance_type"],
            name_tag=instance.get("name_tag"),
            lookback_days=config.lookback_days,
        )
        rec = build_recommendation(
            sample,
            idle_cpu_threshold_pct=config.idle_cpu_threshold_pct,
            oversized_cpu_threshold_pct=config.oversized_cpu_threshold_pct,
            idle_network_threshold_bytes_per_sec=config.idle_network_threshold_bytes_per_sec,
            hours_per_month=config.hours_per_month,
            cost_explorer_client=ce,
        )
        if rec is not None:
            recommendations.append(rec)
    return recommendations


def print_scan_report(recommendations: list[RightsizingRecommendation]) -> None:
    if not recommendations:
        print("No idle or oversized instances found. Fleet looks right-sized.")
        return

    total_monthly = sum(r.monthly_savings_usd for r in recommendations)
    rows = [
        (
            r.instance_id,
            r.name_tag or "-",
            r.verdict.value,
            f"{r.current_instance_type} -> {r.recommended_instance_type}",
            f"${r.monthly_savings_usd:,.2f}",
        )
        for r in recommendations
    ]
    headers = ("INSTANCE", "NAME", "VERDICT", "CHANGE", "MONTHLY SAVINGS")
    widths = [max(len(h), *(len(row[i]) for row in rows)) + 2 for i, h in enumerate(headers)]

    def _fmt_row(cols: tuple[str, ...]) -> str:
        return "".join(c.ljust(w) for c, w in zip(cols, widths))

    print(_fmt_row(headers))
    print("-" * sum(widths))
    for row in rows:
        print(_fmt_row(row))
    print("-" * sum(widths))
    print(f"TOTAL POTENTIAL MONTHLY SAVINGS: ${total_monthly:,.2f}")
    print(f"TOTAL POTENTIAL ANNUAL SAVINGS:  ${total_monthly * 12:,.2f}")


def cmd_scan(_args: argparse.Namespace) -> int:
    recs = run_scan()
    print_scan_report(recs)
    return 0


def cmd_open_pr(args: argparse.Namespace) -> int:
    config = load_config()
    recs = run_scan()
    match = next((r for r in recs if r.instance_id == args.instance_id), None)
    if match is None:
        print(f"No idle/oversized recommendation found for instance {args.instance_id!r}.", file=sys.stderr)
        print("Run `ccoa scan` to see which instances are currently flagged.", file=sys.stderr)
        return 1

    terraform_path = args.terraform_file or config.terraform_file
    with open(terraform_path, "r", encoding="utf-8") as fh:
        original = fh.read()
    patched = generate_terraform_change(original, match)

    if args.dry_run:
        print(f"--- {terraform_path} (dry-run, not written) ---")
        print(patched)
        print(open_rightsizing_pr(os.getcwd(), match, terraform_path, config.github_base_branch, dry_run=True))
        return 0

    with open(terraform_path, "w", encoding="utf-8") as fh:
        fh.write(patched)

    try:
        pr_url = open_rightsizing_pr(
            repo_dir=os.getcwd(),
            recommendation=match,
            terraform_relpath=terraform_path,
            base_branch=config.github_base_branch,
            dry_run=False,
        )
    except GitHubPRError as exc:
        print(f"Failed to open PR: {exc}", file=sys.stderr)
        return 1

    print(f"Opened PR: {pr_url}")
    return 0


def cmd_agent(args: argparse.Namespace) -> int:
    config = load_config()
    if not config.anthropic_api_key:
        print("ANTHROPIC_API_KEY is not set -- the `agent` subcommand needs it to reason "
              "about which tools to call. Use `ccoa scan` for the deterministic pipeline "
              "instead, which needs no LLM key.", file=sys.stderr)
        return 1

    from .agent import build_agent  # imported lazily: pulls in strands, only needed here

    agent = build_agent(config)
    result = agent(args.request)
    print(result)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ccoa", description="AI Cloud Cost Optimization Agent")
    sub = parser.add_subparsers(dest="command", required=True)

    p_scan = sub.add_parser("scan", help="Scan the fleet for idle/oversized instances and print savings.")
    p_scan.set_defaults(func=cmd_scan)

    p_pr = sub.add_parser("open-pr", help="Generate the Terraform diff and open a GitHub PR for one instance.")
    p_pr.add_argument("--instance-id", required=True, help="EC2 instance ID to right-size, e.g. i-0a1b2c3d4e5f60001")
    p_pr.add_argument("--terraform-file", default=None, help="Path to the .tf file to patch (defaults to config).")
    p_pr.add_argument("--dry-run", action="store_true", help="Print the diff and intended PR without touching git/GitHub.")
    p_pr.set_defaults(func=cmd_open_pr)

    p_agent = sub.add_parser("agent", help="Hand a natural-language request to the Strands LLM agent.")
    p_agent.add_argument("request", help='e.g. "Find idle instances and summarize potential savings"')
    p_agent.set_defaults(func=cmd_agent)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
