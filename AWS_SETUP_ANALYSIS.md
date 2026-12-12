# AWS Task Support Analysis & IAM Setup Guide

## Executive Summary

AWS task support has been added to AlphaCore, mirroring the existing GCP infrastructure. This document analyzes the implementation and provides guidance on creating AWS IAM users (AWS equivalent of GCP service accounts) for both validator and miner operations.

**New (Validation Path):** The sandbox validator now detects `provider` from the task JSON and injects **AWS credentials** into the guest VM for AWS tasks. GCP OAuth tokens are required **only** for GCP tasks.

---

## 1. AWS Task Implementation Overview

### Resources Implemented

The AWS provider includes 21 resource types across networking, compute, storage, messaging, and configuration management:

**Core Infrastructure:**
- `vpc` - Virtual Private Cloud
- `subnet` - VPC subnets
- `default_vpc` - Default VPC reference
- `default_subnet` - Default subnet reference
- `security_group` - Network security rules

**Compute:**
- `ec2_instance` - Virtual machines

**Storage:**
- `s3_bucket` - Object storage buckets
- `s3_object` - Objects within buckets

**Messaging:**
- `sns_topic` - Simple Notification Service topics
- `sqs_queue` - Simple Queue Service queues

**Configuration & Secrets:**
- `ssm_parameter` - Systems Manager Parameter Store

**Logging:**
- `cloudwatch_log_group` - CloudWatch log groups

**Serverless:**
- `lambda_function` - Lambda functions
- `lambda_permission` - Lambda execution permissions

**IAM (Currently Disabled):**
- `iam_role` - IAM roles (empty template - disabled)
- `iam_role_policy_attachment` - IAM policy attachments

**Load Balancing:**
- `load_balancer` - Application/Network Load Balancers
- `load_balancer_listener` - Load balancer listeners
- `load_balancer_target_group` - Target groups
- `load_balancer_target_group_attachment` - Instance attachments

### Task Composition Families

**Single Resource Families:**
- `single_bucket` - S3 bucket only
- `single_queue` - SQS queue only
- `single_topic` - SNS topic only
- `single_log_group` - CloudWatch log group only
- `single_parameter` - SSM parameter only
- `single_vpc` - VPC only

**Composite Families:**
- `network_stack` - VPC + Subnet + Security Group
- `network_with_storage` - Network stack + optional S3/SSM resources
- `messaging_delivery` - SNS + SQS with optional logging/parameters
- `storage_with_messaging` - S3 + SNS with optional SQS/logs
- `parameterized_logging` - CloudWatch + SSM with optional S3
- `storage_with_object` - S3 bucket + object
- `compute_with_network` - Full network stack + EC2 instance + optional resources
- `compute_with_default_network` - EC2 with default VPC/subnet

### Key Differences from GCP

| Aspect | GCP | AWS |
|--------|-----|-----|
| **Provider Config** | `hashicorp/google` | `hashicorp/aws` |
| **Region Selection** | ~20 regions | ~20 regions |
| **IAM Access Grants** | IAM bindings (viewer roles) | **NOT IMPLEMENTED** |
| **Service Account** | Passed as `validator_sa` email | Passed as `validator_sa` (likely ARN) |
| **Authentication** | Service account JSON key | Access Key ID + Secret Access Key |
| **API Enablement** | Explicit API enablement required | Services available by default |

---

## 2. AWS vs GCP: Authentication Concepts

### GCP Service Accounts

**What they are:**
- Dedicated identities for applications/services
- Email-based identity (e.g., `validator@project.iam.gserviceaccount.com`)
- Credentials: JSON key file containing private key

**How they work:**
```json
{
  "type": "service_account",
  "project_id": "my-project",
  "private_key_id": "...",
  "private_key": "-----BEGIN PRIVATE KEY-----\n...",
  "client_email": "validator@project.iam.gserviceaccount.com",
  "client_id": "...",
  "auth_uri": "https://accounts.google.com/o/oauth2/auth",
  "token_uri": "https://oauth2.googleapis.com/token"
}
```

### AWS IAM Users (Equivalent)

**What they are:**
- Permanent identities within an AWS account
- ARN-based identity (e.g., `arn:aws:iam::123456789012:user/validator`)
- Credentials: Access Key ID + Secret Access Key

**How they work:**
```
AWS_ACCESS_KEY_ID=AKIAIOSFODNN7EXAMPLE
AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY
```

