# SMUS Project Custom Tag Cost Reporting

Track SageMaker Unified Studio (SMUS) project costs using custom tags, even for resources created through the Studio UI that don't receive custom tag propagation.

## Problem

SMUS propagates system tags (DomainId, ProjectId) to all project resources automatically. But custom tags (CostCenter, Team, Environment) set via API are NOT propagated to dynamic resources created through the UI. This makes cost attribution by custom tags impossible using CUR alone.

## Solution

This solution bridges the gap by:
1. Capturing custom tags in a DynamoDB lookup table via EventBridge → Lambda
2. Enriching CUR data with custom tags via a Glue ETL job
3. Visualizing costs in a QuickSight dashboard

## Architecture

![Architecture](generated-diagrams/smus-cost-reporting-architecture.png)

## Prerequisites

- An SMUS domain
- AWS CDK CLI and Python 3.12+
- QuickSight Enterprise edition
- Node.js (for CDK)

## Deployment Guide

### Step 1: Deploy Infrastructure

```bash
# Install dependencies
pip install -r requirements.txt

# Set your account and region in app.py
# Edit: account="YOUR_ACCOUNT_ID", region="YOUR_REGION"

# Bootstrap CDK (first time only)
cdk bootstrap aws://YOUR_ACCOUNT_ID/YOUR_REGION

# Deploy
cdk deploy
```

This creates: DynamoDB table, Lambda, EventBridge rule, S3 buckets, Glue ETL job, Glue Crawler, SNS alerts topic.

### Step 2: Activate Cost Allocation Tags

```bash
aws ce update-cost-allocation-tags-status \
  --cost-allocation-tags-status '[
    {"TagKey": "AWSDataZoneProject", "Status": "Active"},
    {"TagKey": "AmazonDataZoneDomainId", "Status": "Active"}
  ]'
```

Takes 24-48 hours to appear in CUR data.

### Step 3: Update SageMaker Provisioning Role

The `AmazonSageMakerProvisioning` role needs an inline policy permitting your custom tag keys.
Without this, project environment deployment fails because the managed policy only allows `AmazonDataZone*` tag keys.

```bash
aws iam put-role-policy \
  --role-name AmazonSageMakerProvisioning-YOUR_ACCOUNT_ID \
  --policy-name SMUSCustomTags \
  --policy-document file://scripts/custom_tags_policy.json
```

Edit `scripts/custom_tags_policy.json` to include your custom tag keys in the `aws:TagKeys` list.

### Step 4: Enable Custom Tags on Project Profile

```bash
aws datazone update-project-profile \
  --domain-identifier YOUR_DOMAIN_ID \
  --identifier YOUR_PROFILE_ID \
  --region YOUR_REGION \
  --allow-custom-project-resource-tags \
  --project-resource-tags '[
    {"key": "CostCenter", "value": "default", "isValueEditable": true},
    {"key": "Team", "value": "default", "isValueEditable": true},
    {"key": "Environment", "value": "default", "isValueEditable": true}
  ]'
```

### Step 5: Create CUR Data Export

1. Go to AWS Billing → Data Exports
2. Create export: Parquet, GZIP, Hourly, Include resource IDs
3. S3 bucket: `smus-cur-report-YOUR_ACCOUNT_ID-YOUR_REGION`
4. S3 prefix: `smus-cur-export/`

### Step 6: Grant QuickSight Service Role Permissions

```bash
aws iam put-role-policy \
  --role-name aws-quicksight-service-role-v0 \
  --policy-name SMUSEnrichedCurAccess \
  --policy-document '{
    "Version": "2012-10-17",
    "Statement": [
      {
        "Effect": "Allow",
        "Action": ["s3:GetObject", "s3:ListBucket", "s3:GetBucketLocation"],
        "Resource": [
          "arn:aws:s3:::smus-enriched-cur-YOUR_ACCOUNT_ID-YOUR_REGION",
          "arn:aws:s3:::smus-enriched-cur-YOUR_ACCOUNT_ID-YOUR_REGION/*"
        ]
      },
      {
        "Effect": "Allow",
        "Action": ["athena:*"],
        "Resource": "*"
      },
      {
        "Effect": "Allow",
        "Action": ["glue:GetTable", "glue:GetDatabase", "glue:GetPartitions"],
        "Resource": "*"
      },
      {
        "Effect": "Allow",
        "Action": ["s3:GetObject", "s3:ListBucket", "s3:PutObject", "s3:GetBucketLocation"],
        "Resource": ["arn:aws:s3:::aws-athena-query-results-*", "arn:aws:s3:::aws-athena-query-results-*/*"]
      }
    ]
  }'
```

