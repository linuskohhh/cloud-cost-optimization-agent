"""Fetches EC2 CPU/network utilization from CloudWatch -- or, in demo mode,
from a bundled fixture file so the whole pipeline runs without AWS credentials.

Both code paths return the same `UtilizationSample` shape so nothing
downstream needs to know which one ran.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone

from .models import UtilizationSample

logger = logging.getLogger(__name__)


class CloudWatchClient:
    """Abstraction over "where do utilization numbers come from".

    demo_mode=True (default): reads fixtures/demo_cloudwatch_metrics.json,
    which contains pre-computed 14-day CPU/network statistics for a handful
    of synthetic EC2 instances -- some idle, some oversized, some healthy.

    demo_mode=False: queries live CloudWatch via boto3 for the given
    instance IDs, using the Average statistic over the lookback window.
    """

    def __init__(self, demo_mode: bool = True, region: str = "us-east-1", fixtures_dir: str | None = None):
        self.demo_mode = demo_mode
        self.region = region
        self.fixtures_dir = fixtures_dir or os.path.join(
            os.path.dirname(__file__), "..", "..", "fixtures"
        )
        self._boto3_cloudwatch = None
        self._boto3_ec2 = None

    # -- boto3 lazily, so `pip install` for demo-only use doesn't need it wired up ---
    def _cloudwatch(self):
        if self._boto3_cloudwatch is None:
            import boto3  # local import: keeps demo mode usable without boto3 configured

            self._boto3_cloudwatch = boto3.client("cloudwatch", region_name=self.region)
        return self._boto3_cloudwatch

    def _ec2(self):
        if self._boto3_ec2 is None:
            import boto3

            self._boto3_ec2 = boto3.client("ec2", region_name=self.region)
        return self._boto3_ec2

    # ------------------------------------------------------------------
    def list_running_instances(self) -> list[dict]:
        """Return [{instance_id, instance_type, name_tag}, ...] for running instances."""
        if self.demo_mode:
            return self._load_fixture_instances()

        ec2 = self._ec2()
        paginator = ec2.get_paginator("describe_instances")
        instances: list[dict] = []
        for page in paginator.paginate(Filters=[{"Name": "instance-state-name", "Values": ["running"]}]):
            for reservation in page["Reservations"]:
                for inst in reservation["Instances"]:
                    name_tag = next(
                        (t["Value"] for t in inst.get("Tags", []) if t["Key"] == "Name"), None
                    )
                    instances.append(
                        {
                            "instance_id": inst["InstanceId"],
                            "instance_type": inst["InstanceType"],
                            "name_tag": name_tag,
                        }
                    )
        return instances

    def get_utilization(self, instance_id: str, instance_type: str, name_tag: str | None,
                         lookback_days: int) -> UtilizationSample:
        """Return CPU + network stats for one instance over `lookback_days`."""
        if self.demo_mode:
            return self._get_utilization_from_fixture(instance_id, lookback_days)
        return self._get_utilization_live(instance_id, instance_type, name_tag, lookback_days)

    # -- demo mode ---------------------------------------------------------------
    def _fixture_path(self) -> str:
        return os.path.join(self.fixtures_dir, "demo_cloudwatch_metrics.json")

    def _load_fixture(self) -> dict:
        path = self._fixture_path()
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)

    def _load_fixture_instances(self) -> list[dict]:
        data = self._load_fixture()
        return [
            {
                "instance_id": entry["instance_id"],
                "instance_type": entry["instance_type"],
                "name_tag": entry.get("name_tag"),
            }
            for entry in data["instances"]
        ]

    def _get_utilization_from_fixture(self, instance_id: str, lookback_days: int) -> UtilizationSample:
        data = self._load_fixture()
        for entry in data["instances"]:
            if entry["instance_id"] == instance_id:
                return UtilizationSample(
                    instance_id=entry["instance_id"],
                    instance_type=entry["instance_type"],
                    region=data.get("region", "us-east-1"),
                    lookback_days=lookback_days,
                    avg_cpu_percent=entry["avg_cpu_percent"],
                    max_cpu_percent=entry["max_cpu_percent"],
                    avg_network_in_bytes_per_sec=entry["avg_network_in_bytes_per_sec"],
                    avg_network_out_bytes_per_sec=entry["avg_network_out_bytes_per_sec"],
                    datapoint_count=entry.get("datapoint_count", lookback_days * 24),
                    name_tag=entry.get("name_tag"),
                )
        raise KeyError(f"No fixture utilization data for instance {instance_id!r}")

    # -- live CloudWatch -----------------------------------------------------------
    def _get_utilization_live(self, instance_id: str, instance_type: str, name_tag: str | None,
                               lookback_days: int) -> UtilizationSample:
        cw = self._cloudwatch()
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=lookback_days)
        period = 3600  # 1-hour granularity

        def _avg_max(metric_name: str, namespace: str = "AWS/EC2") -> tuple[float, float, int]:
            resp = cw.get_metric_statistics(
                Namespace=namespace,
                MetricName=metric_name,
                Dimensions=[{"Name": "InstanceId", "Value": instance_id}],
                StartTime=start,
                EndTime=end,
                Period=period,
                Statistics=["Average", "Maximum"],
            )
            points = resp.get("Datapoints", [])
            if not points:
                return 0.0, 0.0, 0
            avg = sum(p["Average"] for p in points) / len(points)
            mx = max(p["Maximum"] for p in points)
            return avg, mx, len(points)

        cpu_avg, cpu_max, n = _avg_max("CPUUtilization")
        net_in_avg, _, _ = _avg_max("NetworkIn")
        net_out_avg, _, _ = _avg_max("NetworkOut")

        # CloudWatch's NetworkIn/Out are cumulative bytes per period (1hr here);
        # normalize to bytes/sec for a comparable, human-meaningful number.
        net_in_bps = net_in_avg / period
        net_out_bps = net_out_avg / period

        return UtilizationSample(
            instance_id=instance_id,
            instance_type=instance_type,
            region=self.region,
            lookback_days=lookback_days,
            avg_cpu_percent=cpu_avg,
            max_cpu_percent=cpu_max,
            avg_network_in_bytes_per_sec=net_in_bps,
            avg_network_out_bytes_per_sec=net_out_bps,
            datapoint_count=n,
            name_tag=name_tag,
        )