### Key Differences

| Feature | GCP Service Account | AWS IAM User |
|---------|---------------------|--------------|
| **Identity Format** | Email address | ARN (Amazon Resource Name) |
| **Credential Type** | JSON key file | Access Key + Secret Key |
| **Rotation** | Create new key, delete old | Create new key, deactivate old |
| **Permissions** | IAM roles/bindings | IAM policies (inline or managed) |
| **Default Access** | None (explicit grants) | None (explicit policies) |

---

## 3. AWS IAM Setup Requirements

### Overview

Similar to GCP requiring 2 service accounts, AWS requires 2 IAM users:

1. **Validator IAM User** - Read-only identity for verification
2. **Miner IAM User** - Full permissions to provision infrastructure via Terraform

### Important: AWS "API Enablement"

**GCP Concept:**
```bash
gcloud services enable compute.googleapis.com
gcloud services enable storage.googleapis.com
```

**AWS Equivalent:**
- ✅ **Most AWS services are enabled by default** in your account
- ❌ **No explicit "API enablement" step required** for standard services
- ⚠️ **Exception:** Some services require opt-in:
  - Regional services (e.g., enabling a region)
  - Preview/beta services
  - Services with compliance requirements (e.g., AWS GovCloud)

**Practical implication:** You can immediately start using EC2, S3, Lambda, etc., without enabling APIs.

---

## 4. Validator IAM User Setup

### Purpose

The validator IAM user serves as a **read-only identity** that:
- Is embedded in task prompts (miners grant it read access)
- Allows validators to verify deployed infrastructure
- **Cannot deploy anything itself** (intentionally permissionless)

### Step-by-Step Creation

#### 4.1. Create the IAM User

```bash
# AWS CLI method
aws iam create-user \
  --user-name alphacore-validator \
  --tags Key=Purpose,Value=AlphaCoreValidator Key=Environment,Value=Production

# Console method:
# 1. Navigate to IAM → Users → Create user
# 2. User name: alphacore-validator
# 3. Tags: Purpose=AlphaCoreValidator, Environment=Production
```

#### 4.2. Create Access Keys

```bash
# Create access key
aws iam create-access-key --user-name alphacore-validator

# Output (SAVE THIS SECURELY):
{
  "AccessKey": {
    "UserName": "alphacore-validator",
    "AccessKeyId": "AKIAIOSFODNN7EXAMPLE",
    "Status": "Active",
    "SecretAccessKey": "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
    "CreateDate": "2026-02-08T10:00:00Z"
  }
}
```

**⚠️ CRITICAL:** Save the `SecretAccessKey` immediately - it's only shown once!

#### 4.3. Attach Read-Only Policies

The validator needs **read-only access** to verify resources:

```bash
# Option 1: AWS Managed ReadOnlyAccess policy (broad, simple)
aws iam attach-user-policy \
  --user-name alphacore-validator \
  --policy-arn arn:aws:iam::aws:policy/ReadOnlyAccess

# Option 2: Custom minimal policy (recommended for security)
# Create custom-validator-policy.json:
```

**Custom Validator Policy** (Minimal Read-Only):

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ReadOnlyEC2",
      "Effect": "Allow",
      "Action": [
        "ec2:Describe*",
        "ec2:Get*",
        "ec2:List*"
      ],
      "Resource": "*"
    },
    {
      "Sid": "ReadOnlyS3",
      "Effect": "Allow",
      "Action": [
        "s3:GetObject",
        "s3:GetObjectVersion",
        "s3:GetBucketLocation",
        "s3:GetBucketVersioning",
        "s3:GetBucketTagging",
        "s3:ListBucket",
        "s3:ListAllMyBuckets"
      ],
      "Resource": "*"
    },
    {
      "Sid": "ReadOnlyLambda",
      "Effect": "Allow",
      "Action": [
        "lambda:GetFunction",
        "lambda:GetFunctionConfiguration",
        "lambda:ListFunctions",
        "lambda:ListTags"
      ],
      "Resource": "*"
    },
    {
      "Sid": "ReadOnlyCloudWatch",
      "Effect": "Allow",
      "Action": [
        "logs:DescribeLogGroups",
        "logs:DescribeLogStreams",
        "logs:GetLogEvents"
      ],
      "Resource": "*"
    },
    {
      "Sid": "ReadOnlySNSSQS",
      "Effect": "Allow",
      "Action": [
        "sns:GetTopicAttributes",
        "sns:ListTopics",
        "sns:ListTagsForResource",
        "sqs:GetQueueAttributes",
        "sqs:ListQueues",
        "sqs:ListQueueTags"
      ],
      "Resource": "*"
    },
    {
      "Sid": "ReadOnlySSM",
      "Effect": "Allow",
      "Action": [
        "ssm:DescribeParameters",
        "ssm:GetParameter",
        "ssm:GetParameters",
        "ssm:ListTagsForResource"
      ],
      "Resource": "*"
    },
    {
      "Sid": "ReadOnlyELB",
      "Effect": "Allow",
      "Action": [
        "elasticloadbalancing:Describe*",
        "elasticloadbalancing:Get*"
      ],
      "Resource": "*"
    }
  ]
}
```

Apply the custom policy:

```bash
# Create the policy
aws iam create-policy \
  --policy-name AlphaCoreValidatorReadOnly \
  --policy-document file://custom-validator-policy.json

