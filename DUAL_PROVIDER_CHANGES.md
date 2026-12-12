# Dual Provider Support - Implementation Summary

**Date:** February 8, 2026  
**Status:** ✅ Implemented

## Overview

The validator now supports **both GCP and AWS simultaneously** with random provider selection during task generation and provider-specific credential routing during validation.

---

## Changes Made

### 1. Launch Scripts

#### `scripts/validator/process/launch_validator.sh`
- ✅ Added AWS credential flags:
  - `--aws-access-key-id KEY`
  - `--aws-secret-access-key KEY`
  - `--aws-region REGION` (default: us-east-1)
- ✅ AWS credentials written to environment file as:
  - `AWS_ACCESS_KEY_ID`
  - `AWS_SECRET_ACCESS_KEY`
  - `AWS_DEFAULT_REGION`

#### `scripts/validator/process/launch_validation_api.sh`
- ✅ Added AWS credential flags (same as above)
- ✅ Updated validation: requires at least one provider (GCP or AWS)
- ✅ AWS credentials written to validation API environment file

---

### 2. Task Generation

#### `modules/generation/pipeline.py`
- ✅ **Random provider selection**: `_pick_provider()` randomly selects from enabled providers based on `task_config.yaml` weights
- ✅ **Credential-aware gating**: Providers without credentials are skipped to avoid generating unverifiable tasks
- ✅ **Provider-specific validator SA**: New `_get_provider_validator_sa(provider)` method:
  - GCP: Returns email from `ALPHACORE_VALIDATOR_SA`
  - AWS: Returns ARN from `ALPHACORE_AWS_VALIDATOR_SA` or infers via boto3 STS
- ✅ Tasks generated with correct validator identifier for each provider

---

### 3. Validation API

#### `modules/evaluation/validation/sandbox/validation_api.py`
- ✅ **Startup check**: Requires at least one provider configured (GCP or AWS)
- ✅ **GCP token manager**: Only started if GCP credentials present
- ✅ **Provider detection**: Extracts `provider` field from task JSON
- ✅ **Credential routing in worker**:
  - GCP tasks: Uses OAuth access token (existing flow)
  - AWS tasks: Passes credentials via environment variables
- ✅ **SandboxJob**: AWS credentials passed via `env` field
- ✅ **Endpoint validation**: `/validate` checks provider-specific credentials before queuing

---

### 4. Sandbox Runner

#### `modules/evaluation/validation/sandbox/*`
- ✅ **Provider-aware execution**: Sandbox reads `provider` from task JSON to decide auth mode
- ✅ **AWS credentials injection**: AWS creds are written into the workspace and exported in guest env
- ✅ **GCP token requirement scoped**: `GOOGLE_OAUTH_ACCESS_TOKEN` required only for GCP tasks

---

## Usage Examples

### Option 1: Using .env File (Recommended) ⭐

Create a `.env` file in the alphacore root directory:

```bash
# .env file
ALPHACORE_GCP_CREDS_FILE=/path/to/gcp-creds.json
AWS_ACCESS_KEY_ID=AKIA...
AWS_SECRET_ACCESS_KEY=...
AWS_DEFAULT_REGION=us-east-1
ALPHACORE_OPENAI_API_KEY=sk-...
```

Then launch without credential flags:

```bash
# Validator (reads credentials from .env)
bash scripts/validator/process/launch_validator.sh \
  --wallet-name validator --hotkey validator-hotkey \
  --network finney --netuid 66 \
  --timed --tick-seconds 1800

# Validation API (reads credentials from .env)
bash scripts/validator/process/launch_validation_api.sh
```

### Option 2: Command-Line Arguments

Launch with command-line flags (overrides .env values):

#### Launch Validator (GCP Only)
```bash
bash scripts/validator/process/launch_validator.sh \
  --wallet-name validator --hotkey validator-hotkey \
  --network finney --netuid 66 \
  --gcp-creds-file /path/to/gcp-creds.json \
  --timed --tick-seconds 1800
```

### Launch Validator (AWS Only)
```bash
bash scripts/validator/process/launch_validator.sh \
  --wallet-name validator --hotkey validator-hotkey \
  --network finney --netuid 66 \
  --validator-sa "arn:aws:iam::123456789012:user/validator" \
  --aws-access-key-id AKIA... \
  --aws-secret-access-key ... \
  --timed --tick-seconds 1800
```

### Launch Validator (Dual Provider) ⭐
```bash
bash scripts/validator/process/launch_validator.sh \
  --wallet-name validator --hotkey validator-hotkey \
  --network finney --netuid 66 \
  --gcp-creds-file /path/to/gcp-creds.json \
  --aws-access-key-id AKIA... \
  --aws-secret-access-key ... \
  --timed --tick-seconds 1800
```

