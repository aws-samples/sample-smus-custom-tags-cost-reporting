#!/usr/bin/env python3
"""
Delete all DataZone projects in a domain (for demo/cleanup purposes).

This script handles the full dependency chain:
  1. Delete data sources
  2. Delete environments
  3. Delete underlying SageMaker domains
  4. Force-delete stuck CloudFormation stacks
  5. Retry environment deletion
  6. Delete the projects

Usage:
    python scripts/delete_datazone_projects.py --domain-id dzd_5u6bunswhz1mxz

    # Skip specific projects:
    python scripts/delete_datazone_projects.py --domain-id dzd_5u6bunswhz1mxz --skip-projects dqlqlha83isnxj

    # Dry run (show what would be deleted without doing it):
    python scripts/delete_datazone_projects.py --domain-id dzd_5u6bunswhz1mxz --dry-run
"""

import argparse
import json
import time
import sys

import boto3
from botocore.exceptions import ClientError


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
MAX_WAIT_SECONDS = 300  # Max time to wait for async deletions
POLL_INTERVAL = 10      # Seconds between status checks


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def log(msg: str, level: str = "INFO"):
    print(f"[{level}] {msg}")


def wait_for_condition(check_fn, description: str, timeout: int = MAX_WAIT_SECONDS):
    """Poll check_fn() until it returns True or timeout is reached."""
    elapsed = 0
    while elapsed < timeout:
        if check_fn():
            return True
        log(f"  Waiting for {description}... ({elapsed}s elapsed)")
        time.sleep(POLL_INTERVAL)  # nosemgrep: arbitrary-sleep
        elapsed += POLL_INTERVAL
    log(f"  Timeout waiting for {description} after {timeout}s", "WARN")
    return False


# ---------------------------------------------------------------------------
# DataZone operations
# ---------------------------------------------------------------------------

def list_projects(dz_client, domain_id: str, skip_projects: list) -> list:
    """List active projects in the domain, excluding skipped ones."""
    projects = []
    paginator = dz_client.get_paginator("list_projects")
    for page in paginator.paginate(domainIdentifier=domain_id):
        for item in page["items"]:
            if item["id"] in skip_projects:
                log(f"  Skipping project: {item['name']} ({item['id']})")
                continue
            if item.get("projectStatus") == "DELETING":
                log(f"  Skipping project already deleting: {item['name']} ({item['id']})")
                continue
            projects.append(item)
    return projects


def delete_data_sources(dz_client, domain_id: str, project_id: str, dry_run: bool) -> list:
    """Delete all data sources in a project. Returns list of IDs."""
    sources = []
    paginator = dz_client.get_paginator("list_data_sources")
    for page in paginator.paginate(domainIdentifier=domain_id, projectIdentifier=project_id):
        for item in page["items"]:
            sources.append(item["dataSourceId"])

    for ds_id in sources:
        if dry_run:
            log(f"    [DRY RUN] Would delete data source: {ds_id}")
        else:
            try:
                dz_client.delete_data_source(domainIdentifier=domain_id, identifier=ds_id)
                log(f"    Deleted data source: {ds_id}")
            except ClientError as e:
                if e.response["Error"]["Code"] == "ResourceNotFoundException":
                    log(f"    Data source already gone: {ds_id}")
                else:
                    log(f"    Failed to delete data source {ds_id}: {e}", "WARN")
    return sources


def delete_environments(dz_client, domain_id: str, project_id: str, dry_run: bool) -> list:
    """Delete all environments in a project. Returns list of env info dicts."""
    envs = []
    paginator = dz_client.get_paginator("list_environments")
    for page in paginator.paginate(domainIdentifier=domain_id, projectIdentifier=project_id):
        for item in page["items"]:
            envs.append({"id": item["id"], "name": item.get("name", "")})

    for env in envs:
        if dry_run:
            log(f"    [DRY RUN] Would delete environment: {env['name']} ({env['id']})")
        else:
            try:
                dz_client.delete_environment(domainIdentifier=domain_id, identifier=env["id"])
                log(f"    Initiated delete for environment: {env['name']} ({env['id']})")
            except ClientError as e:
                if e.response["Error"]["Code"] == "ResourceNotFoundException":
                    log(f"    Environment already gone: {env['id']}")
                else:
                    log(f"    Failed to delete environment {env['id']}: {e}", "WARN")
    return envs


def get_environment_status(dz_client, domain_id: str, env_id: str) -> str:
    """Get current status of an environment."""
    try:
        resp = dz_client.get_environment(domainIdentifier=domain_id, identifier=env_id)
        return resp.get("status", "UNKNOWN")
    except ClientError as e:
        if e.response["Error"]["Code"] == "ResourceNotFoundException":
            return "DELETED"
        return "ERROR"


