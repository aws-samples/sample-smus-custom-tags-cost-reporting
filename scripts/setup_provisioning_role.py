#!/usr/bin/env python3
"""
SageMaker Provisioning Role — Inline Policy Setup.

Adds an inline policy to the existing `AmazonSageMakerProvisioning` IAM role
that permits sagemaker:AddTags and sagemaker:DeleteTags, restricted to the
custom tag keys used by SMUS projects (CostCenter, Team, Environment).

Usage:
    python scripts/setup_provisioning_role.py [--role-name AmazonSageMakerProvisioning]

Prerequisites:
    - The AmazonSageMakerProvisioning role must already exist in the account.
    - Caller must have iam:PutRolePolicy permission.
"""

import argparse
import json
import sys

import boto3
from botocore.exceptions import ClientError

POLICY_NAME = "SMUSCustomTagPermissions"

ALLOWED_TAG_KEYS = ["CostCenter", "Team", "Environment"]

POLICY_DOCUMENT = {
    "Version": "2012-10-17",
    "Statement": [
        {
            "Sid": "AllowSMUSCustomTagging",
            "Effect": "Allow",
            "Action": [
                "sagemaker:AddTags",
                "sagemaker:DeleteTags",
            ],
            "Resource": "*",
            "Condition": {
                "ForAllValues:StringEquals": {
                    "aws:TagKeys": ALLOWED_TAG_KEYS,
                }
            },
        }
    ],
}


def put_inline_policy(role_name: str):
    """Attach the inline policy to the specified IAM role."""
    iam = boto3.client("iam")

    # Verify the role exists
    try:
        iam.get_role(RoleName=role_name)
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "NoSuchEntity":
            print(f"ERROR: IAM role '{role_name}' does not exist.", file=sys.stderr)
            print("Create the role first or verify the role name.", file=sys.stderr)
            sys.exit(1)
        raise

    # Put the inline policy
    iam.put_role_policy(
        RoleName=role_name,
        PolicyName=POLICY_NAME,
        PolicyDocument=json.dumps(POLICY_DOCUMENT),
    )
    print(f"✓ Inline policy '{POLICY_NAME}' attached to role '{role_name}'.")
    print(f"  Permitted actions: sagemaker:AddTags, sagemaker:DeleteTags")
    print(f"  Restricted tag keys: {', '.join(ALLOWED_TAG_KEYS)}")
    print()
    print("Policy document:")
    print(json.dumps(POLICY_DOCUMENT, indent=2))


def main():
    parser = argparse.ArgumentParser(
        description="Add SMUS custom-tag inline policy to SageMaker provisioning role"
    )
    parser.add_argument(
        "--role-name",
        default="AmazonSageMakerProvisioning",
        help="IAM role name (default: AmazonSageMakerProvisioning)",
    )
    args = parser.parse_args()
    put_inline_policy(args.role_name)


if __name__ == "__main__":
    main()
