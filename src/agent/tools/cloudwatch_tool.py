"""Strands tool: query EC2 utilization from CloudWatch (or demo fixtures)."""

from __future__ import annotations

from strands import tool

from ..cloudwatch_client import CloudWatchClient


def make_cloudwatch_tool(client: CloudWatchClient, default_lookback_days: int = 14):
    """Build a `query_ec2_utilization` tool bound to a specific CloudWatchClient.

    Bound as a closure (rather than a free function) so the tool can carry
    its demo_mode/region configuration without the LLM needing to supply
    AWS-specific plumbing as arguments.
    """

    @tool
    def query_ec2_utilization(
        instance_ids: list[str] | None = None, lookback_days: int = default_lookback_days
    ) -> list[dict]:
        """Fetch CPU and network utilization statistics for EC2 instances.

        Queries CloudWatch (or, in demo mode, a bundled fixture) for average
        and maximum CPU utilization plus average network in/out throughput,
        averaged over the given lookback window. Use this first to gather
        the raw data the cost-calculation tool needs.

        Args:
            instance_ids: Specific EC2 instance IDs to check. If omitted,
                all currently-running instances in the account are checked.
            lookback_days: How many days of history to average over.

        Returns:
            A list of utilization records, one per instance, each with
            instance_id, instance_type, name_tag, avg_cpu_percent,
            max_cpu_percent, avg_network_in_bytes_per_sec,
            avg_network_out_bytes_per_sec, and lookback_days.
        """
        targets = client.list_running_instances()
        if instance_ids:
            wanted = set(instance_ids)
            targets = [t for t in targets if t["instance_id"] in wanted]

        results = []
        for t in targets:
            sample = client.get_utilization(
                instance_id=t["instance_id"],
                instance_type=t["instance_type"],
                name_tag=t.get("name_tag"),
                lookback_days=lookback_days,
            )
            results.append(sample.to_dict())
        return results

    return query_ec2_utilization
