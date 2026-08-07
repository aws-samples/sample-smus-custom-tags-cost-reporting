#!/usr/bin/env python3
"""
QuickSight Setup Script for SMUS Cost Reporting.

Creates ONLY the data source, dataset (with custom SQL), and SPICE refresh schedule.
The dashboard should be built in the QuickSight console or via Amazon Q for
reliable filter control behavior.

Usage:
    python scripts/setup_quicksight.py \
        --account-id <YOUR_ACCOUNT_ID> \
        --region us-east-1 \
        --quicksight-user <arn-or-alias> \
        --glue-table enriched_enriched \
        [--clean]

After running this script:
    1. Open QuickSight console
    2. Create a new Analysis from the "SMUS Cost Reporting Dataset"
    3. Add 2 filter controls: domain_name, project_name
    4. Add visuals using the dataset columns
    5. Publish as dashboard
"""

import argparse
import json
import sys
import time

import boto3
from botocore.exceptions import ClientError

DATASOURCE_ID = "smus-cost-reporting-athena-ds"
DATASET_ID = "smus-cost-reporting-dataset"
ANALYSIS_ID = "smus-cost-reporting-analysis"
DASHBOARD_ID = "smus-cost-reporting-dashboard"

CUSTOM_SQL_TEMPLATE = """
SELECT
    line_item_usage_start_date,
    line_item_product_code,
    line_item_usage_amount,
    line_item_unblended_cost,
    resource_tags_user_amazondatazone_domain_id AS domain_id,
    resource_tags_user_amazondatazone_project AS project_id,
    projectname AS project_name,
    domainname AS domain_name,
    costcenter,
    team,
    environment,
    CASE
        WHEN line_item_product_code = 'AmazonSageMaker' THEN 'SageMaker'
        WHEN line_item_product_code = 'AmazonS3' THEN 'S3'
        WHEN line_item_product_code = 'AWSGlue' THEN 'Glue'
        WHEN line_item_product_code = 'AmazonDataZone' THEN 'DataZone'
        WHEN line_item_product_code = 'AmazonRedshift' THEN 'Redshift'
        WHEN line_item_product_code = 'AmazonAthena' THEN 'Athena'
        ELSE line_item_product_code
    END AS service_category
FROM "smus_cost_reporting"."{table_name}"
WHERE line_item_unblended_cost > 0
""".strip()

INPUT_COLUMNS = [
    {"Name": "line_item_usage_start_date", "Type": "DATETIME"},
    {"Name": "line_item_product_code", "Type": "STRING"},
    {"Name": "line_item_usage_amount", "Type": "DECIMAL"},
    {"Name": "line_item_unblended_cost", "Type": "DECIMAL"},
    {"Name": "domain_id", "Type": "STRING"},
    {"Name": "project_id", "Type": "STRING"},
    {"Name": "project_name", "Type": "STRING"},
    {"Name": "domain_name", "Type": "STRING"},
    {"Name": "costcenter", "Type": "STRING"},
    {"Name": "team", "Type": "STRING"},
    {"Name": "environment", "Type": "STRING"},
    {"Name": "service_category", "Type": "STRING"},
]


def _principal_arn(account_id, namespace, user):
    if user.startswith("arn:"):
        return user
    return f"arn:aws:quicksight:{account_id}:{account_id}:user/{namespace}/{user}"


def delete_existing(client, account_id):
    """Delete existing resources for clean re-run."""
    for rtype, rid in [("dashboard", "smus-cost-reporting-dashboard"),
                       ("analysis", "smus-cost-reporting-analysis"),
                       ("data_set", DATASET_ID),
                       ("data_source", DATASOURCE_ID)]:
        try:
            fn = getattr(client, f"delete_{rtype}")
            key = f"{rtype.replace('_', ' ').title().replace(' ', '')}Id"
            fn(AwsAccountId=account_id, **{key: rid})
            print(f"  Deleted {rtype}: {rid}")
            time.sleep(2)  # nosemgrep: arbitrary-sleep
        except ClientError as e:
            if e.response["Error"]["Code"] not in ("ResourceNotFoundException",):
                raise