# Attach to user (replace ACCOUNT_ID)
aws iam attach-user-policy \
  --user-name alphacore-validator \
  --policy-arn arn:aws:iam::ACCOUNT_ID:policy/AlphaCoreValidatorReadOnly
```

#### 4.4. Get the User ARN

```bash
aws iam get-user --user-name alphacore-validator --query 'User.Arn' --output text

# Output: arn:aws:iam::123456789012:user/alphacore-validator
```

This ARN is the AWS equivalent of the GCP service account email.

---

## 5. Miner IAM User Setup

### Purpose

The miner IAM user has **full permissions** to:
- Provision AWS infrastructure via Terraform
- Deploy the resources specified in tasks
- **Operates within miner's own AWS account** (isolated from validators)

### Step-by-Step Creation

#### 5.1. Create the IAM User

```bash
aws iam create-user \
  --user-name alphacore-miner-terraform \
  --tags Key=Purpose,Value=AlphaCoreMiner Key=Environment,Value=Production
```

#### 5.2. Create Access Keys

```bash
aws iam create-access-key --user-name alphacore-miner-terraform

# Save output securely (same format as validator keys)
```

#### 5.3. Attach Permissions

**Option 1: AdministratorAccess (Simple, Less Secure)**

```bash
aws iam attach-user-policy \
  --user-name alphacore-miner-terraform \
  --policy-arn arn:aws:iam::aws:policy/AdministratorAccess
```

**⚠️ Warning:** This grants full access to everything. Only use in dedicated test accounts!

**Option 2: Custom Terraform Policy (Recommended)**

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "TerraformFullEC2",
      "Effect": "Allow",
      "Action": [
        "ec2:*"
      ],
      "Resource": "*"
    },
    {
      "Sid": "TerraformFullS3",
      "Effect": "Allow",
      "Action": [
        "s3:*"
      ],
      "Resource": "*"
    },
    {
      "Sid": "TerraformFullLambda",
      "Effect": "Allow",
      "Action": [
        "lambda:*"
      ],
      "Resource": "*"
    },
    {
      "Sid": "TerraformFullCloudWatch",
      "Effect": "Allow",
      "Action": [
        "logs:*"
      ],
      "Resource": "*"
    },
    {
      "Sid": "TerraformFullSNSSQS",
      "Effect": "Allow",
      "Action": [
        "sns:*",
        "sqs:*"
      ],
      "Resource": "*"
    },
    {
      "Sid": "TerraformFullSSM",
      "Effect": "Allow",
      "Action": [
        "ssm:*"
      ],
      "Resource": "*"
    },
    {
      "Sid": "TerraformFullELB",
      "Effect": "Allow",
      "Action": [
        "elasticloadbalancing:*"
      ],
      "Resource": "*"
    },
    {
      "Sid": "TerraformIAMRead",
      "Effect": "Allow",
      "Action": [
        "iam:GetUser",
        "iam:GetRole",
        "iam:GetPolicy",
        "iam:ListRoles",
        "iam:ListPolicies",
        "iam:GetAccountSummary"
      ],
      "Resource": "*"
    },
    {
      "Sid": "TerraformStateManagement",
      "Effect": "Allow",
      "Action": [
        "s3:ListBucket",
        "s3:GetObject",
        "s3:PutObject",
        "s3:DeleteObject"
      ],
      "Resource": [
        "arn:aws:s3:::terraform-state-*",
        "arn:aws:s3:::terraform-state-*/*"
      ]
    }
  ]
}
```

