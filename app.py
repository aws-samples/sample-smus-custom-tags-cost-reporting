#!/usr/bin/env python3
import aws_cdk as cdk
import cdk_nag

from stacks.smus_cost_reporting_stack import SmusCostReportingStack

app = cdk.App()

SmusCostReportingStack(
    app,
    "SmusCostReportingStack",
    env=cdk.Environment(
        account="<YOUR_ACCOUNT_ID>",
        region="us-east-1",
    ),
)

# CDK Nag — AWS Solutions security checks
cdk.Aspects.of(app).add(cdk_nag.AwsSolutionsChecks())

app.synth()