### Launch Validation API (Dual Provider) ⭐
```bash
bash scripts/validator/process/launch_validation_api.sh \
  --gcp-creds-file /path/to/gcp-creds.json \
  --aws-access-key-id AKIA... \
  --aws-secret-access-key ... \
  --port 8888
```

### Option 3: Environment Variables

Set environment variables directly (useful for containers/CI):

```bash
export ALPHACORE_GCP_CREDS_FILE=/path/to/gcp-creds.json
export AWS_ACCESS_KEY_ID=AKIA...
export AWS_SECRET_ACCESS_KEY=...
export AWS_DEFAULT_REGION=us-east-1

bash scripts/validator/process/launch_validator.sh \
  --wallet-name validator --hotkey validator-hotkey \
  --network finney --netuid 66 \
  --timed --tick-seconds 1800
```

**Priority**: .env file < Environment variables < Command-line arguments

---

## .env File Setup

1. Copy the example file:
```bash
cp .env.example .env
```

2. Edit `.env` and add your credentials:
```bash
# Required: At least one provider
ALPHACORE_GCP_CREDS_FILE=/absolute/path/to/gcp-creds.json
AWS_ACCESS_KEY_ID=AKIA...
AWS_SECRET_ACCESS_KEY=...

# Required: OpenAI API key for task generation
ALPHACORE_OPENAI_API_KEY=sk-...
```

3. Launch scripts automatically load `.env`:
```bash
bash scripts/validator/process/launch_validator.sh \
  --wallet-name validator --hotkey validator-hotkey \
  --network finney --netuid 66 \
  --timed
```

**Security Note**: `.env` is gitignored. Never commit credentials to git.

---

## How It Works

### Task Generation Flow
1. `TaskGenerationPipeline.generate()` called
2. `_pick_provider()` randomly selects "gcp" or "aws" based on weights in `task_config.yaml` **and available credentials + validator identities**
3. `_get_provider_validator_sa(provider)` returns appropriate identifier:
   - GCP: `validator@project.iam.gserviceaccount.com`
   - AWS: `arn:aws:iam::123456789012:user/validator`
4. Task generated with `provider` and `validator_sa` fields
5. `ACTaskSpec` returned with `provider="gcp"` or `provider="aws"`

**Fail-fast configuration checks:** if credentials are set for a provider but the corresponding validator identity is missing, startup fails before generation.

**Startup readiness log:** on validator startup and task generation init, AlphaCore logs which providers are ready vs skipped and the reason (missing creds vs missing validator identity).

### Validation Flow
1. Miner submits response to task
2. Validator calls validation API with task JSON (includes `provider` field)
3. Validation API extracts `provider` from task JSON
4. Credential routing:
   - **GCP tasks**: Get OAuth token from token manager, pass as `access_token`
   - **AWS tasks**: Get credentials from env vars, pass via `SandboxJob.env`
5. Sandbox detects provider and injects the correct credentials into the guest VM
6. Terraform validation runs with appropriate cloud SDK credentials

---

## Environment Variables

### Validator Process
```bash
# GCP (optional if only AWS)
ALPHACORE_VALIDATOR_SA="validator@project.iam.gserviceaccount.com"
ALPHACORE_GCP_CREDS_FILE="/path/to/gcp-creds.json"

# AWS (optional if only GCP)
AWS_ACCESS_KEY_ID="AKIA..."
AWS_SECRET_ACCESS_KEY="..."
AWS_DEFAULT_REGION="us-east-1"
ALPHACORE_AWS_VALIDATOR_SA="arn:aws:iam::123456789012:user/validator"
```

### Validation API Process
```bash
# Same as above
ALPHACORE_GCP_CREDS_FILE="/path/to/gcp-creds.json"
AWS_ACCESS_KEY_ID="AKIA..."
AWS_SECRET_ACCESS_KEY="..."
AWS_DEFAULT_REGION="us-east-1"
```

---

## Configuration

### Provider Weights (`modules/task_config.yaml`)
```yaml
providers:
  gcp:
    enabled: true
    weight: 0.5
  aws:
    enabled: true
    weight: 0.5
```

- Set `enabled: false` to disable a provider
- Adjust `weight` to control task distribution (higher = more tasks)
- Weights are automatically normalized

---

## Testing Checklist

- [x] Validator launches with GCP credentials only
- [x] Validator launches with AWS credentials only
- [x] Validator launches with both GCP and AWS credentials
- [x] Validation API starts with GCP credentials only
- [x] Validation API starts with AWS credentials only
- [x] Validation API starts with both credentials
- [ ] GCP task generated and validated successfully
- [ ] AWS task generated and validated successfully
- [ ] Tasks randomly distributed between providers
- [ ] Provider distribution matches configured weights
- [ ] Error handling for missing credentials

---

## Known Limitations

1. **AWS IAM Access Grants Missing** ⚠️
   - AWS tasks don't include IAM policy grants for validator access
   - Validators cannot verify AWS resources in miner accounts
   - **Required**: Implement `aws/resources/iam_user_policy.py` (see DUAL_PROVIDER_CHECKLIST.md)