Apply:

```bash
aws iam create-policy \
  --policy-name AlphaCoreMinerTerraform \
  --policy-document file://miner-terraform-policy.json

aws iam attach-user-policy \
  --user-name alphacore-miner-terraform \
  --policy-arn arn:aws:iam::ACCOUNT_ID:policy/AlphaCoreMinerTerraform
```

---

## 6. Critical Implementation Gap: AWS IAM Access Grants

### The Problem

**GCP Implementation:**
```python
# GCP grants validator read access via IAM bindings
invariant = Invariant(
    resource_type="google_project_iam_member",
    match={
        "values.role": "roles/viewer",
        "values.member": f"serviceAccount:{validator_sa}"  # validator email
    }
)
```

**AWS Implementation:**
```python
# modules/generation/terraform/providers/aws/resources/iam_role.py
def get_templates() -> list[ResourceTemplate]:
    # IAM resources are disabled for AWS tasks.
    return []
```

**⚠️ CRITICAL GAP:** AWS tasks do not include IAM access grants!

### Why This Matters

**GCP Flow:**
1. Validator generates task with `validator_sa=validator@project.iam.gserviceaccount.com`
2. Task invariants require: "Grant viewer role to validator_sa"
3. Miner's Terraform includes:
   ```hcl
   resource "google_project_iam_member" "validator_viewer" {
     role   = "roles/viewer"
     member = "serviceAccount:validator@project.iam.gserviceaccount.com"
   }
   ```
4. Validator can now read deployed resources

**AWS Flow (MISSING):**
1. Validator generates task with `validator_sa=arn:aws:iam::123456789012:user/alphacore-validator`
2. ❌ **No IAM grant invariants exist**
3. ❌ **Miner doesn't grant validator access**
4. ❌ **Validator cannot verify resources** (they're in miner's account!)

### Required Solution

Implement AWS IAM resource grants similar to GCP:

**Option 1: IAM Policies**
```python
# aws/resources/iam_user_policy.py (needs to be created)
def _grant_validator_read_access(ctx: TemplateContext) -> ResourceInstance:
    validator_arn = ctx.validator_sa
    policy_name = f"validator-read-{ctx.nonce[:8]}"
    
    # Policy granting read access to validator
    invariant = Invariant(
        resource_type="aws_iam_user_policy",
        match={
            "values.user": validator_arn.split('/')[-1],  # Extract username
            "values.policy": {
                "Statement": [{
                    "Effect": "Allow",
                    "Action": ["ec2:Describe*", "s3:Get*", "s3:List*"],
                    "Resource": "*"
                }]
            }
        }
    )
    return ResourceInstance(invariants=[invariant], ...)
```

**Option 2: Resource-Based Policies** (Preferred for S3, Lambda)
```python
# aws/resources/s3_bucket_policy.py
def _grant_validator_s3_access(ctx: TemplateContext) -> ResourceInstance:
    bucket_name = ctx.shared["bucket"]["name"]
    validator_arn = ctx.validator_sa
    
    invariant = Invariant(
        resource_type="aws_s3_bucket_policy",
        match={
            "values.bucket": bucket_name,
            "values.policy": {
                "Statement": [{
                    "Principal": {"AWS": validator_arn},
                    "Action": ["s3:GetObject", "s3:ListBucket"],
                    "Resource": [
                        f"arn:aws:s3:::{bucket_name}",
                        f"arn:aws:s3:::{bucket_name}/*"
                    ]
                }]
            }
        }
    )
    return ResourceInstance(invariants=[invariant], ...)
```

---

## 7. Dual-Provider Support (GCP + AWS)

### Overview

Validators need to support **BOTH GCP and AWS simultaneously**. During validation:
- Tasks specify their provider (`task.provider` = "gcp" or "aws")
- Validators use corresponding credentials based on the task provider
- Separate service accounts/IAM users for each cloud

### Architecture

```
Validator
   │
   ├─ GCP Credentials
   │  ├─ Service Account JSON
   │  └─ Validator SA Email
   │
   ├─ AWS Credentials
   │  ├─ Access Key ID + Secret
   │  └─ Validator IAM User ARN
   │
   └─ Task Dispatch
      │
      ├─ Task (provider="gcp")
      │  └─ Uses GCP credentials for verification
      │
      └─ Task (provider="aws")
         └─ Uses AWS credentials for verification
```

