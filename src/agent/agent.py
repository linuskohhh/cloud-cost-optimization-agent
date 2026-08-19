"""Builds the Strands Agent: one LLM-orchestrated agent, three tools.

The agent doesn't get a fourth "open a PR" tool on purpose. Opening a PR is a
side effect with real consequences (it notifies people, kicks off CI), and a
"generate + review + then explicitly hand off to git/gh" boundary is safer
than letting an LLM decide on its own to push a branch. See cli.py, where the
PR is opened by deterministic Python code *after* the agent's recommendation
is produced and printed for inspection -- never as a tool call the model
chooses to make mid-conversation.
"""

from __future__ import annotations

from strands import Agent
from strands.models.anthropic import AnthropicModel

from .cloudwatch_client import CloudWatchClient
from .config import Config
from .cost_explorer_client import CostExplorerClient
from .tools import make_cloudwatch_tool, make_cost_tool, make_terraform_tool

SYSTEM_PROMPT = """\
You are a cautious cloud cost optimization agent. Your job is to find idle \
and oversized EC2 instances and produce exact, evidence-backed right-sizing \
recommendations -- never vague advice.

Always follow this order:
1. Call query_ec2_utilization to gather CPU/network data.
2. Call calculate_rightsizing_savings on the result to get concrete, priced \
   recommendations. Do not estimate savings yourself -- always use the tool's numbers.
3. If asked to produce a Terraform change for a specific recommendation, call \
   generate_terraform_diff with that exact recommendation object.

Never claim a change has been applied to real infrastructure. You only ever \
generate a Terraform diff for a human to review in a Pull Request -- you do \
not have the ability to run `terraform apply`, and you should say so if asked.

When summarizing recommendations, always state: the instance ID and name, \
current and recommended instance type, monthly and annual dollar savings, \
and the CPU/network evidence that justified the classification.
"""


def build_agent(config: Config) -> Agent:
    """Construct a Strands Agent wired up with the three cost-optimization tools."""
    cw_client = CloudWatchClient(
        demo_mode=config.demo_mode, region=config.aws_region, fixtures_dir=config.fixtures_dir
    )
    ce_client = CostExplorerClient(region=config.aws_region) if config.use_cost_explorer else None

    tools = [
        make_cloudwatch_tool(cw_client, default_lookback_days=config.lookback_days),
        make_cost_tool(
            idle_cpu_threshold_pct=config.idle_cpu_threshold_pct,
            oversized_cpu_threshold_pct=config.oversized_cpu_threshold_pct,
            idle_network_threshold_bytes_per_sec=config.idle_network_threshold_bytes_per_sec,
            hours_per_month=config.hours_per_month,
            cost_explorer_client=ce_client,
        ),
        make_terraform_tool(default_terraform_file=config.terraform_file),
    ]

    model = AnthropicModel(
        client_args={"api_key": config.anthropic_api_key},
        model_id=config.anthropic_model_id,
        max_tokens=4096,
    )

    return Agent(model=model, tools=tools, system_prompt=SYSTEM_PROMPT)
