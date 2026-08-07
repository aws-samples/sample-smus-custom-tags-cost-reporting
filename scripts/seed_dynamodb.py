#!/usr/bin/env python3
"""
Seed the DynamoDB lookup table with synthetic tag mappings.

Writes records to the `smus-project-tag-lookup` table for each
synthetic DomainId/ProjectId pair with CostCenter, Team, and
Environment custom tags.
"""

import boto3

TABLE_NAME = "smus-project-tag-lookup"

# Tag mappings for each synthetic DomainId/ProjectId pair
TAG_MAPPINGS = {
    # Domain 1 — ML Platform team
    ("dzd_domain1", "proj_a1"): {
        "CostCenter": "CC-100",
        "Team": "ML-Platform",
        "Environment": "Production",
    },
    ("dzd_domain1", "proj_a2"): {
        "CostCenter": "CC-100",
        "Team": "ML-Platform",
        "Environment": "Staging",
    },
    ("dzd_domain1", "proj_a3"): {
        "CostCenter": "CC-100",
        "Team": "ML-Platform",
        "Environment": "Development",
    },
    # Domain 2 — Data Engineering team
    ("dzd_domain2", "proj_b1"): {
        "CostCenter": "CC-200",
        "Team": "Data-Engineering",
        "Environment": "Production",
    },
    ("dzd_domain2", "proj_b2"): {
        "CostCenter": "CC-200",
        "Team": "Data-Engineering",
        "Environment": "Staging",
    },
    # Domain 3 — Analytics team
    ("dzd_domain3", "proj_c1"): {
        "CostCenter": "CC-300",
        "Team": "Analytics",
        "Environment": "Production",
    },
    ("dzd_domain3", "proj_c2"): {
        "CostCenter": "CC-300",
        "Team": "Analytics",
        "Environment": "Staging",
    },
    ("dzd_domain3", "proj_c3"): {
        "CostCenter": "CC-300",
        "Team": "Analytics",
        "Environment": "Development",
    },
    ("dzd_domain3", "proj_c4"): {
        "CostCenter": "CC-301",
        "Team": "Analytics-Research",
        "Environment": "Development",
    },
    ("dzd_domain3", "proj_c5"): {
        "CostCenter": "CC-301",
        "Team": "Analytics-Research",
        "Environment": "Sandbox",
    },
}


def seed_table(table_name: str = TABLE_NAME) -> None:
    """Write all tag mapping records to DynamoDB."""
    dynamodb = boto3.resource("dynamodb")
    table = dynamodb.Table(table_name)

    print(f"Seeding table: {table_name}")
    for (domain_id, project_id), tags in TAG_MAPPINGS.items():
        item = {"domainId": domain_id, "projectId": project_id, **tags}
        table.put_item(Item=item)
        print(f"  Put: {domain_id}/{project_id} -> {tags}")

    print(f"\nDone. Wrote {len(TAG_MAPPINGS)} records to {table_name}.")


if __name__ == "__main__":
    seed_table()
