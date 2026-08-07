#!/usr/bin/env python3
"""Generate the SMUS Cost Reporting blog post as a Word document with architecture diagram."""

from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.style import WD_STYLE_TYPE
import os

DIAGRAM_PATH = "generated-diagrams/smus-cost-reporting-architecture.png"
OUTPUT_PATH = "blog/SMUS-Project-Custom-Tag-Cost-Reporting.docx"


def add_code_block(doc, code, language=""):
    """Add a formatted code block."""
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(6)
    run = p.add_run(code)
    run.font.name = "Courier New"
    run.font.size = Pt(8)
    run.font.color.rgb = RGBColor(0x1A, 0x1A, 0x1A)


def build_document():
    doc = Document()

    # -- Styles --
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(11)

    # ============================================================
    # TITLE
    # ============================================================
    title = doc.add_heading(
        "Track SMUS Project Costs Using Custom Tags with AWS Cost and Usage Reports", level=0
    )
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER

    # ============================================================
    # INTRODUCTION
    # ============================================================
    doc.add_heading("Introduction", level=1)
    doc.add_paragraph(
        "Amazon SageMaker Unified Studio (SMUS) enables teams to collaborate on machine learning, "
        "analytics, and generative AI workloads within DataZone domains and projects. Administrators "
        "can assign custom tags to projects via API to support cost attribution, chargeback, and "
        "governance requirements."
    )
    doc.add_paragraph(
        "However, while system tags (AmazonDataZoneDomainId and AmazonDataZoneProject) are "
        "automatically propagated to all underlying project resources \u2014 including resources "
        "created through the Studio UI \u2014 custom tags are not propagated to these dynamic "
        "resources. This creates a gap for organizations that need to report project costs grouped "
        "by custom tags like CostCenter, Team, or Environment."
    )
    doc.add_paragraph(
        "In this post, we walk through a serverless solution that bridges this gap by enriching "
        "AWS Cost and Usage Report (CUR) data with custom project tags, enabling cost visibility "
        "through an Amazon QuickSight dashboard."
    )

    # ============================================================
    # SOLUTION OVERVIEW
    # ============================================================
    doc.add_heading("Solution Overview", level=1)
    doc.add_paragraph("The solution consists of three automated subsystems:")

    doc.add_paragraph(
        "1. Event-driven tag lookup management \u2014 An Amazon EventBridge rule captures DataZone "
        "project lifecycle events (Create, Update, Delete) and triggers an AWS Lambda function that "
        "maintains a DynamoDB lookup table mapping each project\u2019s DomainId and ProjectId to its "
        "custom tags."
    )
    doc.add_paragraph(
        "2. CUR enrichment pipeline \u2014 An AWS Glue ETL job reads CUR 2.0 Parquet data from "
        "Amazon S3, joins each billing line item with the DynamoDB lookup table using the system "
        "tags (DomainId, ProjectId), appends the custom tag values as new columns, and writes the "
        "enriched data back to S3."
    )
    doc.add_paragraph(
        "3. Cost visualization \u2014 An Amazon QuickSight dashboard backed by a custom SQL dataset "
        "over Amazon Athena provides interactive cost and consumption analytics filtered by custom tags."
    )

    # ============================================================
    # ARCHITECTURE DIAGRAM
    # ============================================================
    doc.add_heading("Architecture", level=1)
    doc.add_paragraph("The following diagram shows the end-to-end architecture:")

    if os.path.exists(DIAGRAM_PATH):
        doc.add_picture(DIAGRAM_PATH, width=Inches(6.5))
        last_paragraph = doc.paragraphs[-1]
        last_paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    else:
        doc.add_paragraph(f"[Architecture diagram not found at {DIAGRAM_PATH}]")

    doc.add_paragraph(
        "The flow starts with an SMUS administrator creating or updating a project with custom tags. "
        "CloudTrail captures the API call, EventBridge matches it, and the Lambda orchestrator writes "
        "the tag mapping to DynamoDB. Separately, AWS Data Exports delivers CUR data to S3. The Glue "
        "ETL job enriches CUR line items with custom tags from DynamoDB, the Glue Crawler catalogs "
        "the enriched data, and QuickSight visualizes costs by custom tags."
    )

    # ============================================================
    # PREREQUISITES
    # ============================================================
    doc.add_heading("Prerequisites", level=1)
    doc.add_paragraph("Before deploying this solution, you need:")
    for item in [
        "An SMUS domain (projects will be created after deployment)",
        "AWS CDK CLI installed",
        "Python 3.12+",
        "QuickSight Enterprise edition enabled in your account",
        "An IAM user or role with permissions to deploy CloudFormation stacks",
    ]:
        doc.add_paragraph(item, style="List Bullet")

    # ============================================================
    # STEP 1: CONFIGURE CUSTOM TAGS
    # ============================================================
    doc.add_heading("Step 1: Configure Custom Tags on Your Project Profile", level=1)
    doc.add_paragraph(
        "Custom tags are configured on project profiles via the DataZone API. First, enable custom "
        "tags on your project profile:"
    )
    add_code_block(doc, """aws datazone update-project-profile \\
  --domain-identifier $DOMAIN_ID \\
  --identifier $PROJECT_PROFILE_ID \\
  --region $REGION \\
  --allow-custom-project-resource-tags \\
  --project-resource-tags '[
    {"key": "CostCenter", "value": "default", "isValueEditable": true},
    {"key": "Team", "value": "default", "isValueEditable": true},
    {"key": "Environment", "value": "default", "isValueEditable": true}
  ]'""")

    doc.add_paragraph("When creating or updating a project, set the tag values:")
    add_code_block(doc, """aws datazone update-project \\
  --domain-identifier $DOMAIN_ID \\
  --identifier $PROJECT_ID \\
  --project-profile-version latest \\
  --region $REGION \\
  --resource-tags '{"CostCenter": "CC-100", "Team": "ML-Platform", "Environment": "Production"}'""")

    doc.add_paragraph(
        "Important: The AmazonSageMakerProvisioning role needs an inline policy that permits your "
        "custom tag keys. Without this, project environment deployment will fail."
    )

    # ============================================================
    # STEP 2: ACTIVATE COST ALLOCATION TAGS
    # ============================================================
    doc.add_heading("Step 2: Activate Cost Allocation Tags", level=1)
    doc.add_paragraph(
        "Activate the SMUS system tags as cost allocation tags so they appear in CUR data:"
    )
    add_code_block(doc, """aws ce update-cost-allocation-tags-status \\
  --cost-allocation-tags-status '[
    {"TagKey": "AWSDataZoneProject", "Status": "Active"},
    {"TagKey": "AmazonDataZoneDomainId", "Status": "Active"}
  ]'""")
    doc.add_paragraph(
        "These tags take 24-48 hours to start appearing in CUR reports after activation."
    )

    # ============================================================
    # STEP 3: DEPLOY INFRASTRUCTURE
    # ============================================================
    doc.add_heading("Step 3: Deploy the Infrastructure", level=1)
    doc.add_paragraph("The solution is packaged as a CDK application. Clone the repository and deploy:")
    add_code_block(doc, """# Install dependencies
pip install -r requirements.txt

# Bootstrap CDK (first time only)
cdk bootstrap aws://$ACCOUNT_ID/$REGION

# Deploy
cdk deploy""")

    doc.add_paragraph("This creates the following resources:")
    for item in [
        "DynamoDB table (smus-project-tag-lookup) \u2014 stores project-to-tag mappings",
        "Lambda function (smus-orchestrator) \u2014 processes project lifecycle events",
        "EventBridge rule \u2014 matches DataZone CreateProject/UpdateProject/DeleteProject events",
        "S3 buckets \u2014 for raw CUR and enriched CUR data",
        "Glue ETL job (smus-cur-enrichment) \u2014 enriches CUR with custom tags",
        "Glue Crawler \u2014 catalogs enriched data",
        "SNS topic \u2014 pipeline failure alerts",
    ]:
        doc.add_paragraph(item, style="List Bullet")

    # ============================================================
    # STEP 4: CONFIGURE CUR DELIVERY
    # ============================================================
    doc.add_heading("Step 4: Configure CUR Delivery", level=1)
    doc.add_paragraph(
        "Create a CUR 2.0 export via AWS Data Exports that delivers Parquet files to the CUR S3 "
        "bucket created by the stack:"
    )
    for item in [
        "Go to AWS Billing \u2192 Data Exports",
        "Create a new export with: Format: Parquet, Compression: GZIP, Time granularity: Hourly, Include resource IDs: Yes",
        "Set S3 bucket to: smus-cur-report-{account-id}-{region}",
    ]:
        doc.add_paragraph(item, style="List Number")

    # ============================================================
    # STEP 5: EVENT-DRIVEN TAG CAPTURE
    # ============================================================
    doc.add_heading("Step 5: How the Event-Driven Tag Capture Works", level=1)
    doc.add_paragraph(
        "When a project is created or updated in SMUS (via Studio UI or API), the following happens "
        "automatically:"
    )
    for item in [
        "CloudTrail logs the DataZone API call",
        "EventBridge matches the event and invokes the Lambda function",
        "The Lambda extracts custom tags from the CloudTrail event payload",
        "The Lambda writes a record to DynamoDB with the DomainId, ProjectId, and all custom tag key-value pairs",
    ]:
        doc.add_paragraph(item, style="List Number")

    doc.add_paragraph(
        "The Lambda reads tags directly from the CloudTrail event\u2019s responseElements.resourceTags "
        "field rather than making a separate GetProject API call. This avoids a race condition where "
        "GetProject may return empty tags while the project is in UPDATING state."
    )
    add_code_block(doc, """def _extract_tags_from_event(detail):
    tags = {}
    response_elements = detail.get("responseElements") or {}
    for tag_entry in response_elements.get("resourceTags", []):
        if isinstance(tag_entry, dict) and "key" in tag_entry:
            tags[tag_entry["key"]] = tag_entry["value"]
    request_params = detail.get("requestParameters") or {}
    req_tags = request_params.get("resourceTags", {})
    if isinstance(req_tags, dict):
        tags.update(req_tags)
    return tags""")

    # ============================================================
    # STEP 6: CUR ENRICHMENT
    # ============================================================
    doc.add_heading("Step 6: How the CUR Enrichment Works", level=1)
    doc.add_paragraph("The Glue ETL job runs on a schedule (after each CUR delivery):")
    for item in [
        "Reads CUR Parquet files from the CUR S3 bucket",
        "Reads all records from the DynamoDB lookup table",
        "Performs a left outer join on DomainId and ProjectId",
        "Appends custom tag columns (CostCenter, Team, Environment, etc.) to each CUR line item",
        "Writes enriched Parquet to the enriched S3 bucket",
    ]:
        doc.add_paragraph(item, style="List Number")

    doc.add_paragraph(
        "Line items without a matching project in the lookup table retain all original columns with "
        "NULL custom tag values \u2014 no data is dropped."
    )
    add_code_block(doc, """joined_df = cur_df.join(
    lookup_df,
    on=(
        (cur_df[DOMAIN_COL] == lookup_df["domainId"])
        & (cur_df[PROJECT_COL] == lookup_df["projectId"])
    ),
    how="left_outer",
)""")

    # ============================================================
    # STEP 7: QUICKSIGHT DASHBOARD
    # ============================================================
    doc.add_heading("Step 7: Set Up the QuickSight Dashboard", level=1)
    doc.add_paragraph("After the first ETL run and crawler execution, set up the QuickSight dashboard:")
    add_code_block(doc, """python scripts/setup_quicksight.py \\
  --account-id $ACCOUNT_ID \\
  --region $REGION \\
  --quicksight-user $QUICKSIGHT_USER_ARN""")

    doc.add_paragraph("This creates a dashboard with 5 visuals:")
    for item in [
        "Cost by Custom Tag (CostCenter) \u2014 horizontal bar chart",
        "Cost by Project \u2014 horizontal bar chart",
        "Daily Cost Trend \u2014 line chart",
        "Cost by Service per Project \u2014 stacked bar chart",
        "Usage by Project & Service \u2014 summary table",
    ]:
        doc.add_paragraph(item, style="List Bullet")

    doc.add_paragraph("Plus 6 interactive dropdown filters: Domain, Project, CostCenter, Team, Environment, Service.")

    doc.add_paragraph("The custom SQL includes a CASE statement for service categorization:")
    add_code_block(doc, """SELECT
    line_item_usage_start_date,
    line_item_product_code,
    line_item_usage_amount,
    line_item_unblended_cost,
    resource_tags_user_amazondatazone_domain_id AS domain_id,
    resource_tags_user_amazondatazone_project AS project_id,
    costcenter, team, environment,
    CASE
        WHEN line_item_product_code = 'AmazonSageMaker' THEN 'SageMaker'
        WHEN line_item_product_code = 'AmazonS3' THEN 'S3'
        WHEN line_item_product_code = 'AWSGlue' THEN 'Glue'
        ELSE line_item_product_code
    END AS service_category
FROM "smus_cost_reporting"."enriched_cur"
WHERE line_item_unblended_cost > 0""")

    # ============================================================
    # DYNAMODB TABLE SCHEMA
    # ============================================================
    doc.add_heading("DynamoDB Table Schema", level=1)
    doc.add_paragraph("The lookup table uses a simple key schema:")

    table = doc.add_table(rows=6, cols=3)
    table.style = "Light Grid Accent 1"
    headers = ["Attribute", "Type", "Role"]
    for i, h in enumerate(headers):
        table.rows[0].cells[i].text = h
    data = [
        ("domainId", "String", "Partition Key"),
        ("projectId", "String", "Sort Key"),
        ("CostCenter", "String", "Custom tag"),
        ("Team", "String", "Custom tag"),
        ("Environment", "String", "Custom tag"),
    ]
    for row_idx, (attr, typ, role) in enumerate(data, start=1):
        table.rows[row_idx].cells[0].text = attr
        table.rows[row_idx].cells[1].text = typ
        table.rows[row_idx].cells[2].text = role

    doc.add_paragraph(
        "Custom tags are stored as dynamic attributes \u2014 any tag key set on a project becomes "
        "a column in the table."
    )

    # ============================================================
    # OPERATIONAL CONSIDERATIONS
    # ============================================================
    doc.add_heading("Operational Considerations", level=1)

    doc.add_paragraph(
        "Monitoring: The SNS topic smus-cost-reporting-alerts receives notifications when the Glue "
        "ETL job fails or the Lambda orchestrator encounters repeated errors. Subscribe an email "
        "address or Slack webhook to stay informed."
    )
    doc.add_paragraph(
        "Cost: The solution uses serverless components (Lambda, DynamoDB on-demand, Glue, QuickSight "
        "SPICE) so you only pay for what you use. The primary cost drivers are Glue ETL job execution "
        "time and QuickSight SPICE storage."
    )
    doc.add_paragraph(
        "Scaling: The DynamoDB table uses on-demand capacity and handles any number of projects. The "
        "Glue ETL job can be scaled by increasing the number of workers for larger CUR datasets."
    )
    doc.add_paragraph(
        "New tag keys: When you add new custom tag keys to projects, the ETL automatically picks them "
        "up as new columns. The Glue Crawler\u2019s UPDATE_IN_DATABASE policy adds new columns to the "
        "catalog table without manual intervention."
    )

    # ============================================================
    # CLEANUP
    # ============================================================
    doc.add_heading("Cleanup", level=1)
    doc.add_paragraph("To remove all resources:")
    add_code_block(doc, """# Delete QuickSight resources
python scripts/setup_quicksight.py --account-id $ACCOUNT_ID --region $REGION --quicksight-user $QS_USER --clean

# Delete CDK stack
cdk destroy""")

    # ============================================================
    # CONCLUSION
    # ============================================================
    doc.add_heading("Conclusion", level=1)
    doc.add_paragraph(
        "In this post, we showed how to build an end-to-end cost reporting solution for SMUS projects "
        "using custom tags. By combining EventBridge-driven tag capture, CUR enrichment via Glue ETL, "
        "and QuickSight visualization, organizations can track and attribute costs by CostCenter, Team, "
        "Environment, or any custom dimension \u2014 even for resources created through the Studio UI "
        "that don\u2019t receive custom tag propagation."
    )
    doc.add_paragraph(
        "This solution serves as a workaround until native custom tag propagation to dynamic resources "
        "is supported in SMUS. The architecture is fully serverless, automated, and can be deployed to "
        "any AWS account using the provided CDK application."
    )

    # ============================================================
    # REFERENCES
    # ============================================================
    doc.add_heading("References", level=1)
    for ref in [
        "Use Amazon SageMaker custom tags for project resource governance and cost tracking - https://aws.amazon.com/blogs/big-data/use-amazon-sagemaker-custom-tags-for-project-resource-governance-and-cost-tracking/",
        "Automate ModelOps with SageMaker Unified Studio, Part 2 - https://aws.amazon.com/blogs/machine-learning/automate-modelops-with-sagemaker-unified-studio-part-2-technical-implementation/",
        "Visualize Amazon QuickSight costs using AWS CUR and cost allocation tags - https://aws.amazon.com/blogs/business-intelligence/visualize-amazon-quicksight-costs-using-aws-cur-and-cost-allocation-tags/",
        "AWS Cost and Usage Reports User Guide - https://docs.aws.amazon.com/cur/latest/userguide/cur-s3.html",
    ]:
        doc.add_paragraph(ref, style="List Bullet")

    # Save
    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    doc.save(OUTPUT_PATH)
    print(f"Blog post saved to: {OUTPUT_PATH}")


if __name__ == "__main__":
    build_document()