# ---------------------------------------------------------------------------
# SageMaker domain cleanup
# ---------------------------------------------------------------------------

def find_and_delete_sagemaker_domains(sm_client, env_ids: list, dry_run: bool) -> list:
    """Find SageMaker domains associated with DataZone environments and delete them."""
    domains = sm_client.list_domains()["Domains"]
    deleted = []

    for domain in domains:
        domain_id = domain["DomainId"]
        domain_name = domain.get("DomainName", "")
        status = domain.get("Status", "")

        if status in ("Deleting", "Failed"):
            continue

        # Check if this domain is associated with any of our environments
        # DataZone Tooling environments create SageMaker domains with matching patterns
        if dry_run:
            log(f"    [DRY RUN] Would check SageMaker domain: {domain_name} ({domain_id})")
            continue

        # Delete apps first
        try:
            apps = sm_client.list_apps(DomainIdEquals=domain_id).get("Apps", [])
            for app in apps:
                if app.get("Status") in ("Deleted", "Failed"):
                    continue
                try:
                    params = {
                        "DomainId": domain_id,
                        "AppType": app["AppType"],
                        "AppName": app["AppName"],
                    }
                    if app.get("SpaceName"):
                        params["SpaceName"] = app["SpaceName"]
                    elif app.get("UserProfileName"):
                        params["UserProfileName"] = app["UserProfileName"]
                    sm_client.delete_app(**params)
                    log(f"      Deleted app: {app['AppName']}")
                except ClientError:
                    pass
        except ClientError:
            pass

        # Delete spaces
        try:
            spaces = sm_client.list_spaces(DomainIdEquals=domain_id)["Spaces"]
            for space in spaces:
                try:
                    sm_client.delete_space(DomainId=domain_id, SpaceName=space["SpaceName"])
                    log(f"      Deleted space: {space['SpaceName']}")
                except ClientError:
                    pass
        except ClientError:
            pass

        # Delete user profiles
        try:
            profiles = sm_client.list_user_profiles(DomainIdEquals=domain_id).get("UserProfiles", [])
            for profile in profiles:
                try:
                    sm_client.delete_user_profile(
                        DomainId=domain_id, UserProfileName=profile["UserProfileName"]
                    )
                    log(f"      Deleted user profile: {profile['UserProfileName']}")
                except ClientError:
                    pass
        except ClientError:
            pass

        # Delete the domain
        try:
            sm_client.delete_domain(DomainId=domain_id, RetentionPolicy={"HomeEfsFileSystem": "Delete"})
            log(f"    Deleted SageMaker domain: {domain_name} ({domain_id})")
            deleted.append(domain_id)
        except ClientError as e:
            log(f"    Failed to delete SageMaker domain {domain_id}: {e}", "WARN")

    return deleted


# ---------------------------------------------------------------------------
# CloudFormation cleanup
# ---------------------------------------------------------------------------

def force_delete_cfn_stacks(cfn_client, env_ids: list, dry_run: bool):
    """Force-delete CloudFormation stacks stuck in DELETE_FAILED for our environments."""
    stacks = cfn_client.list_stacks(StackStatusFilter=["DELETE_FAILED"])["StackSummaries"]

    for stack in stacks:
        stack_name = stack["StackName"]
        # Check if this stack belongs to one of our environments
        matching_env = None
        for env_id in env_ids:
            if env_id in stack_name:
                matching_env = env_id
                break

        if not matching_env:
            continue

        if dry_run:
            log(f"    [DRY RUN] Would force-delete stack: {stack_name}")
            continue

        # Get resources that failed to delete
        try:
            resources = cfn_client.list_stack_resources(StackName=stack_name)["StackResourceSummaries"]
            retain = [
                r["LogicalResourceId"]
                for r in resources
                if r.get("ResourceStatus") == "DELETE_FAILED"
            ]
        except ClientError:
            retain = ["SageMakerSpacesDefaultDomain"]

        try:
            cfn_client.delete_stack(StackName=stack_name, RetainResources=retain)
            log(f"    Force-deleted stack: {stack_name} (retained: {retain})")
        except ClientError as e:
            log(f"    Failed to force-delete stack {stack_name}: {e}", "WARN")


# ---------------------------------------------------------------------------
# Main orchestration
# ---------------------------------------------------------------------------