### Step 7: Set Up QuickSight Dataset

```bash
python scripts/setup_quicksight.py \
  --account-id YOUR_ACCOUNT_ID \
  --region YOUR_REGION \
  --quicksight-user YOUR_QUICKSIGHT_USER_ARN \
  --glue-table enriched_enriched \
  --clean
```

### Step 8: Build QuickSight Dashboard (Console)

1. Open QuickSight → Datasets → "SMUS Cost Reporting Dataset"
2. Click "Use in analysis"
3. Add 2 filter controls (apply to all visuals):
   - Dropdown: `domain_name`
   - Dropdown: `project_name`
4. Add visuals:
   - Bar chart: cost by `costcenter`
   - Bar chart: cost by `project_name`
   - Stacked bar: cost by `project_name` + `service_category`
   - Line chart: daily cost trend (`line_item_usage_start_date` vs `line_item_unblended_cost`)
   - Table: `project_name`, `costcenter`, `team`, `environment`, cost, usage
5. Publish as dashboard

## How It Works

### Tag Capture (automatic)
```
Project created/updated in Studio or CLI
  → CloudTrail logs the API call
  → EventBridge rule matches CreateProject/UpdateProject/DeleteProject
  → Lambda extracts tags from CloudTrail event payload
  → DynamoDB record created/updated/deleted
```

### CUR Enrichment (daily)
```
CUR 2.0 delivered to S3 (has DomainId + ProjectId system tags)
  → Glue ETL reads CUR + DynamoDB lookup table
  → Left outer join on DomainId + ProjectId
  → Appends custom tags (CostCenter, Team, Environment, projectName, domainName)
  → Writes enriched Parquet to S3
  → Glue Crawler catalogs enriched data
  → QuickSight SPICE refreshes daily
```

### Key Design Decisions

- **Tags read from CloudTrail event payload** (not GetProject API) to avoid race condition during UPDATING state
- **Left outer join** preserves all CUR rows — untagged projects show empty tag columns
- **Tag updates are retroactive** — ETL does full rewrite, so tag changes apply to all historical costs
- **Crawler targets `/enriched/` path only** — prevents Athena query results from being cataloged as tables
- **ETL clears enriched folder before writing** — avoids Spark overwrite conflicts on S3

## Project Structure

```
├── app.py                          # CDK entry point
├── cdk.json                        # CDK config
├── requirements.txt                # Python dependencies
├── stacks/
│   └── smus_cost_reporting_stack.py  # All CDK infrastructure
├── lambda/
│   └── orchestrator/
│       └── handler.py              # EventBridge → DynamoDB Lambda
├── glue/
│   └── etl_enrichment.py           # PySpark CUR enrichment ETL
├── scripts/
│   ├── setup_quicksight.py         # Creates QS data source + dataset
│   ├── setup_provisioning_role.py  # Adds custom tag IAM policy
│   ├── custom_tags_policy.json     # Provisioning role policy template
│   ├── generate_sample_data.py     # Generates test CUR data
│   ├── seed_dynamodb.py            # Seeds DynamoDB with test data
│   └── upload_cur_to_s3.py         # Uploads CUR to S3
├── notebooks/
│   └── smus-full-simulation.ipynb  # End-to-end simulation notebook
├── blog/
│   ├── smus-custom-tag-cost-reporting.md   # Blog post (markdown)
│   └── SMUS-Project-Custom-Tag-Cost-Reporting.docx  # Blog post (Word)
└── generated-diagrams/
    └── smus-cost-reporting-architecture.png  # Architecture diagram
```

## Testing with Sample Data

Use the simulation notebook (`notebooks/smus-full-simulation.ipynb`) to test the full pipeline with sample data before real CUR arrives.

## Cleanup

```bash
# Delete QuickSight resources
python scripts/setup_quicksight.py --account-id YOUR_ACCOUNT_ID --region YOUR_REGION --quicksight-user YOUR_QS_USER --clean

# Delete CDK stack
cdk destroy
```
