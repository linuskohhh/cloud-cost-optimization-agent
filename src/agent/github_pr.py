"""Opens a GitHub Pull Request for a right-sizing Terraform change.

Uses the `gh` CLI rather than raw REST calls -- it already knows how to
authenticate (via `gh auth login`), handles the branch-push-PR dance in one
well-tested tool, and is what most Terraform-PR-bot setups use in practice.

Nothing in this module ever runs `terraform apply` or touches real
infrastructure -- it only ever commits a `.tf` file and asks a human to
review it. See README.md "Safety Design" and
.github/workflows/terraform-apply.yml for the actual apply gate.
"""

from __future__ import annotations

import logging
import shutil
import subprocess

from .models import RightsizingRecommendation

logger = logging.getLogger(__name__)


class GitHubPRError(RuntimeError):
    """Raised when git/gh commands fail while opening the PR."""


def _run(cmd: list[str], cwd: str) -> str:
    logger.debug("running: %s (cwd=%s)", " ".join(cmd), cwd)
    result = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if result.returncode != 0:
        raise GitHubPRError(
            f"Command failed: {' '.join(cmd)}\nstdout: {result.stdout}\nstderr: {result.stderr}"
        )
    return result.stdout.strip()


def check_prerequisites() -> None:
    """Raise GitHubPRError with a clear message if git/gh aren't ready to use."""
    if shutil.which("git") is None:
        raise GitHubPRError("git is not installed or not on PATH.")
    if shutil.which("gh") is None:
        raise GitHubPRError("GitHub CLI (gh) is not installed or not on PATH. See https://cli.github.com/")
    result = subprocess.run(["gh", "auth", "status"], capture_output=True, text=True)
    if result.returncode != 0:
        raise GitHubPRError(
            "gh is not authenticated. Run `gh auth login` before opening PRs.\n" + result.stderr
        )


def branch_name_for(recommendation: RightsizingRecommendation) -> str:
    return f"rightsizing/{recommendation.instance_id}-{recommendation.recommended_instance_type}"


def pr_title_for(recommendation: RightsizingRecommendation) -> str:
    label = recommendation.name_tag or recommendation.instance_id
    return (
        f"Right-size {label}: {recommendation.current_instance_type} -> "
        f"{recommendation.recommended_instance_type} (save ${recommendation.monthly_savings_usd:,.2f}/mo)"
    )


def pr_body_for(recommendation: RightsizingRecommendation) -> str:
    r = recommendation
    label = r.name_tag or r.instance_id
    lines = [
        "## Cost Optimization Agent Recommendation",
        "",
        f"**Instance:** `{r.instance_id}` ({label})",
        f"**Verdict:** `{r.verdict.value}`",
        f"**Change:** `{r.current_instance_type}` -> `{r.recommended_instance_type}`",
        "",
        "### Evidence",
        *(f"- {reason}" for reason in r.reasons),
        "",
        "### Savings",
        f"- Monthly: **${r.monthly_savings_usd:,.2f}**",
        f"- Annual: **${r.annual_savings_usd:,.2f}**",
        f"- Reduction: **{r.savings_percent:.1f}%**",
        f"- Pricing source: `{r.pricing_source}`",
        "",
        "### Safety",
        "This PR only changes Terraform source. `terraform plan` will run automatically "
        "and post its output below as a comment. **`terraform apply` requires a human "
        "to manually approve the `production-apply` protected GitHub Actions environment "
        "-- nothing here is applied unattended.**",
        "",
        "_Opened automatically by the Cloud Cost Optimization Agent._",
    ]
    return "\n".join(lines)


def open_rightsizing_pr(
    repo_dir: str,
    recommendation: RightsizingRecommendation,
    terraform_relpath: str,
    base_branch: str = "main",
    dry_run: bool = False,
) -> str:
    """Commit the already-patched Terraform file on a new branch and open a PR.

    Assumes `terraform_relpath` (relative to `repo_dir`) has ALREADY been
    patched on disk (by the terraform_tool) -- this function only handles
    the git/GitHub side: branch, commit, push, PR.

    Returns the PR URL, or (in dry_run mode) a description of what would
    have happened, without touching git or GitHub at all.
    """
    branch = branch_name_for(recommendation)
    title = pr_title_for(recommendation)
    body = pr_body_for(recommendation)

    if dry_run:
        return (
            f"[dry-run] Would create branch '{branch}' off '{base_branch}', "
            f"commit {terraform_relpath}, push, and open PR: {title!r}"
        )

    check_prerequisites()

    _run(["git", "checkout", base_branch], repo_dir)
    _run(["git", "pull", "--ff-only"], repo_dir)
    _run(["git", "checkout", "-b", branch], repo_dir)
    _run(["git", "add", terraform_relpath], repo_dir)
    _run(["git", "commit", "-m", title], repo_dir)
    _run(["git", "push", "-u", "origin", branch], repo_dir)

    pr_url = _run(
        [
            "gh",
            "pr",
            "create",
            "--base",
            base_branch,
            "--head",
            branch,
            "--title",
            title,
            "--body",
            body,
        ],
        repo_dir,
    )
    return pr_url