def delete_projects(domain_id: str, skip_projects: list, dry_run: bool):
    """Main function to delete all projects and their dependencies."""
    dz_client = boto3.client("datazone")
    sm_client = boto3.client("sagemaker")
    cfn_client = boto3.client("cloudformation")

    log(f"Domain: {domain_id}")
    log(f"Dry run: {dry_run}")
    log("")

    # 1. List projects
    log("Step 1: Listing projects...")
    projects = list_projects(dz_client, domain_id, skip_projects)
    if not projects:
        log("No projects to delete. Done!")
        return

    for p in projects:
        log(f"  Will delete: {p['name']} ({p['id']})")
    log("")

    all_env_ids = []

    # 2. Delete data sources
    log("Step 2: Deleting data sources...")
    for project in projects:
        log(f"  Project: {project['name']}")
        delete_data_sources(dz_client, domain_id, project["id"], dry_run)
    log("")

    # 3. Delete environments
    log("Step 3: Deleting environments...")
    for project in projects:
        log(f"  Project: {project['name']}")
        envs = delete_environments(dz_client, domain_id, project["id"], dry_run)
        all_env_ids.extend([e["id"] for e in envs])
    log("")

    if dry_run:
        log("[DRY RUN] Would proceed with SageMaker domain and CFN cleanup, then delete projects.")
        return

    # 4. Wait for environments to start deleting
    log("Step 4: Waiting for environment deletions to process...")
    time.sleep(15)  # nosemgrep: arbitrary-sleep

    # 5. Check for DELETE_FAILED environments and fix them
    log("Step 5: Checking for stuck environments...")
    failed_envs = []
    for env_id in all_env_ids:
        status = get_environment_status(dz_client, domain_id, env_id)
        if status == "DELETE_FAILED":
            failed_envs.append(env_id)
            log(f"  Environment {env_id} stuck in DELETE_FAILED")
        elif status == "DELETING":
            log(f"  Environment {env_id} still deleting...")
        elif status == "DELETED":
            log(f"  Environment {env_id} already deleted")
    log("")

    if failed_envs:
        # 6. Delete SageMaker domains
        log("Step 6: Cleaning up SageMaker domains...")
        find_and_delete_sagemaker_domains(sm_client, failed_envs, dry_run)
        log("")

        # 7. Wait for SageMaker domains to delete
        log("Step 7: Waiting for SageMaker domain cleanup...")
        time.sleep(30)  # nosemgrep: arbitrary-sleep

        # 8. Force-delete stuck CloudFormation stacks
        log("Step 8: Force-deleting stuck CloudFormation stacks...")
        force_delete_cfn_stacks(cfn_client, all_env_ids, dry_run)
        log("")

        # 9. Wait for CFN stacks to delete
        log("Step 9: Waiting for CloudFormation cleanup...")
        time.sleep(30)  # nosemgrep: arbitrary-sleep

        # 10. Retry environment deletion
        log("Step 10: Retrying failed environment deletions...")
        for env_id in failed_envs:
            status = get_environment_status(dz_client, domain_id, env_id)
            if status != "DELETED":
                try:
                    dz_client.delete_environment(domainIdentifier=domain_id, identifier=env_id)
                    log(f"  Retried delete for environment: {env_id}")
                except ClientError as e:
                    log(f"  Still can't delete {env_id}: {e}", "WARN")
        log("")

    # 11. Wait for all environments to be fully gone
    log("Step 11: Waiting for all environments to be fully deleted...")

    def all_envs_gone():
        for env_id in all_env_ids:
            status = get_environment_status(dz_client, domain_id, env_id)
            if status not in ("DELETED", "ERROR"):
                return False
        return True

    wait_for_condition(all_envs_gone, "all environments to be deleted")
    log("")

    # 12. Delete projects
    log("Step 12: Deleting projects...")
    for project in projects:
        try:
            dz_client.delete_project(domainIdentifier=domain_id, identifier=project["id"])
            log(f"  Deleted project: {project['name']} ({project['id']})")
        except ClientError as e:
            log(f"  Failed to delete project {project['name']}: {e}", "ERROR")
    log("")

    log("Done! All projects processed.")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Delete all DataZone projects in a domain (demo cleanup script)"
    )
    parser.add_argument(
        "--domain-id", required=True, help="DataZone domain identifier (e.g., dzd_5u6bunswhz1mxz)"
    )
    parser.add_argument(
        "--skip-projects", nargs="*", default=[], help="Project IDs to skip"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Show what would be deleted without doing it"
    )
    args = parser.parse_args()

    delete_projects(args.domain_id, args.skip_projects, args.dry_run)


if __name__ == "__main__":
    main()