def create_data_source(client, account_id, principal_arn):
    """Create Athena data source."""
    print("[1/3] Creating Athena data source...")
    client.create_data_source(
        AwsAccountId=account_id,
        DataSourceId=DATASOURCE_ID,
        Name="SMUS Cost Reporting Athena",
        Type="ATHENA",
        DataSourceParameters={"AthenaParameters": {"WorkGroup": "primary"}},
        Permissions=[{
            "Principal": principal_arn,
            "Actions": [
                "quicksight:DescribeDataSource",
                "quicksight:DescribeDataSourcePermissions",
                "quicksight:PassDataSource",
                "quicksight:UpdateDataSource",
                "quicksight:DeleteDataSource",
                "quicksight:UpdateDataSourcePermissions",
            ],
        }],
    )
    print(f"  Data source created: {DATASOURCE_ID}")


def create_dataset(client, account_id, region, principal_arn, table_name):
    """Create custom SQL dataset with SPICE and daily refresh."""
    print("[2/3] Creating custom SQL dataset...")
    sql = CUSTOM_SQL_TEMPLATE.format(table_name=table_name)
    client.create_data_set(
        AwsAccountId=account_id,
        DataSetId=DATASET_ID,
        Name="SMUS Cost Reporting Dataset",
        ImportMode="SPICE",
        PhysicalTableMap={
            "smus-cost-sql": {
                "CustomSql": {
                    "DataSourceArn": f"arn:aws:quicksight:{region}:{account_id}:datasource/{DATASOURCE_ID}",
                    "Name": "SMUS Enriched CUR",
                    "SqlQuery": sql,
                    "Columns": INPUT_COLUMNS,
                }
            }
        },
        LogicalTableMap={
            "smus-cost-logical": {
                "Alias": "SMUS Enriched CUR",
                "Source": {"PhysicalTableId": "smus-cost-sql"},
            }
        },
        Permissions=[{
            "Principal": principal_arn,
            "Actions": [
                "quicksight:DescribeDataSet",
                "quicksight:DescribeDataSetPermissions",
                "quicksight:PassDataSet",
                "quicksight:DescribeIngestion",
                "quicksight:ListIngestions",
                "quicksight:UpdateDataSet",
                "quicksight:DeleteDataSet",
                "quicksight:CreateIngestion",
                "quicksight:CancelIngestion",
                "quicksight:UpdateDataSetPermissions",
            ],
        }],
    )
    print(f"  Dataset created: {DATASET_ID}")


def create_refresh_schedule(client, account_id):
    """Create daily SPICE refresh."""
    print("[3/3] Creating daily SPICE refresh schedule...")
    try:
        client.create_refresh_schedule(
            AwsAccountId=account_id,
            DataSetId=DATASET_ID,
            Schedule={
                "ScheduleId": "smus-daily-refresh",
                "ScheduleFrequency": {"Interval": "DAILY", "TimeOfTheDay": "06:00"},
                "RefreshType": "FULL_REFRESH",
            },
        )
        print("  Daily refresh schedule created (06:00 UTC)")
    except ClientError as e:
        print(f"  Warning: {e}")


