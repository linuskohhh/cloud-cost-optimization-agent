terraform {
  required_version = ">= 1.5.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region = var.aws_region
}

variable "aws_region" {
  description = "AWS region the fleet lives in."
  type        = string
  default     = "us-east-1"
}

# NOTE: `# instance_id: i-xxxx` comments below are how the cost optimization
# agent maps a live EC2 instance ID back to its Terraform resource block when
# generating a right-sizing PR (see src/agent/terraform_writer.py). This
# mirrors the metadata you'd track after `terraform import`-ing existing
# infrastructure.

resource "aws_instance" "app_server" {
  # instance_id: i-0a1b2c3d4e5f60001
  ami           = "ami-0abcdef1234567890"
  instance_type = "m5.2xlarge"

  tags = {
    Name = "app-server-prod"
  }
}

# --- Right-sizing recommendation for batch-worker-01 (i-0a1b2c3d4e5f60002) ---
# Verdict: oversized
# c5.4xlarge -> c5.2xlarge
# Avg CPU over 14d: 24.8%  |  Avg network: 275,000 B/s
# Estimated savings: $248.20/mo ($2,978.40/yr, 50.0%)
# Pricing source: static_reference_table
#   - Average CPU 24.8% is below the oversized threshold (40.0%) over the last 14 days.
resource "aws_instance" "batch_worker" {
  # instance_id: i-0a1b2c3d4e5f60002
  ami           = "ami-0abcdef1234567890"
  instance_type = "c5.2xlarge"

  tags = {
    Name = "batch-worker-01"
  }
}

resource "aws_instance" "dev_sandbox" {
  # instance_id: i-0a1b2c3d4e5f60003
  ami           = "ami-0abcdef1234567890"
  instance_type = "t3.xlarge"

  tags = {
    Name = "dev-sandbox"
  }
}

resource "aws_instance" "cache_node" {
  # instance_id: i-0a1b2c3d4e5f60004
  ami           = "ami-0abcdef1234567890"
  instance_type = "r5.2xlarge"

  tags = {
    Name = "cache-node-a"
  }
}

resource "aws_instance" "web_frontend" {
  # instance_id: i-0a1b2c3d4e5f60005
  ami           = "ami-0abcdef1234567890"
  instance_type = "m5.large"

  tags = {
    Name = "web-frontend-01"
  }
}

resource "aws_instance" "nat_relay" {
  # instance_id: i-0a1b2c3d4e5f60006
  ami           = "ami-0abcdef1234567890"
  instance_type = "m5.xlarge"

  tags = {
    Name = "nat-relay-01"
  }
}
