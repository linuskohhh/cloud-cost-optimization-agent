"""Smoke test that the Strands Agent is wired up with exactly the three
intended tools, and that no fourth ("apply") tool has snuck in.

Does not call the Anthropic API -- AnthropicModel only makes a network call
when the agent is actually invoked, so constructing it with a placeholder
key is enough to verify the wiring without spending real API credits.
"""

from __future__ import annotations

from agent.agent import build_agent
from agent.config import Config


def test_agent_has_exactly_the_three_intended_tools(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-placeholder-not-real")
    config = Config(demo_mode=True, anthropic_api_key="sk-ant-test-placeholder-not-real")

    built = build_agent(config)

    assert set(built.tool_names) == {
        "query_ec2_utilization",
        "calculate_rightsizing_savings",
        "generate_terraform_diff",
    }


def test_agent_has_no_apply_or_push_capable_tool(monkeypatch):
    """Safety-relevant: the agent must never be given a tool that can push
    infrastructure changes or open a PR on its own initiative."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-placeholder-not-real")
    config = Config(demo_mode=True, anthropic_api_key="sk-ant-test-placeholder-not-real")

    built = build_agent(config)

    dangerous_keywords = ("apply", "push", "pr", "deploy", "merge")
    for name in built.tool_names:
        lowered = name.lower()
        assert not any(keyword in lowered for keyword in dangerous_keywords), (
            f"Tool {name!r} looks like it could apply/push changes -- the agent must only "
            "have read/plan tools. PR opening is deliberately kept out of the LLM tool loop."
        )
