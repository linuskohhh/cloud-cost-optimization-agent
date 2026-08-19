# Cloud Cost Optimization Agent

An autonomous agent that finds idle and oversized EC2 instances, calculates
**exact dollar savings** from right-sizing them, and opens a GitHub Pull
Request with the Terraform change for a human to review. It never applies an
infrastructure change on its own -- see [Safety Design](#safety-design).

```
CloudWatch (or fixtures) --> classify idle/oversized --> price the resize
        --> patch Terraform --> open PR --> [CI] terraform plan (auto, read-only)
        --> [human] terraform apply (manual, protected environment)
```

## Why this exists

Cost dashboards tell you *that* you're overspending. This agent tells you
*which specific instance*, *what to change it to*, *exactly how much you'll
save per month*, and hands you a ready-to-merge code change -- instead of a
Slack message you have to go translate into a Terraform diff yourself.

## Architecture

| Piece | File | Responsibility |
|---|---|---|
| CloudWatch tool | `src/agent/tools/cloudwatch_tool.py` | Pull avg/max CPU + avg network I/O per instance over a lookback window |
| Cost tool | `src/agent/tools/cost_tool.py` | Classify idle/oversized/right-sized, price the recommended right-size |
| Terraform tool | `src/agent/tools/terraform_tool.py` | Patch the matching `aws_instance` resource block, produce a unified diff |
| Agent | `src/agent/agent.py` | [Strands Agents SDK](https://github.com/strands-agents/sdk-python) `Agent` wired to the three tools above, backed by Claude |
| PR opener | `src/agent/github_pr.py` | Branch + commit + push + `gh pr create` (deterministic Python, **not** a tool the LLM can call) |
| CLI | `src/agent/cli.py` | `ccoa scan` / `ccoa open-pr` / `ccoa agent` entrypoints |

**Detection** (`src/agent/detection.py`): an instance is **idle** when average
CPU is below `IDLE_CPU_THRESHOLD_PCT` (default 10%) *and* average network
throughput is below `IDLE_NETWORK_THRESHOLD_BYTES_PER_SEC` -- both signals
are required so a low-CPU-but-network-bound box (a NAT instance, a proxy)
isn't misclassified as idle. An instance is **oversized** when CPU is below
`OVERSIZED_CPU_THRESHOLD_PCT` (default 40%) but doesn't clear the idle bar.

**Pricing** (`src/agent/pricing.py`, `src/agent/cost_calculator.py`): right-
sizing steps down within the *same instance family* only (idle -> 2 sizes
down, oversized -> 1 size down, floored at the family's smallest size) --
the agent never proposes crossing families, since that can change CPU
architecture or network baseline and deserves a human decision. Dollar
amounts come from a static on-demand reference table by default; if
`USE_COST_EXPLORER=true` and the account has billing access, it instead uses
the account's *actual effective hourly rate* (`ce:GetCostAndUsage`, which
reflects Savings Plan/RI discounts) for the current type, and applies that
same discount ratio to the recommended type's list price.

**Terraform change** (`src/agent/terraform_writer.py`): rather than a full
HCL parser/formatter (which tends to reformat whole files and produce noisy
diffs), this does a targeted regex patch of the `instance_type = "..."` line
inside the specific resource block whose `# instance_id: i-xxxx` marker
comment matches the flagged instance -- see `terraform/ec2_instances.tf` for
the convention. The result is a diff that touches only the lines that
actually change.

## Safety Design

**No infrastructure change ever applies without an explicit human approval
click.** Concretely:

1. The agent's only side effect is opening a PR that changes a `.tf` file.
   It has no `terraform apply` tool, no AWS write credentials required, and
   the Strands `Agent` in `agent.py` is deliberately given only three
   *read-and-plan* tools -- there is no fourth "apply" tool it could decide
   to call.
2. `.github/workflows/terraform-plan.yml` runs automatically on every PR
   touching `terraform/**`. It runs `terraform plan` -- which is read-only,
   it cannot modify anything -- and posts the output as a PR comment so a
   human can see exactly what would change.
3. `.github/workflows/terraform-apply.yml` is the **only** workflow that can
   run `terraform apply`, and:
   - It has **no** `push` or `pull_request` trigger -- only
     `workflow_dispatch` (a human must manually start it from the Actions
     tab or `gh workflow run`).
   - Its job declares `environment: production-apply`. Once that GitHub
     Actions environment has a required-reviewer protection rule configured
     (one-time setup, see below), **GitHub itself pauses the job and won't
     run a single step until a designated human clicks Approve** -- this is
     enforced by GitHub's platform, not by anything in this repo's code, so
     it can't be bypassed by editing the workflow YAML in a PR.
   - It re-runs and prints `terraform plan` immediately before `apply`, so
     the approver's decision and the actual command are visible in the same
     job log.

**One-time setup required** for the gate to be active (GitHub does not
protect an environment by default):

```bash
./scripts/configure_github_environment.sh <your-username>/cloud-cost-optimization-agent
```

This calls the GitHub API to create the `production-apply` environment with
you (or whoever you list) as a required reviewer. You can also do this by
hand: repo **Settings -> Environments -> New environment** -> name it
`production-apply` -> check **Required reviewers** -> add yourself.

## Demo mode (no AWS account needed)

Demo mode is the default (`DEMO_MODE=true`). Instead of calling CloudWatch,
it reads `fixtures/demo_cloudwatch_metrics.json` -- 14 days of synthetic
utilization data for 6 instances defined in `terraform/ec2_instances.tf`,
covering every classification path: idle, oversized, right-sized, a
CPU-idle-but-network-busy edge case, and an already-smallest-size edge case.

```bash
pip install -e ".[dev]"          # or: pip install -r requirements.txt
cp .env.example .env             # defaults are demo-mode already

ccoa scan                        # deterministic pipeline, no LLM/AWS needed
```

```
INSTANCE             NAME             VERDICT    CHANGE                    MONTHLY SAVINGS
--------------------------------------------------------------------------------------------
i-0a1b2c3d4e5f60001  app-server-prod  idle       m5.2xlarge -> m5.large    $210.24
i-0a1b2c3d4e5f60002  batch-worker-01  oversized  c5.4xlarge -> c5.2xlarge  $248.20
i-0a1b2c3d4e5f60003  dev-sandbox      idle       t3.xlarge -> t3.medium    $91.10
i-0a1b2c3d4e5f60006  nat-relay-01     oversized  m5.xlarge -> m5.large     $70.08
--------------------------------------------------------------------------------------------
TOTAL POTENTIAL MONTHLY SAVINGS: $619.62
TOTAL POTENTIAL ANNUAL SAVINGS:  $7,435.44
```

See the generated diff without touching git or GitHub at all:

```bash
ccoa open-pr --instance-id i-0a1b2c3d4e5f60001 --dry-run
```

Actually open the PR (needs `gh auth login` and `GITHUB_REPO` set in `.env`):

```bash
ccoa open-pr --instance-id i-0a1b2c3d4e5f60001
```

Talk to the Strands LLM agent directly (needs `ANTHROPIC_API_KEY`):

```bash
ccoa agent "Find idle instances and summarize the potential savings"
```

### Alternative: LocalStack

The fixture-based demo mode above is the default because it needs zero setup
and is fully deterministic for tests/CI. If you'd rather exercise the real
boto3 code paths against a fake AWS API instead of the fixture shortcut, spin
up [LocalStack](https://localstack.cloud/) and point boto3 at it:

```bash
docker run -d -p 4566:4566 localstack/localstack
export DEMO_MODE=false
export AWS_ENDPOINT_URL=http://localhost:4566
export AWS_ACCESS_KEY_ID=test
export AWS_SECRET_ACCESS_KEY=test
# create a t3.micro instance and CloudWatch metric data in LocalStack, then:
ccoa scan
```

`CloudWatchClient` reads `AWS_ENDPOINT_URL` via boto3's standard environment
variable support, so no code changes are needed to target LocalStack.

## Running against a real AWS account

```bash
# .env
DEMO_MODE=false
AWS_REGION=us-east-1
USE_COST_EXPLORER=true   # optional: needs ce:GetCostAndUsage
GITHUB_REPO=yourname/cloud-cost-optimization-agent
```

Required IAM permissions (read-only):

```
cloudwatch:GetMetricStatistics
ec2:DescribeInstances
ce:GetCostAndUsage        # only if USE_COST_EXPLORER=true
```

Uses boto3's normal credential chain (env vars, `~/.aws/credentials`, SSO,
instance profile, etc.) -- nothing AWS-specific is hardcoded.

```bash
ccoa scan
ccoa open-pr --instance-id i-0123456789abcdef0
```

### Wiring up CI against a real AWS account

`.github/workflows/terraform-plan.yml` and `terraform-apply.yml` both run
`terraform plan`/`apply` against the `terraform/` directory's `aws` provider,
which needs real credentials to talk to AWS. Add these as **repo secrets**
(Settings -> Secrets and variables -> Actions) to enable that:

```
AWS_ACCESS_KEY_ID
AWS_SECRET_ACCESS_KEY
```

(For production use, prefer OIDC + an IAM role over long-lived keys --
swap the `aws-actions/configure-aws-credentials` step's `with:` block for
`role-to-assume: ...` once you've set up an IAM OIDC provider trust.)

**This portfolio repo does not have a live AWS account wired up on
purpose** (it's a public demo repo -- no real credentials belong in it). As
a result, `terraform plan` in CI legitimately fails with `No valid
credential sources found` when you open a PR here. That's expected, not a
bug: it proves the pipeline correctly refuses to plan against infrastructure
it can't authenticate to, rather than silently no-op'ing. The safety gate
(`terraform-apply.yml`'s protected environment) is independent of this and
is fully configured -- see [Safety Design](#safety-design).

## Configuration reference

All of these are environment variables (see `.env.example`):

| Variable | Default | Meaning |
|---|---|---|
| `DEMO_MODE` | `true` | Use fixtures instead of live AWS |
| `AWS_REGION` | `us-east-1` | Region to query |
| `LOOKBACK_DAYS` | `14` | CloudWatch window size |
| `IDLE_CPU_THRESHOLD_PCT` | `10` | Below this avg CPU % => idle candidate |
| `OVERSIZED_CPU_THRESHOLD_PCT` | `40` | Below this avg CPU % => oversized candidate |
| `IDLE_NETWORK_THRESHOLD_BYTES_PER_SEC` | `50000` | Below this avg network throughput => idle-eligible |
| `USE_COST_EXPLORER` | `false` | Use real account pricing instead of the static table |
| `HOURS_PER_MONTH` | `730` | Used to annualize hourly pricing |
| `GITHUB_REPO` | - | `owner/repo` the agent opens PRs against |
| `GITHUB_BASE_BRANCH` | `main` | PR base branch |
| `TERRAFORM_FILE` | `terraform/ec2_instances.tf` | File the terraform tool patches |
| `ANTHROPIC_API_KEY` | - | Only needed for `ccoa agent` |
| `ANTHROPIC_MODEL_ID` | `claude-sonnet-4-5-20250929` | Model used by the Strands agent |

## Testing

```bash
pytest -v
```

24 tests cover `detection.py` (idle/oversized/right-sized classification,
including the CPU-idle-but-network-busy edge case and threshold boundaries),
`pricing.py` and `cost_calculator.py` (exact dollar math, unknown-instance-
type handling, already-smallest-size handling), and `terraform_writer.py`
(the patch only touches the matching resource block, and raises a clear
error when the instance ID isn't found in the file).

## Repo layout

```
cloud-cost-optimization-agent/
├── src/agent/
│   ├── cli.py                  # ccoa scan / open-pr / agent
│   ├── agent.py                # Strands Agent wiring
│   ├── config.py                # env-var configuration
│   ├── models.py                # UtilizationSample, RightsizingRecommendation
│   ├── detection.py             # idle/oversized classification (pure functions)
│   ├── pricing.py               # static pricing table + size-ladder step-down
│   ├── cost_calculator.py       # ties detection + pricing together
│   ├── cloudwatch_client.py     # live CloudWatch or fixture-backed
│   ├── cost_explorer_client.py  # optional real-pricing lookup
│   ├── terraform_writer.py      # regex-based targeted .tf patch
│   ├── github_pr.py             # git/gh branch+commit+push+PR (not an LLM tool)
│   └── tools/                   # the 3 Strands @tool-decorated functions
├── terraform/ec2_instances.tf   # sample "current" infrastructure to right-size
├── fixtures/demo_cloudwatch_metrics.json
├── tests/
├── scripts/configure_github_environment.sh
└── .github/workflows/
    ├── terraform-plan.yml       # runs on PR, posts plan as a comment
    └── terraform-apply.yml      # workflow_dispatch only, protected environment
```

## License

MIT -- see [LICENSE](LICENSE).