def _build_definition(account_id, region):
    """Build dashboard definition with 2 filters and 5 visuals."""
    ds = "smus_cost"
    def col(name): return {"DataSetIdentifier": ds, "ColumnName": name}

    visuals = [
        {"BarChartVisual": {"VisualId": "v-costcenter", "Title": {"Visibility": "VISIBLE", "FormatText": {"PlainText": "Cost by Cost Center"}},
            "ChartConfiguration": {"FieldWells": {"BarChartAggregatedFieldWells": {
                "Category": [{"CategoricalDimensionField": {"FieldId": "f1", "Column": col("costcenter")}}],
                "Values": [{"NumericalMeasureField": {"FieldId": "f2", "Column": col("line_item_unblended_cost"), "AggregationFunction": {"SimpleNumericalAggregation": "SUM"}}}]
            }}, "Orientation": "HORIZONTAL"}}},
        {"BarChartVisual": {"VisualId": "v-project", "Title": {"Visibility": "VISIBLE", "FormatText": {"PlainText": "Cost by Project"}},
            "ChartConfiguration": {"FieldWells": {"BarChartAggregatedFieldWells": {
                "Category": [{"CategoricalDimensionField": {"FieldId": "f3", "Column": col("project_name")}}],
                "Values": [{"NumericalMeasureField": {"FieldId": "f4", "Column": col("line_item_unblended_cost"), "AggregationFunction": {"SimpleNumericalAggregation": "SUM"}}}]
            }}, "Orientation": "HORIZONTAL"}}},
        {"BarChartVisual": {"VisualId": "v-svc", "Title": {"Visibility": "VISIBLE", "FormatText": {"PlainText": "Cost by Project + Service"}},
            "ChartConfiguration": {"FieldWells": {"BarChartAggregatedFieldWells": {
                "Category": [{"CategoricalDimensionField": {"FieldId": "f5", "Column": col("project_name")}}],
                "Colors": [{"CategoricalDimensionField": {"FieldId": "f6", "Column": col("service_category")}}],
                "Values": [{"NumericalMeasureField": {"FieldId": "f7", "Column": col("line_item_unblended_cost"), "AggregationFunction": {"SimpleNumericalAggregation": "SUM"}}}]
            }}, "BarsArrangement": "STACKED", "Orientation": "HORIZONTAL"}}},
        {"LineChartVisual": {"VisualId": "v-trend", "Title": {"Visibility": "VISIBLE", "FormatText": {"PlainText": "Daily Cost Trend"}},
            "ChartConfiguration": {"FieldWells": {"LineChartAggregatedFieldWells": {
                "Category": [{"DateDimensionField": {"FieldId": "f8", "Column": col("line_item_usage_start_date"), "DateGranularity": "DAY"}}],
                "Values": [{"NumericalMeasureField": {"FieldId": "f9", "Column": col("line_item_unblended_cost"), "AggregationFunction": {"SimpleNumericalAggregation": "SUM"}}}]
            }}}}},
        {"TableVisual": {"VisualId": "v-table", "Title": {"Visibility": "VISIBLE", "FormatText": {"PlainText": "Project Cost Detail"}},
            "ChartConfiguration": {"FieldWells": {"TableAggregatedFieldWells": {
                "GroupBy": [
                    {"CategoricalDimensionField": {"FieldId": "f10", "Column": col("project_name")}},
                    {"CategoricalDimensionField": {"FieldId": "f11", "Column": col("costcenter")}},
                    {"CategoricalDimensionField": {"FieldId": "f12", "Column": col("team")}},
                    {"CategoricalDimensionField": {"FieldId": "f13", "Column": col("environment")}},
                ],
                "Values": [
                    {"NumericalMeasureField": {"FieldId": "f14", "Column": col("line_item_unblended_cost"), "AggregationFunction": {"SimpleNumericalAggregation": "SUM"}}},
                    {"NumericalMeasureField": {"FieldId": "f15", "Column": col("line_item_usage_amount"), "AggregationFunction": {"SimpleNumericalAggregation": "SUM"}}},
                ]
            }}}}},
    ]

    filters = [
        {"CategoryFilter": {"FilterId": "flt-domain", "Column": col("domain_name"),
            "Configuration": {"FilterListConfiguration": {"MatchOperator": "CONTAINS", "SelectAllOptions": "FILTER_ALL_VALUES", "NullOption": "NON_NULLS_ONLY"}}}},
        {"CategoryFilter": {"FilterId": "flt-project", "Column": col("project_name"),
            "Configuration": {"FilterListConfiguration": {"MatchOperator": "CONTAINS", "SelectAllOptions": "FILTER_ALL_VALUES", "NullOption": "NON_NULLS_ONLY"}}}},
    ]

    controls = [
        {"Dropdown": {"FilterControlId": "ctrl-domain", "Title": "Domain Name", "SourceFilterId": "flt-domain",
            "DisplayOptions": {"SelectAllOptions": {"Visibility": "VISIBLE"}}}},
        {"Dropdown": {"FilterControlId": "ctrl-project", "Title": "Project Name", "SourceFilterId": "flt-project",
            "DisplayOptions": {"SelectAllOptions": {"Visibility": "VISIBLE"}}}},
    ]

    return {
        "DataSetIdentifierDeclarations": [{"Identifier": ds, "DataSetArn": f"arn:aws:quicksight:{region}:{account_id}:dataset/{DATASET_ID}"}],
        "Sheets": [{"SheetId": "sheet1", "Name": "SMUS Cost Overview", "FilterControls": controls, "Visuals": visuals}],
        "FilterGroups": [{"FilterGroupId": "fg1", "Filters": filters,
            "ScopeConfiguration": {"SelectedSheets": {"SheetVisualScopingConfigurations": [{"SheetId": "sheet1", "Scope": "ALL_VISUALS"}]}},
            "CrossDataset": "ALL_DATASETS", "Status": "ENABLED"}],
    }


