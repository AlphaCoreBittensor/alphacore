# Dual-Provider Support: Implementation Checklist

**Date:** February 8, 2026  
**Status:** AWS tasks implemented, validation support needed

## Overview

Validators must support **BOTH GCP and AWS simultaneously**. Tasks specify their provider, and validators use the appropriate credentials for validation.

---

## Required Changes

### 1. Launch Scripts ✅ PRIORITY 1

#### `scripts/validator/process/launch_validator.sh`

**Add AWS credential flags:**
```bash
--aws-access-key-id <KEY>
--aws-secret-access-key <SECRET>
--aws-region <REGION>              # Optional, default: us-east-1
```

**Update environment file generation:**
```bash
# env/${NETWORK}/validator-*.env

# Existing GCP
ALPHACORE_GCP_CREDS_FILE="/path/to/gcp-creds.json"

# Add AWS
AWS_ACCESS_KEY_ID="AKIA..."
AWS_SECRET_ACCESS_KEY="..."
AWS_DEFAULT_REGION="us-east-1"
ALPHACORE_AWS_VALIDATOR_SA="arn:aws:iam::123456789012:user/validator"
```

#### `scripts/validator/process/launch_validation_api.sh`

**Add AWS credential flags:**
```bash
--aws-access-key-id <KEY>
--aws-secret-access-key <SECRET>
--aws-region <REGION>
```

**Pass to validation API:**
```bash
ALPHACORE_AWS_ACCESS_KEY_ID="${AWS_ACCESS_KEY_ID}" \
ALPHACORE_AWS_SECRET_ACCESS_KEY="${AWS_SECRET_ACCESS_KEY}" \
ALPHACORE_AWS_DEFAULT_REGION="${AWS_DEFAULT_REGION:-us-east-1}" \
  python -m modules.evaluation.validation.sandbox.sandbox --serve
```

---

### 2. Validator Code ✅ PRIORITY 1

#### `neurons/validator.py`

**Load both credential sets:**
```python
class AlphaCoreValidator:
    def __init__(self, config):
        # GCP credentials (existing)
        self.gcp_creds_file = os.getenv("ALPHACORE_GCP_CREDS_FILE")
        self.gcp_validator_sa = self._infer_gcp_sa(self.gcp_creds_file)
        
        # AWS credentials (NEW)
        self.aws_access_key_id = os.getenv("AWS_ACCESS_KEY_ID")
        self.aws_secret_access_key = os.getenv("AWS_SECRET_ACCESS_KEY")
        self.aws_region = os.getenv("AWS_DEFAULT_REGION", "us-east-1")
        self.aws_validator_sa = self._infer_aws_sa()
        
        # Validate at least one provider
        has_gcp = bool(self.gcp_creds_file)
        has_aws = bool(self.aws_access_key_id and self.aws_secret_access_key)
        
        if not (has_gcp or has_aws):
            raise RuntimeError("At least one cloud provider must be configured")
        
        bt.logging.info(f"✅ Providers: GCP={has_gcp}, AWS={has_aws}")
    
    def _infer_aws_sa(self):
        """Get IAM user ARN from AWS credentials."""
        override = os.getenv("ALPHACORE_AWS_VALIDATOR_SA")
        if override:
            return override
        
        # Call AWS STS to get caller identity
        try:
            import boto3
            sts = boto3.client('sts',
                aws_access_key_id=self.aws_access_key_id,
                aws_secret_access_key=self.aws_secret_access_key)
            identity = sts.get_caller_identity()
            return identity['Arn']
        except Exception as e:
            bt.logging.warning(f"Could not infer AWS validator ARN: {e}")
            return None
```

**Select provider during task generation:**
```python
def _generate_task(self):
    # Get enabled providers from config
    enabled = []
    if self.gcp_creds_file:
        enabled.append("gcp")
    if self.aws_access_key_id:
        enabled.append("aws")
    
    if not enabled:
        raise RuntimeError("No providers configured")
    
    # Select provider (random, weighted, or round-robin)
    provider = random.choice(enabled)
    
    if provider == "gcp":
        from modules.generation.terraform.providers.gcp.task_bank import GCPDynamicTaskBank
        bank = GCPDynamicTaskBank()
        task = bank.build_task(validator_sa=self.gcp_validator_sa)
    
    elif provider == "aws":
        from modules.generation.terraform.providers.aws.task_bank import AWSDynamicTaskBank
        bank = AWSDynamicTaskBank()
        task = bank.build_task(validator_sa=self.aws_validator_sa)
    
    return task
```