### Validator Configuration

**Environment Variables (Both Providers):**
```bash
# GCP credentials for validator
export ALPHACORE_GCP_CREDS_FILE=/path/to/gcp-creds.json
export ALPHACORE_GCP_VALIDATOR_SA=validator@project.iam.gserviceaccount.com

# AWS credentials for validator
export AWS_ACCESS_KEY_ID=AKIAIOSFODNN7EXAMPLE
export AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY
export AWS_DEFAULT_REGION=us-east-1
export ALPHACORE_AWS_VALIDATOR_SA=arn:aws:iam::123456789012:user/alphacore-validator
```

**Launch Command (Dual-Provider):**
```bash
bash scripts/validator/process/launch_validator.sh \
  --wallet-name validator-wallet \
  --hotkey validator-hotkey \
  --network finney \
  --netuid 66 \
  --gcp-creds-file /path/to/gcp-creds.json \
  --aws-access-key-id AKIAIOSFODNN7EXAMPLE \
  --aws-secret-access-key wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY \
  --timed --tick-seconds 1800
```

### Validation API Changes Required

The Validation API must be updated to support both providers:

**Current (GCP-only):**
```python
# modules/evaluation/validation/sandbox/validate.py
def validate_task(task_json, workspace_zip, gcp_creds_file):
    # Only GCP credentials available
    # Only GCP API calls possible
    pass
```

**Required (Dual-Provider):**
```python
# modules/evaluation/validation/sandbox/validate.py
def validate_task(task_json, workspace_zip, 
                  gcp_creds_file=None, 
                  aws_access_key_id=None,
                  aws_secret_access_key=None):
    """
    Validate task using appropriate cloud credentials.
    
    Args:
        task_json: Task specification with provider field
        workspace_zip: Miner submission
        gcp_creds_file: GCP service account JSON (for provider="gcp")
        aws_access_key_id: AWS access key (for provider="aws")
        aws_secret_access_key: AWS secret key (for provider="aws")
    """
    provider = task_json.get("provider", "gcp")
    
    if provider == "gcp":
        if not gcp_creds_file:
            raise ValueError("GCP credentials required for GCP tasks")
        # Use GCP credentials for verification
        os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = gcp_creds_file
        
    elif provider == "aws":
        if not aws_access_key_id or not aws_secret_access_key:
            raise ValueError("AWS credentials required for AWS tasks")
        # Use AWS credentials for verification
        os.environ["AWS_ACCESS_KEY_ID"] = aws_access_key_id
        os.environ["AWS_SECRET_ACCESS_KEY"] = aws_secret_access_key
    
    else:
        raise ValueError(f"Unsupported provider: {provider}")
    
    # Continue with validation...
```

### Task Generation Updates

**Task Model (Already Has Provider Field):**
```python
# modules/models.py
@dataclass
class TerraformTask:
    engine: str
    provider: str  # "gcp" or "aws"
    validator_sa: str  # Email (GCP) or ARN (AWS)
    spec: TaskSpec
```

**Generator Selection:**
```python
# neurons/validator.py
def generate_task(self):
    # Select provider (random or configured)
    provider = random.choice(["gcp", "aws"])
    
    if provider == "gcp":
        validator_sa = self.gcp_validator_sa  # Email
        task = gcp_task_bank.build_task(validator_sa)
    
    elif provider == "aws":
        validator_sa = self.aws_validator_sa  # ARN
        task = aws_task_bank.build_task(validator_sa)
    
    return task
```

### Credential Loading Pattern