def create_analysis_and_dashboard(client, account_id, region, principal_arn):
    """Create analysis and dashboard with visuals and filters."""
    defn = _build_definition(account_id, region)
    all_actions_analysis = ["quicksight:RestoreAnalysis","quicksight:UpdateAnalysisPermissions","quicksight:DeleteAnalysis","quicksight:DescribeAnalysisPermissions","quicksight:QueryAnalysis","quicksight:DescribeAnalysis","quicksight:UpdateAnalysis"]
    all_actions_dashboard = ["quicksight:DescribeDashboard","quicksight:ListDashboardVersions","quicksight:UpdateDashboardPermissions","quicksight:QueryDashboard","quicksight:UpdateDashboard","quicksight:DeleteDashboard","quicksight:DescribeDashboardPermissions","quicksight:UpdateDashboardPublishedVersion"]

    print("[4/5] Creating analysis...")
    client.create_analysis(AwsAccountId=account_id, AnalysisId=ANALYSIS_ID, Name="SMUS Cost Reporting Analysis",
        Definition=defn, Permissions=[{"Principal": principal_arn, "Actions": all_actions_analysis}])
    print(f"  Analysis created: {ANALYSIS_ID}")

    print("[5/5] Creating dashboard...")
    client.create_dashboard(AwsAccountId=account_id, DashboardId=DASHBOARD_ID, Name="SMUS Cost Reporting Dashboard",
        Definition=defn,
        DashboardPublishOptions={"AdHocFilteringOption": {"AvailabilityStatus": "ENABLED"}, "ExportToCSVOption": {"AvailabilityStatus": "ENABLED"}, "SheetControlsOption": {"VisibilityState": "EXPANDED"}},
        Permissions=[{"Principal": principal_arn, "Actions": all_actions_dashboard}])
    print(f"  Dashboard created: {DASHBOARD_ID}")
    print(f"  URL: https://{region}.quicksight.aws.amazon.com/sn/dashboards/{DASHBOARD_ID}")


def main():
    parser = argparse.ArgumentParser(description="Set up QuickSight dataset for SMUS Cost Reporting")
    parser.add_argument("--account-id", required=True)
    parser.add_argument("--region", default="us-east-1")
    parser.add_argument("--quicksight-user", required=True, help="QuickSight user ARN or alias")
    parser.add_argument("--namespace", default="default")
    parser.add_argument("--glue-table", default="enriched_enriched", help="Glue table name")
    parser.add_argument("--clean", action="store_true", help="Delete existing resources first")
    args = parser.parse_args()

    session = boto3.Session(region_name=args.region)
    qs = session.client("quicksight")
    principal = _principal_arn(args.account_id, args.namespace, args.quicksight_user)
    print(f"Owner: {principal}")
    print(f"Glue table: {args.glue_table}")

    if args.clean:
        print("\nCleaning existing resources...")
        delete_existing(qs, args.account_id)

    try:
        create_data_source(qs, args.account_id, principal)
        create_dataset(qs, args.account_id, args.region, principal, args.glue_table)
        create_refresh_schedule(qs, args.account_id)
        create_analysis_and_dashboard(qs, args.account_id, args.region, principal)
    except ClientError as e:
        print(f"\nERROR: {e}", file=sys.stderr)
        sys.exit(1)

    print("\nDone. Dashboard: https://" + args.region + ".quicksight.aws.amazon.com/sn/dashboards/" + DASHBOARD_ID)


if __name__ == "__main__":
    main()