**Pass credentials to validation API:**
```python
def _validate_submission(self, task, submission):
    validation_request = {
        "task": task.to_dict(),
        "submission_zip": submission,
    }
    
    # Add provider-specific credentials
    if task.provider == "gcp":
        validation_request["gcp_creds_file"] = self.gcp_creds_file
    
    elif task.provider == "aws":
        validation_request["aws_access_key_id"] = self.aws_access_key_id
        validation_request["aws_secret_access_key"] = self.aws_secret_access_key
        validation_request["aws_region"] = self.aws_region
    
    # Send to validation API
    response = self.validation_client.validate(validation_request)
    return response
```

---

### 3. Validation API ✅ PRIORITY 1

#### `modules/evaluation/validation/sandbox/validate.py`

**Update validation function:**
```python
def validate_task(
    task_json: Dict,
    workspace_zip: bytes,
    gcp_creds_file: Optional[str] = None,
    aws_access_key_id: Optional[str] = None,
    aws_secret_access_key: Optional[str] = None,
    aws_region: str = "us-east-1"
):
    """
    Validate task using appropriate cloud credentials.
    
    The provider field in task_json determines which credentials are used.
    """
    provider = task_json.get("provider", "gcp")
    
    if provider == "gcp":
        if not gcp_creds_file:
            raise ValueError("GCP credentials required for GCP tasks")
        
        # Set GCP environment
        os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = gcp_creds_file
        bt.logging.info(f"🔑 Using GCP credentials: {gcp_creds_file}")
    
    elif provider == "aws":
        if not aws_access_key_id or not aws_secret_access_key:
            raise ValueError("AWS credentials required for AWS tasks")
        
        # Set AWS environment
        os.environ["AWS_ACCESS_KEY_ID"] = aws_access_key_id
        os.environ["AWS_SECRET_ACCESS_KEY"] = aws_secret_access_key
        os.environ["AWS_DEFAULT_REGION"] = aws_region
        bt.logging.info(f"🔑 Using AWS credentials for region: {aws_region}")
    
    else:
        raise ValueError(f"Unsupported provider: {provider}")
    
    # Continue with validation (terraform init, apply, verify)
    ...
```

#### `modules/evaluation/validation/sandbox/sandbox.py`

**Update API endpoint:**
```python
@app.route("/validate", methods=["POST"])
def validate_endpoint():
    data = request.json
    task_json = data["task"]
    submission_zip = base64.b64decode(data["submission_zip"])
    
    # Extract provider-specific credentials
    provider = task_json.get("provider", "gcp")
    
    if provider == "gcp":
        gcp_creds = os.getenv("ALPHACORE_GCP_CREDS_FILE")
        result = validate_task(task_json, submission_zip, gcp_creds_file=gcp_creds)
    
    elif provider == "aws":
        aws_key = os.getenv("ALPHACORE_AWS_ACCESS_KEY_ID") or os.getenv("AWS_ACCESS_KEY_ID")
        aws_secret = os.getenv("ALPHACORE_AWS_SECRET_ACCESS_KEY") or os.getenv("AWS_SECRET_ACCESS_KEY")
        aws_region = os.getenv("ALPHACORE_AWS_DEFAULT_REGION") or os.getenv("AWS_DEFAULT_REGION", "us-east-1")
        
        result = validate_task(
            task_json, submission_zip,
            aws_access_key_id=aws_key,
            aws_secret_access_key=aws_secret,
            aws_region=aws_region
        )
    
    return jsonify(result)
```

---

### 4. Terraform Provider Mirror ✅ PRIORITY 2

#### `modules/evaluation/validation/sandbox/setup.sh`

**Add AWS provider download:**
```bash
# Existing GCP providers
download_provider "hashicorp/google" "7.12.0"
download_provider "hashicorp/google-beta" "7.12.0"
download_provider "hashicorp/random" "3.7.2"

# Add AWS provider
download_provider "hashicorp/aws" "5.82.0"
```

**Verify mirror structure:**
```
~/.terraform.d/plugins/registry.terraform.io/
  hashicorp/
    google/7.12.0/linux_amd64/
    google-beta/7.12.0/linux_amd64/
    aws/5.82.0/linux_amd64/       # NEW
    random/3.7.2/linux_amd64/
```

---

### 5. AWS IAM Access Grants ⚠️ CRITICAL MISSING

**Problem:** Validators cannot verify AWS resources in miner accounts without access grants.

**Solution:** Implement IAM grant resources similar to GCP:

#### `modules/generation/terraform/providers/aws/resources/iam_user_policy.py`

