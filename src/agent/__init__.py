"""Cloud Cost Optimization Agent.

An autonomous agent that detects idle/oversized EC2 instances from CloudWatch
utilization data, calculates exact right-sizing savings, and opens a GitHub
Pull Request with the Terraform change for human review. No infrastructure
change is ever applied without a human clicking "approve" in a protected
GitHub Actions environment.
"""

__version__ = "0.1.0"
