#!/usr/bin/env python3
"""
Upload augmented CUR Parquet file to the CUR S3 bucket.

Uploads the file under the correct path prefix matching the CUR 2.0
delivery structure: {export-name}/data/BILLING_PERIOD=YYYY-MM/
"""

import argparse
from datetime import datetime

import boto3

ACCOUNT_ID = "<AWS Account ID>"
DEFAULT_REGION = "us-west-2"
DEFAULT_EXPORT_NAME = "smus-cur-export"
DEFAULT_INPUT_FILE = "MyCurReport-augmented.snappy.parquet"


def get_bucket_name(region: str = DEFAULT_REGION) -> str:
    return f"smus-cur-report-{ACCOUNT_ID}-{region}"


def upload_cur(
    input_file: str = DEFAULT_INPUT_FILE,
    region: str = DEFAULT_REGION,
    export_name: str = DEFAULT_EXPORT_NAME,
    billing_period: str | None = None,
) -> None:
    """Upload augmented CUR file to S3 under the correct path prefix."""
    if billing_period is None:
        billing_period = datetime.now().strftime("%Y-%m")

    bucket = get_bucket_name(region)
    s3_key = f"{export_name}/data/BILLING_PERIOD={billing_period}/{input_file.split('/')[-1]}"

    s3 = boto3.client("s3", region_name=region)

    print(f"Uploading {input_file}")
    print(f"  Bucket: {bucket}")
    print(f"  Key:    {s3_key}")

    s3.upload_file(input_file, bucket, s3_key)

    print(f"\nDone. File uploaded to s3://{bucket}/{s3_key}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Upload augmented CUR to S3")
    parser.add_argument("--file", default=DEFAULT_INPUT_FILE, help="Input Parquet file")
    parser.add_argument("--region", default=DEFAULT_REGION, help="AWS region")
    parser.add_argument("--export-name", default=DEFAULT_EXPORT_NAME, help="CUR export name")
    parser.add_argument(
        "--billing-period",
        default=None,
        help="Billing period (YYYY-MM), defaults to current month",
    )
    args = parser.parse_args()

    upload_cur(
        input_file=args.file,
        region=args.region,
        export_name=args.export_name,
        billing_period=args.billing_period,
    )