```python
def _grant_validator_read_access(ctx: TemplateContext) -> ResourceInstance:
    validator_arn = ctx.validator_sa
    validator_username = validator_arn.split('/')[-1]  # Extract username from ARN
    
    policy_name = f"validator-read-{ctx.nonce[:8]}"
    
    policy_document = {
        "Version": "2012-10-17",
        "Statement": [{
            "Effect": "Allow",
            "Principal": {"AWS": validator_arn},
            "Action": [
                "ec2:Describe*",
                "s3:Get*",
                "s3:List*",
                "lambda:Get*",
                "lambda:List*",
                "logs:Describe*",
                "logs:Get*",
                "sns:Get*",
                "sns:List*",
                "sqs:Get*",
                "sqs:List*",
                "ssm:Describe*",
                "ssm:Get*"
            ],
            "Resource": "*"
        }]
    }
    
    invariant = Invariant(
        resource_type="aws_iam_user_policy",
        match={
            "values.user": validator_username,
            "values.name": policy_name,
            "values.policy": json.dumps(policy_document)
        }
    )
    
    hint = f"Grant read-only access to AWS user {validator_username}"
    
    return ResourceInstance(invariants=[invariant], prompt_hints=[hint])
```

---

## Testing Checklist

### Local Testing

```bash
# 1. Set up both credential sets
export ALPHACORE_GCP_CREDS_FILE=/path/to/gcp-creds.json
export AWS_ACCESS_KEY_ID=AKIA...
export AWS_SECRET_ACCESS_KEY=...
export AWS_DEFAULT_REGION=us-east-1

# 2. Launch validation API
bash scripts/validator/process/launch_validation_api.sh \
  --network local \
  --gcp-creds-file /path/to/gcp-creds.json \
  --aws-access-key-id $AWS_ACCESS_KEY_ID \
  --aws-secret-access-key $AWS_SECRET_ACCESS_KEY

# 3. Launch validator
bash scripts/validator/process/launch_validator.sh \
  --wallet-name test --hotkey test \
  --network local --netuid 1 \
  --gcp-creds-file /path/to/gcp-creds.json \
  --aws-access-key-id $AWS_ACCESS_KEY_ID \
  --aws-secret-access-key $AWS_SECRET_ACCESS_KEY \
  --timed --tick-seconds 60

# 4. Verify both providers enabled
pm2 logs validator-test-local | grep "Providers:"
# Should see: "✅ Providers: GCP=True, AWS=True"

# 5. Monitor task generation
pm2 logs validator-test-local | grep "provider"
# Should see mix of: provider=gcp and provider=aws
```

---

## Deployment Order

1. **Phase 1: Credential Infrastructure**
   - Update launch scripts (validator + validation API)
   - Update environment file generation
   - Test with mock credentials

2. **Phase 2: Validator Logic**
   - Update validator to load both credential sets
   - Add provider selection logic
   - Pass credentials to validation API

3. **Phase 3: Validation API**
   - Update validation function signature
   - Add provider-based credential routing
   - Test with both GCP and AWS tasks

4. **Phase 4: Provider Mirror**
   - Add AWS provider to Terraform mirror
   - Update sandbox setup script
   - Test Terraform init in sandbox

5. **Phase 5: IAM Access Grants (Critical)**
   - Implement AWS IAM grant resources
   - Update task bank to include access grants
   - Test validator verification of miner resources

---

## Example Launch Commands

### Validator (Dual-Provider)
```bash
bash scripts/validator/process/launch_validator.sh \
  --wallet-name validator --hotkey validator-hotkey \
  --network finney --netuid 66 \
  --gcp-creds-file /path/to/gcp-creds.json \
  --aws-access-key-id AKIA... \
  --aws-secret-access-key ... \
  --timed --tick-seconds 1800
```

### Validation API (Dual-Provider)
```bash
bash scripts/validator/process/launch_validation_api.sh \
  --network finney \
  --gcp-creds-file /path/to/gcp-creds.json \
  --aws-access-key-id AKIA... \
  --aws-secret-access-key ...
```

---

## Success Criteria

- ✅ Validator accepts both GCP and AWS credentials
- ✅ Validator generates both GCP and AWS tasks
- ✅ Validation API receives provider-specific credentials
- ✅ Terraform mirror includes AWS provider
- ✅ AWS tasks include IAM access grant invariants
- ✅ Validators can verify AWS resources in miner accounts

---

**Status:** Implementation required  
**Priority:** P0 (blocks AWS task validation)  
**Estimated Effort:** 2-3 days