**Validator Initialization:**
```python
class AlphaCoreValidator:
    def __init__(self, config):
        # Load GCP credentials
        self.gcp_creds_file = os.getenv("ALPHACORE_GCP_CREDS_FILE")
        self.gcp_validator_sa = self._load_gcp_sa(self.gcp_creds_file)
        
        # Load AWS credentials
        self.aws_access_key_id = os.getenv("AWS_ACCESS_KEY_ID")
        self.aws_secret_access_key = os.getenv("AWS_SECRET_ACCESS_KEY")
        self.aws_validator_sa = os.getenv("ALPHACORE_AWS_VALIDATOR_SA")
        
        # Validate at least one provider is configured
        has_gcp = bool(self.gcp_creds_file and self.gcp_validator_sa)
        has_aws = bool(self.aws_access_key_id and self.aws_secret_access_key)
        
        if not (has_gcp or has_aws):
            raise RuntimeError("At least one cloud provider must be configured")
        
        bt.logging.info(f"Providers enabled: GCP={has_gcp}, AWS={has_aws}")
    
    def _load_gcp_sa(self, creds_file):
        if not creds_file or not os.path.exists(creds_file):
            return None
        with open(creds_file) as f:
            return json.load(f)["client_email"]
    
    def validate_submission(self, task, submission):
        if task.provider == "gcp":
            return self._validate_gcp(task, submission)
        elif task.provider == "aws":
            return self._validate_aws(task, submission)
        else:
            raise ValueError(f"Unsupported provider: {task.provider}")
    
    def _validate_gcp(self, task, submission):
        # Use self.gcp_creds_file
        # Call validation API with GCP credentials
        pass
    
    def _validate_aws(self, task, submission):
        # Use self.aws_access_key_id, self.aws_secret_access_key
        # Call validation API with AWS credentials
        pass
```

### Launch Script Updates Required

**scripts/validator/process/launch_validator.sh:**

Currently accepts `--gcp-creds-file`, needs AWS equivalents:

```bash
# Add AWS credential flags
--aws-access-key-id <KEY>
--aws-secret-access-key <SECRET>
--aws-region <REGION>
--aws-validator-sa <ARN>
```

**Environment file generation:**
```bash
# env/${NETWORK}/validator-${WALLET_NAME}-${WALLET_HOTKEY}.env

# GCP (existing)
ALPHACORE_GCP_CREDS_FILE="/path/to/gcp-creds.json"

# AWS (add these)
AWS_ACCESS_KEY_ID="AKIAIOSFODNN7EXAMPLE"
AWS_SECRET_ACCESS_KEY="wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
AWS_DEFAULT_REGION="us-east-1"
ALPHACORE_AWS_VALIDATOR_SA="arn:aws:iam::123456789012:user/alphacore-validator"
```

### Configuration & Usage

**Environment Variables:**
```bash
# Miner's Terraform execution credentials
export AWS_ACCESS_KEY_ID=AKIAMINEREXAMPLE123456
export AWS_SECRET_ACCESS_KEY=minerSecretKey123456789
export AWS_DEFAULT_REGION=us-west-2
```

**Terraform Provider Configuration:**
```hcl
terraform {
  required_version = ">= 1.14.0"
  
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region = var.region
  
  # Credentials from environment variables:
  # AWS_ACCESS_KEY_ID
  # AWS_SECRET_ACCESS_KEY
}
```

---

## 8. Terraform Provider Mirror Requirements

### GCP Mirror (Current)
```bash
# modules/evaluation/validation/sandbox/setup.sh
terraform-1.14.0
  ├── hashicorp/google (7.12.0)
  ├── hashicorp/google-beta (7.12.0)
  └── hashicorp/random (3.7.2)
```

### AWS Mirror (Required)

Add to `modules/evaluation/validation/sandbox/setup.sh`:

```bash
# Download AWS provider for mirror
download_provider "hashicorp/aws" "5.82.0"

# Directory structure:
# ~/.terraform.d/plugins/
#   registry.terraform.io/
#     hashicorp/
#       aws/
#         5.82.0/
#           linux_amd64/
#             terraform-provider-aws_v5.82.0
```

**Miner Terraform Constraints:**
```hcl
terraform {
  required_version = "1.14.0"  # Must match validator mirror
  
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "5.82.0"  # Must match validator mirror
    }
  }
}
```

---

## 9. Security Best Practices

### Validator Security

✅ **Do:**
- Use dedicated IAM user (not root account)
- Rotate access keys every 90 days
- Enable CloudTrail logging for validator actions
- Use read-only policies only
- Store credentials in secure key management (AWS Secrets Manager, HashiCorp Vault)

❌ **Don't:**
- Use root account credentials
- Grant write permissions to validator
- Share validator credentials across multiple validators
- Commit credentials to git

### Miner Security

✅ **Do:**
- Use dedicated AWS account for mining (isolated from production)
- Implement Terraform state backend with encryption
- Enable CloudTrail + VPC Flow Logs
- Set up billing alerts (avoid surprise costs)
- Use resource tagging for cost tracking
- Implement automated cleanup (avoid orphaned resources)