2. **Credential Inference**
   - AWS ARN inference uses boto3 (requires AWS SDK installed)
   - Falls back to placeholder if inference fails

---

## Sandbox Provider Configuration

The Firecracker sandbox is pre-configured with Terraform providers during the one-time setup:

### Current Provider Versions (in setup.sh)
```bash
TF_VERSION="1.14.0"
PROVIDER_GOOGLE_VERSION="7.12.0"
PROVIDER_GOOGLE_BETA_VERSION="7.12.0"
PROVIDER_RANDOM_VERSION="3.7.2"
PROVIDER_AWS_VERSION="6.27.0"  # ✅ Already configured!
```

### How It Works

1. **Provider Mirror Setup** ([setup.sh](modules/evaluation/validation/sandbox/setup.sh#L350-L450))
   - During `sudo bash modules/evaluation/validation/sandbox/setup.sh`
   - Downloads all providers (google, google-beta, random, **aws**) to `/opt/tf-providers`
   - Creates filesystem mirror configuration in `/etc/terraform.d/terraform.rc`

2. **Terraform CLI Config** ([setup.sh](modules/evaluation/validation/sandbox/setup.sh#L440-L456))
   ```hcl
   provider_installation {
     filesystem_mirror {
       path = "/opt/tf-providers"
       include = [
         "hashicorp/google",
         "hashicorp/google-beta",
         "hashicorp/random",
         "hashicorp/aws",  # ✅ AWS included
       ]
     }
     direct {
       exclude = ["registry.terraform.io/*/*"]  # Force offline mode
     }
   }
   ```

3. **Validation Enforcement** ([sandbox.py](modules/evaluation/validation/sandbox/sandbox.py#L516-L519))
   - Deletes `.terraform.lock.hcl` from miner submissions
   - Prevents miners from pinning malicious provider versions
   - Forces use of validator's filesystem mirror

4. **Bundle Structure**
   ```
   /opt/acore-sandbox-bundle/
     bin/terraform           # Terraform 1.14.0 binary
     config/terraform.rc     # Mirror configuration
     providers/              # Pre-downloaded providers
       registry.terraform.io/
         hashicorp/
           google/7.12.0/linux_amd64/
           google-beta/7.12.0/linux_amd64/
           random/3.7.2/linux_amd64/
           aws/6.27.0/linux_amd64/  # ✅ AWS provider ready
   ```

### Provider Version Compatibility

**Task Generation:** Tasks don't specify provider versions explicitly - they rely on the sandbox mirror.

**Miner Compatibility:** Miners can use any Terraform version ≥1.0 and any AWS provider version - the validator enforces its own versions during validation.

**Updating Versions:** To update provider versions:
1. Edit `PROVIDER_AWS_VERSION` in [setup.sh](modules/evaluation/validation/sandbox/setup.sh#L41)
2. Re-run: `sudo bash modules/evaluation/validation/sandbox/setup.sh`
3. Restart validation API

---

## Verification Steps

### Check Sandbox Setup

```bash
# 1. Verify AWS provider is installed
ls -la /opt/tf-providers/registry.terraform.io/hashicorp/aws/
# Should show: 6.27.0/

# 2. Check Terraform CLI config
cat /etc/terraform.d/terraform.rc
# Should include: "hashicorp/aws" in include list

# 3. Verify bundle
ls -la /opt/acore-sandbox-bundle/providers/registry.terraform.io/hashicorp/aws/
# Should show: 6.27.0/

# 4. Test provider initialization
cd /tmp
cat > test.tf <<EOF
terraform {
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "= 6.27.0"
    }
  }
}
provider "aws" { region = "us-east-1" }
EOF

TF_CLI_CONFIG_FILE=/etc/terraform.d/terraform.rc terraform init
# Should succeed without downloading (uses mirror)
```

### Check Validation API

```bash
# Check logs for provider initialization
pm2 logs alphacore-validation-api | grep -i "provider\|aws"

# Health check
curl http://127.0.0.1:8888/health | jq
# Should show: "sandbox_ready": true
```

---

## Next Steps

See [DUAL_PROVIDER_CHECKLIST.md](DUAL_PROVIDER_CHECKLIST.md) for remaining implementation items:

1. **P0 (CRITICAL)**: Implement AWS IAM access grant resources
   - Without these, validators cannot verify AWS resources in miner accounts
   - Required file: `aws/resources/iam_user_policy.py`
   
2. **P1**: Test end-to-end validation flow
   - Generate AWS task
   - Submit mock miner response
   - Verify validation succeeds
   
3. **P2**: Update documentation and examples
   - AWS task examples
   - Troubleshooting guide
   - Performance benchmarks

---

**Status:** Core implementation complete ✅  
**Sandbox:** AWS provider configured ✅  
**Validation:** Pending IAM access grants ⚠️
