from aws_cdk import (
    Aws,
    CfnOutput,
    Duration,
    Stack,
    aws_dynamodb as dynamodb,
    aws_events as events,
    aws_events_targets as targets,
    aws_glue as glue,
    aws_iam as iam,
    aws_lambda as _lambda,
    aws_lambda_destinations as destinations,
    aws_s3 as s3,
    aws_s3_assets as s3_assets,
    aws_sns as sns,
)
from constructs import Construct


class SmusCostReportingStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # ---------------------------------------------------------------
        # 1. DynamoDB Lookup Table
        # ---------------------------------------------------------------
        self.lookup_table = dynamodb.Table(
            self,
            "ProjectTagLookupTable",
            table_name="smus-project-tag-lookup",
            partition_key=dynamodb.Attribute(
                name="domainId", type=dynamodb.AttributeType.STRING
            ),
            sort_key=dynamodb.Attribute(
                name="projectId", type=dynamodb.AttributeType.STRING
            ),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
        )

        # ---------------------------------------------------------------
        # 2. Orchestrator — EventBridge Rule + Lambda
        # ---------------------------------------------------------------

        # 2.4 — IAM role for Orchestrator Lambda
        orchestrator_role = iam.Role(
            self,
            "OrchestratorLambdaRole",
            assumed_by=iam.ServicePrincipal("lambda.amazonaws.com"),
            description="Execution role for the SMUS Orchestrator Lambda",
        )

        # CloudWatch Logs permissions
        orchestrator_role.add_to_policy(
            iam.PolicyStatement(
                actions=[
                    "logs:CreateLogGroup",
                    "logs:CreateLogStream",
                    "logs:PutLogEvents",
                ],
                resources=["*"],
            )
        )

        # DynamoDB CRUD on the lookup table
        orchestrator_role.add_to_policy(
            iam.PolicyStatement(
                actions=[
                    "dynamodb:PutItem",
                    "dynamodb:UpdateItem",
                    "dynamodb:DeleteItem",
                    "dynamodb:GetItem",
                ],
                resources=[self.lookup_table.table_arn],
            )
        )

        # DataZone GetProject, GetDomain, GetDomainUnit
        orchestrator_role.add_to_policy(
            iam.PolicyStatement(
                actions=["datazone:GetProject", "datazone:GetDomain", "datazone:GetDomainUnit"],
                resources=["*"],
            )
        )

        # Lambda function
        self.orchestrator_fn = _lambda.Function(
            self,
            "OrchestratorFunction",
            function_name="smus-orchestrator",
            runtime=_lambda.Runtime.PYTHON_3_12,
            handler="handler.handler",
            code=_lambda.Code.from_asset("lambda/orchestrator"),
            memory_size=256,
            timeout=Duration.seconds(30),
            role=orchestrator_role,
            environment={
                "LOOKUP_TABLE_NAME": self.lookup_table.table_name,
                "MAX_RETRIES": "3",
            },
        )

        # 2.3 — EventBridge rule matching DataZone project lifecycle events
        self.project_lifecycle_rule = events.Rule(
            self,
            "DataZoneProjectLifecycleRule",
            rule_name="smus-datazone-project-lifecycle",
            description="Captures DataZone CreateProject, UpdateProject, DeleteProject events from CloudTrail",
            event_pattern=events.EventPattern(
                source=["aws.datazone"],
                detail_type=["AWS API Call via CloudTrail"],
                detail={
                    "eventSource": ["datazone.amazonaws.com"],
                    "eventName": ["CreateProject", "UpdateProject", "DeleteProject"],
                },
            ),
        )

        # Wire the Lambda as the rule target (also grants invoke permission)
        self.project_lifecycle_rule.add_target(
            targets.LambdaFunction(self.orchestrator_fn)
        )

        # ---------------------------------------------------------------
        # 3. CUR S3 Buckets
        # ---------------------------------------------------------------

        # 3a. Raw CUR bucket — receives CUR 2.0 Parquet from Data Exports
        self.cur_bucket = s3.Bucket(
            self,
            "CurReportBucket",
            bucket_name=f"smus-cur-report-{Aws.ACCOUNT_ID}-{Aws.REGION}",
            encryption=s3.BucketEncryption.S3_MANAGED,
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            enforce_ssl=True,
        )

        # Bucket policy: grant bcm-data-exports.amazonaws.com write access
        self.cur_bucket.add_to_resource_policy(
            iam.PolicyStatement(
                sid="AllowBCMDataExportsWrite",
                effect=iam.Effect.ALLOW,
                principals=[iam.ServicePrincipal("bcm-data-exports.amazonaws.com")],
                actions=["s3:PutObject", "s3:PutObjectAcl"],
                resources=[self.cur_bucket.arn_for_objects("*")],
                conditions={
                    "StringEquals": {
                        "aws:SourceAccount": Aws.ACCOUNT_ID,
                    }
                },
            )
        )

        self.cur_bucket.add_to_resource_policy(
            iam.PolicyStatement(
                sid="AllowBCMDataExportsGetBucketPolicy",
                effect=iam.Effect.ALLOW,
                principals=[iam.ServicePrincipal("bcm-data-exports.amazonaws.com")],
                actions=["s3:GetBucketPolicy"],
                resources=[self.cur_bucket.bucket_arn],
                conditions={
                    "StringEquals": {
                        "aws:SourceAccount": Aws.ACCOUNT_ID,
                    }
                },
            )
        )

        # 3b. Enriched CUR bucket — stores output from Glue ETL enrichment
        self.enriched_bucket = s3.Bucket(
            self,
            "EnrichedCurBucket",
            bucket_name=f"smus-enriched-cur-{Aws.ACCOUNT_ID}-{Aws.REGION}",
            encryption=s3.BucketEncryption.S3_MANAGED,
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            enforce_ssl=True,
        )

        # ---------------------------------------------------------------
        # 4. Glue ETL Job
        # ---------------------------------------------------------------

        # 4a. Upload ETL script to S3 via CDK assets
        etl_script_asset = s3_assets.Asset(
            self,
            "EtlScriptAsset",
            path="glue/etl_enrichment.py",
        )

        # 4b. IAM role for Glue ETL job
        glue_etl_role = iam.Role(
            self,
            "GlueEtlJobRole",
            assumed_by=iam.ServicePrincipal("glue.amazonaws.com"),
            description="Execution role for the SMUS CUR enrichment Glue ETL job",
        )

        # S3 read on CUR bucket
        glue_etl_role.add_to_policy(
            iam.PolicyStatement(
                actions=["s3:GetObject", "s3:ListBucket"],
                resources=[
                    self.cur_bucket.bucket_arn,
                    self.cur_bucket.arn_for_objects("*"),
                ],
            )
        )

        # S3 read/write on enriched bucket
        glue_etl_role.add_to_policy(
            iam.PolicyStatement(
                actions=["s3:GetObject", "s3:PutObject", "s3:ListBucket"],
                resources=[
                    self.enriched_bucket.bucket_arn,
                    self.enriched_bucket.arn_for_objects("*"),
                ],
            )
        )

        # S3 read on the CDK assets bucket (for the ETL script)
        etl_script_asset.grant_read(glue_etl_role)

        # DynamoDB Scan and DescribeTable on lookup table
        glue_etl_role.add_to_policy(
            iam.PolicyStatement(
                actions=["dynamodb:Scan", "dynamodb:DescribeTable"],
                resources=[self.lookup_table.table_arn],
            )
        )

        # Glue catalog permissions
        glue_etl_role.add_to_policy(
            iam.PolicyStatement(
                actions=[
                    "glue:GetDatabase",
                    "glue:GetTable",
                    "glue:GetPartitions",
                    "glue:CreateTable",
                    "glue:UpdateTable",
                    "glue:BatchCreatePartition",
                ],
                resources=[
                    f"arn:aws:glue:{Aws.REGION}:{Aws.ACCOUNT_ID}:catalog",
                    f"arn:aws:glue:{Aws.REGION}:{Aws.ACCOUNT_ID}:database/smus_cost_reporting",
                    f"arn:aws:glue:{Aws.REGION}:{Aws.ACCOUNT_ID}:table/smus_cost_reporting/*",
                ],
            )
        )

        # CloudWatch Logs permissions
        glue_etl_role.add_to_policy(
            iam.PolicyStatement(
                actions=[
                    "logs:CreateLogGroup",
                    "logs:CreateLogStream",
                    "logs:PutLogEvents",
                ],
                resources=["*"],
            )
        )

        # 4c. Glue ETL job definition
        self.glue_etl_job = glue.CfnJob(
            self,
            "CurEnrichmentJob",
            name="smus-cur-enrichment",
            role=glue_etl_role.role_arn,
            command=glue.CfnJob.JobCommandProperty(
                name="glueetl",
                script_location=etl_script_asset.s3_object_url,
                python_version="3",
            ),
            glue_version="4.0",
            worker_type="G.1X",
            number_of_workers=2,
            default_arguments={
                "--CUR_S3_PATH": f"s3://{self.cur_bucket.bucket_name}/smus-cur-export/",
                "--ENRICHED_S3_PATH": f"s3://{self.enriched_bucket.bucket_name}/enriched/",
                "--DYNAMODB_TABLE_NAME": self.lookup_table.table_name,
                "--job-language": "python",
                "--enable-continuous-cloudwatch-log": "true",
            },
        )

        # ---------------------------------------------------------------
        # 5. Glue Crawler — Database, IAM Role, Crawler, EventBridge trigger
        # ---------------------------------------------------------------

        # 5a. Glue database
        self.glue_database = glue.CfnDatabase(
            self,
            "CostReportingDatabase",
            catalog_id=Aws.ACCOUNT_ID,
            database_input=glue.CfnDatabase.DatabaseInputProperty(
                name="smus_cost_reporting",
                description="SMUS Cost Reporting — enriched CUR data catalog",
            ),
        )

        # 5b. IAM role for Glue Crawler (Task 7.2)
        glue_crawler_role = iam.Role(
            self,
            "GlueCrawlerRole",
            assumed_by=iam.ServicePrincipal("glue.amazonaws.com"),
            description="Execution role for the SMUS enriched CUR Glue Crawler",
        )

        # S3 read on enriched CUR bucket
        glue_crawler_role.add_to_policy(
            iam.PolicyStatement(
                actions=["s3:GetObject", "s3:ListBucket"],
                resources=[
                    self.enriched_bucket.bucket_arn,
                    self.enriched_bucket.arn_for_objects("*"),
                ],
            )
        )

        # Glue catalog write permissions
        glue_crawler_role.add_to_policy(
            iam.PolicyStatement(
                actions=[
                    "glue:GetDatabase",
                    "glue:GetTable",
                    "glue:CreateTable",
                    "glue:UpdateTable",
                    "glue:GetPartitions",
                    "glue:BatchCreatePartition",
                    "glue:BatchGetPartition",
                    "glue:UpdatePartition",
                ],
                resources=[
                    f"arn:aws:glue:{Aws.REGION}:{Aws.ACCOUNT_ID}:catalog",
                    f"arn:aws:glue:{Aws.REGION}:{Aws.ACCOUNT_ID}:database/smus_cost_reporting",
                    f"arn:aws:glue:{Aws.REGION}:{Aws.ACCOUNT_ID}:table/smus_cost_reporting/*",
                ],
            )
        )

        # CloudWatch Logs permissions
        glue_crawler_role.add_to_policy(
            iam.PolicyStatement(
                actions=[
                    "logs:CreateLogGroup",
                    "logs:CreateLogStream",
                    "logs:PutLogEvents",
                ],
                resources=["*"],
            )
        )

        # 5c. Glue Crawler
        self.glue_crawler = glue.CfnCrawler(
            self,
            "EnrichedCurCrawler",
            name="smus-enriched-cur-crawler",
            role=glue_crawler_role.role_arn,
            database_name="smus_cost_reporting",
            table_prefix="enriched_",
            targets=glue.CfnCrawler.TargetsProperty(
                s3_targets=[
                    glue.CfnCrawler.S3TargetProperty(
                        path=f"s3://{self.enriched_bucket.bucket_name}/enriched/",
                    )
                ],
            ),
            schema_change_policy=glue.CfnCrawler.SchemaChangePolicyProperty(
                update_behavior="UPDATE_IN_DATABASE",
                delete_behavior="LOG",
            ),
        )

        # Crawler depends on the database being created first
        self.glue_crawler.add_dependency(self.glue_database)

        # 5d. EventBridge rule: trigger crawler when ETL job succeeds
        self.crawler_trigger_rule = events.Rule(
            self,
            "EtlJobSucceededRule",
            rule_name="smus-etl-job-succeeded-trigger-crawler",
            description="Triggers Glue Crawler after the CUR enrichment ETL job succeeds",
            event_pattern=events.EventPattern(
                source=["aws.glue"],
                detail_type=["Glue Job State Change"],
                detail={
                    "jobName": [self.glue_etl_job.name],
                    "state": ["SUCCEEDED"],
                },
            ),
        )

        # Grant EventBridge permission to start the crawler via a Lambda-backed approach
        # Use a direct Glue StartCrawler API call via EventBridge IAM role
        crawler_trigger_role = iam.Role(
            self,
            "CrawlerTriggerRole",
            assumed_by=iam.ServicePrincipal("events.amazonaws.com"),
            description="Allows EventBridge to start the Glue Crawler",
        )

        crawler_trigger_role.add_to_policy(
            iam.PolicyStatement(
                actions=["glue:StartCrawler"],
                resources=[
                    f"arn:aws:glue:{Aws.REGION}:{Aws.ACCOUNT_ID}:crawler/smus-enriched-cur-crawler"
                ],
            )
        )

        # ---------------------------------------------------------------
        # 6. SNS Alerts — Pipeline failure notifications
        # ---------------------------------------------------------------

        # 6a. SNS topic for pipeline alerts
        self.alerts_topic = sns.Topic(
            self,
            "CostReportingAlertsTopic",
            topic_name="smus-cost-reporting-alerts",
            display_name="SMUS Cost Reporting Pipeline Alerts",
        )

        # 6b. EventBridge rule: Glue ETL job failure → SNS
        self.etl_failure_rule = events.Rule(
            self,
            "EtlJobFailedRule",
            rule_name="smus-etl-job-failed-alert",
            description="Sends SNS notification when the CUR enrichment ETL job fails",
            event_pattern=events.EventPattern(
                source=["aws.glue"],
                detail_type=["Glue Job State Change"],
                detail={
                    "jobName": [self.glue_etl_job.name],
                    "state": ["FAILED", "TIMEOUT", "ERROR"],
                },
            ),
        )

        self.etl_failure_rule.add_target(targets.SnsTopic(self.alerts_topic))

        # 6c. Lambda failure destination → SNS
        # Configure an on-failure destination so that Lambda invocation
        # failures are forwarded to the alerts topic.
        failure_destination = destinations.SnsDestination(self.alerts_topic)
        self.orchestrator_fn.configure_async_invoke(
            on_failure=failure_destination,
            max_event_age=Duration.hours(1),
            retry_attempts=2,
        )

        # ---------------------------------------------------------------
        # 7. QuickSight Dashboard
        # ---------------------------------------------------------------
        # QuickSight data source, dataset, analysis, and dashboard are
        # provisioned via a separate boto3 script rather than CDK, because
        # QuickSight L1 constructs (CfnDataSource, CfnDataSet, etc.) are
        # complex and fragile for dashboard definitions with visuals/filters.
        #
        # Run after CDK deployment:
        #   python scripts/setup_quicksight.py \
        #       --account-id <ACCOUNT_ID> \
        #       --region <REGION> \
        #       --quicksight-user <QS_USER_ARN> \
        #       [--namespace default] [--viewers <ARN> ...]
        #
        # The script creates:
        #   - Athena data source → smus_cost_reporting Glue database
        #   - Custom SQL dataset (SPICE, daily refresh)
        #   - Analysis + Dashboard with 6 visuals and 7 interactive filters
        #   - Viewer permissions for additional principals
        # ---------------------------------------------------------------

        # ---------------------------------------------------------------
        # 8. CDK Outputs — Key resource identifiers
        # ---------------------------------------------------------------

        # DynamoDB
        CfnOutput(self, "LookupTableName",
                  value=self.lookup_table.table_name,
                  description="DynamoDB lookup table name")
        CfnOutput(self, "LookupTableArn",
                  value=self.lookup_table.table_arn,
                  description="DynamoDB lookup table ARN")

        # S3 Buckets
        CfnOutput(self, "CurBucketName",
                  value=self.cur_bucket.bucket_name,
                  description="CUR S3 bucket name")
        CfnOutput(self, "EnrichedCurBucketName",
                  value=self.enriched_bucket.bucket_name,
                  description="Enriched CUR S3 bucket name")

        # Glue ETL
        CfnOutput(self, "GlueEtlJobName",
                  value=self.glue_etl_job.name,
                  description="Glue ETL job name")

        # Glue Catalog
        CfnOutput(self, "GlueDatabaseName",
                  value=self.glue_database.database_input.name,
                  description="Glue database name")
        CfnOutput(self, "GlueCrawlerName",
                  value=self.glue_crawler.name,
                  description="Glue crawler name")

        # SNS
        CfnOutput(self, "AlertsTopicArn",
                  value=self.alerts_topic.topic_arn,
                  description="SNS alerts topic ARN")

        # Lambda
        CfnOutput(self, "OrchestratorFunctionName",
                  value=self.orchestrator_fn.function_name,
                  description="Orchestrator Lambda function name")
        CfnOutput(self, "OrchestratorFunctionArn",
                  value=self.orchestrator_fn.function_arn,
                  description="Orchestrator Lambda function ARN")

        # EventBridge
        CfnOutput(self, "ProjectLifecycleRuleName",
                  value=self.project_lifecycle_rule.rule_name,
                  description="EventBridge rule name for DataZone project lifecycle events")