❌ **Don't:**
- Use production AWS account for mining
- Grant more permissions than needed
- Run without cost monitoring
- Skip cleanup of test resources

### Credential Rotation

**Validator Keys:**
```bash
# Create new key
aws iam create-access-key --user-name alphacore-validator

# Update validator configuration with new key
# ... restart validator ...

# Deactivate old key
aws iam update-access-key \
  --user-name alphacore-validator \
  --access-key-id OLD_KEY_ID \
  --status Inactive

# Delete old key after confirming new key works
aws iam delete-access-key \
  --user-name alphacore-validator \
  --access-key-id OLD_KEY_ID
```

**Miner Keys:** (Same process)

---

## 10. Cost Implications

### GCP vs AWS Cost Differences

| Service | GCP | AWS | Notes |
|---------|-----|-----|-------|
| **API Calls** | Charged per API call | Mostly free (with exceptions) | AWS API calls are generally free |
| **Data Transfer** | Egress charged | Egress charged | Similar pricing |
| **Compute** | Similar pricing | Similar pricing | EC2 vs Compute Engine |
| **Storage** | Similar pricing | Similar pricing | GCS vs S3 |

### AWS-Specific Costs

**Free tier eligible (first 12 months):**
- EC2: 750 hours/month of t2.micro/t3.micro
- S3: 5GB storage, 20K GET requests, 2K PUT requests
- Lambda: 1M free requests, 400K GB-seconds compute
- CloudWatch: 5GB log ingestion

**Ongoing costs:**
- EC2 instances: $0.0116/hour (t3.micro us-east-1)
- S3 storage: $0.023/GB/month
- Data transfer out: $0.09/GB (first 10TB)
- NAT Gateway: $0.045/hour + $0.045/GB processed

### Cost Optimization

```bash
# Enable AWS Cost Explorer
aws ce enable-cost-explorer

# Set up budget alerts
aws budgets create-budget \
  --account-id 123456789012 \
  --budget file://budget.json \
  --notifications-with-subscribers file://notifications.json
```

---

## 11. Summary & Action Items

### ✅ What's Working
- AWS resource templates implemented (21 resource types)
- Task composition families defined
- Region/naming helpers functional
- Integration with task generation pipeline
- **Task model already has provider field**

### ⚠️ Critical Gaps

#### 1. IAM Access Grants Not Implemented (HIGHEST PRIORITY)
- **GCP:** Tasks include invariants requiring miners to grant validator `roles/viewer`
- **AWS:** No equivalent IAM grant resources exist (`iam_role.py` returns empty list)
- **Impact:** Validators cannot verify miner-deployed AWS resources (they're in different AWS accounts)

**Solution needed:** Implement AWS IAM grant resources:
- `aws_iam_user_policy` - Grant validator user-level read permissions
- `aws_s3_bucket_policy` - Grant validator bucket access
- `aws_lambda_permission` - Grant validator Lambda access

#### 2. Dual-Provider Validation Support (HIGH PRIORITY)
- **Current:** Validation API only accepts GCP credentials
- **Required:** Validation API must accept both GCP and AWS credentials
- **Impact:** Cannot validate AWS tasks even if generated

**Changes needed:**
- Update `launch_validation_api.sh` to accept AWS credentials
- Update validation sandbox to pass provider-specific credentials
- Update state verification logic to use correct cloud SDK based on provider

#### 3. Validator Credential Management (HIGH PRIORITY)
- **Current:** Validator accepts `--gcp-creds-file`
- **Required:** Validator accepts both GCP and AWS credentials simultaneously

**Changes needed:**
- Update `launch_validator.sh` flags:
  ```bash
  --gcp-creds-file <PATH>          # Existing
  --aws-access-key-id <KEY>        # New
  --aws-secret-access-key <SECRET> # New
  --aws-region <REGION>            # New (default: us-east-1)
  ```
- Update environment file generation
- Update validator initialization to load both credential sets

#### 4. Task Generation Provider Selection (HIGH PRIORITY)
- **Current:** Tasks likely default to GCP
- **Required:** Task generator should support provider selection (random, weighted, or configured)

**Changes needed:**
- Add provider selection logic in task generation
- Ensure validator SA matches provider (email for GCP, ARN for AWS)
- Support provider filtering via config (enable/disable providers)
- Respect `task_config.yaml` provider enable/disable flags

#### 5. Terraform Provider Mirror (MEDIUM PRIORITY)
- **Current:** Only GCP providers in sandbox mirror
- **Required:** AWS provider needs to be added to sandbox mirror
- **Impact:** Miners cannot validate AWS submissions without mirror

**Changes needed:**
- Update `modules/evaluation/validation/sandbox/setup.sh`
- Download and cache `hashicorp/aws` provider (recommend version 5.82.0)
- Update miner documentation with AWS provider version constraints

#### 6. Documentation (MEDIUM PRIORITY)
- No AWS-specific setup guide (compare to VALIDATOR_QUICKSTART.md)
- Miner deployment examples missing
- Dual-provider configuration not documented

**Create:**
- `AWS_VALIDATOR_SETUP.md` - AWS IAM setup guide
- `AWS_MINER_SETUP.md` - AWS miner configuration
- Update main `README.md` with AWS support status
- Update `VALIDATOR_QUICKSTART.md` with dual-provider instructions

### 📋 Recommended Actions

**Immediate (Validator Setup):**
1. Create validator IAM user with read-only permissions
2. Generate and securely store access keys
3. Configure validator with AWS credentials and ARN

**Immediate (Miner Setup):**
1. Create miner IAM user with Terraform permissions
2. Generate and securely store access keys
3. Configure Terraform with AWS provider

**Short-term (Implementation):**
1. Implement AWS IAM access grant resources:
   - `aws_iam_user_policy` for user-level permissions
   - `aws_s3_bucket_policy` for S3 bucket access
   - `aws_lambda_permission` for Lambda access
   - Resource-specific policies as needed

2. Add AWS provider to Terraform mirror:
   - Update `sandbox/setup.sh`
   - Download `hashicorp/aws` 5.82.0
   - Test in sandbox environment

3. Create AWS-specific documentation:
   - `AWS_VALIDATOR_SETUP.md`
   - `AWS_MINER_SETUP.md`
   - Update main README with AWS support status

**Long-term (Enhancement):**
1. Implement cross-account access patterns (IAM roles vs. users)
2. Add AWS Organizations support for multi-account setups
3. Implement AWS service-specific invariants (e.g., VPC peering, Transit Gateway)

---

## 12. AWS vs GCP: Conceptual Mapping

| Concept | GCP | AWS |
|---------|-----|-----|
| **Identity** | Service Account | IAM User / IAM Role |
| **Credentials** | JSON Key File | Access Key + Secret Key |
| **Identity Format** | Email (`validator@project.iam`) | ARN (`arn:aws:iam::ID:user/name`) |
| **API Enablement** | Required (`gcloud services enable`) | Automatic (no enablement needed) |
| **Read Access** | `roles/viewer` IAM binding | ReadOnlyAccess policy or custom |
| **Write Access** | `roles/editor` or custom roles | Custom IAM policies |
| **Project/Account** | GCP Project | AWS Account (12-digit ID) |
| **Resource Naming** | `project-resource-suffix` | `prefix-resource-suffix` |
| **State Verification** | Compute API, Storage API | EC2 API, S3 API |

---

## Appendix A: Quick Reference Commands

### Validator Setup
```bash
# Create validator IAM user
aws iam create-user --user-name alphacore-validator

# Create access keys
aws iam create-access-key --user-name alphacore-validator

# Attach read-only policy
aws iam attach-user-policy \
  --user-name alphacore-validator \
  --policy-arn arn:aws:iam::aws:policy/ReadOnlyAccess

# Get ARN
aws iam get-user --user-name alphacore-validator --query 'User.Arn'
```

### Miner Setup
```bash
# Create miner IAM user
aws iam create-user --user-name alphacore-miner-terraform

# Create access keys
aws iam create-access-key --user-name alphacore-miner-terraform

# Attach admin policy (test only!)
aws iam attach-user-policy \
  --user-name alphacore-miner-terraform \
  --policy-arn arn:aws:iam::aws:policy/AdministratorAccess
```

### Credential Management
```bash
# Configure AWS CLI
aws configure

# Test credentials
aws sts get-caller-identity

# List policies attached to user
aws iam list-attached-user-policies --user-name alphacore-validator
```

---

**Document Version:** 1.0  
**Last Updated:** February 8, 2026  
**Status:** AWS support implemented but incomplete (IAM grants missing)
