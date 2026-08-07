"""
Orchestrator Lambda — routes DataZone project lifecycle events to DynamoDB operations.

Environment variables:
    LOOKUP_TABLE_NAME — DynamoDB table name (required)
    MAX_RETRIES       — retry count (default: 3)
"""

import json
import logging
import os
import random
import time

import boto3

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

LOOKUP_TABLE_NAME = os.environ.get("LOOKUP_TABLE_NAME", "smus-project-tag-lookup")
MAX_RETRIES = int(os.environ.get("MAX_RETRIES", "3"))

BASE_DELAY_S = 0.1  # 100 ms
MAX_DELAY_S = 2.0   # 2 s


def _get_clients():
    """Return boto3 clients/resources (extracted for testability)."""
    dz_client = boto3.client("datazone")
    ddb_resource = boto3.resource("dynamodb")
    table = ddb_resource.Table(LOOKUP_TABLE_NAME)
    return dz_client, table


def _retry_with_backoff(fn, *, domain_id: str, project_id: str, operation: str):
    """
    Execute *fn* with exponential backoff + jitter.

    Retries up to MAX_RETRIES times. On exhaustion, logs a structured error
    and re-raises the last exception.
    """
    last_exc = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            return fn()
        except Exception as exc:
            last_exc = exc
            if attempt < MAX_RETRIES:
                delay = min(BASE_DELAY_S * (2 ** (attempt - 1)), MAX_DELAY_S)
                jitter = random.uniform(0, delay)  # nosec B311 — jitter for retry backoff, not security
                sleep_time = delay + jitter
                logger.warning(
                    "Retry %d/%d for %s (domainId=%s, projectId=%s): %s — sleeping %.3fs",
                    attempt,
                    MAX_RETRIES,
                    operation,
                    domain_id,
                    project_id,
                    str(exc),
                    sleep_time,
                )
                time.sleep(sleep_time)

    # All retries exhausted — structured error log
    logger.error(
        json.dumps(
            {
                "message": "All retries exhausted",
                "domainId": domain_id,
                "projectId": project_id,
                "operation": operation,
                "error": str(last_exc),
            }
        )
    )
    raise last_exc  # type: ignore[misc]



# ---------------------------------------------------------------------------
# Event payload extraction helpers
# ---------------------------------------------------------------------------

def _extract_tags_from_event(detail: dict) -> dict:
    """
    Extract custom tags from the CloudTrail event payload.
    
    Tags are in responseElements.resourceTags as a list of
    {key, value, source} dicts. This avoids the race condition
    where GetProject returns empty tags during UPDATING state.
    """
    tags = {}
    response_elements = detail.get("responseElements") or {}
    
    # resourceTags in responseElements is a list of {key, value, source}
    for tag_entry in response_elements.get("resourceTags", []):
        if isinstance(tag_entry, dict) and "key" in tag_entry and "value" in tag_entry:
            tags[tag_entry["key"]] = tag_entry["value"]
    
    # Also check requestParameters.resourceTags (flat dict format)
    request_params = detail.get("requestParameters") or {}
    req_tags = request_params.get("resourceTags", {})
    if isinstance(req_tags, dict):
        tags.update(req_tags)
    
    return tags


def _extract_identifiers(detail: dict) -> tuple[str, str, str]:
    """
    Extract (event_name, domain_id, project_id) from a CloudTrail detail block.
    """
    event_name: str = detail.get("eventName", "")

    if event_name == "CreateProject":
        response_elements = detail.get("responseElements") or {}
        domain_id = response_elements.get("domainId", "")
        project_id = response_elements.get("id", "")
    else:
        request_params = detail.get("requestParameters") or {}
        domain_id = request_params.get("domainIdentifier", "")
        project_id = (
            request_params.get("identifier", "")
            or request_params.get("projectIdentifier", "")
        )

    if not domain_id or not project_id:
        raise ValueError(
            f"Missing DomainId or ProjectId in event payload "
            f"(eventName={event_name}, domainId={domain_id!r}, projectId={project_id!r})"
        )

    return event_name, domain_id, project_id


def _fetch_names(dz_client, domain_id: str, project_id: str) -> dict:
    """
    Fetch human-readable names for domain, domain unit, and project.

    Returns a dict with domainName, domainUnitName, and projectName.
    On failure for any name, logs a warning and uses an empty string.
    """
    names = {}

    # Project name + domain unit ID
    try:
        project = dz_client.get_project(
            domainIdentifier=domain_id, identifier=project_id
        )
        names["projectName"] = project.get("name", "")
        domain_unit_id = project.get("domainUnitId", "")
    except Exception as exc:
        logger.warning("Failed to fetch project name: %s", str(exc))
        names["projectName"] = ""
        domain_unit_id = ""

    # Domain name
    try:
        domain = dz_client.get_domain(identifier=domain_id)
        names["domainName"] = domain.get("name", "")
    except Exception as exc:
        logger.warning("Failed to fetch domain name: %s", str(exc))
        names["domainName"] = ""

    # Domain unit name
    if domain_unit_id:
        try:
            du = dz_client.get_domain_unit(
                domainIdentifier=domain_id, identifier=domain_unit_id
            )
            names["domainUnitName"] = du.get("name", "")
        except Exception as exc:
            logger.warning("Failed to fetch domain unit name: %s", str(exc))
            names["domainUnitName"] = ""
    else:
        names["domainUnitName"] = ""

    return names


# ---------------------------------------------------------------------------
# Per-event-type handlers
# ---------------------------------------------------------------------------

def _handle_create(dz_client, table, domain_id: str, project_id: str, detail: dict) -> dict:
    """Extract tags from event or fetch via GetProject, write record to DynamoDB."""

    def _do():
        # First try to get tags from the CloudTrail event payload
        tags = _extract_tags_from_event(detail)
        
        # Fallback: if no tags in event, call GetProject API
        if not tags:
            project = dz_client.get_project(
                domainIdentifier=domain_id, identifier=project_id
            )
            for tag_entry in project.get("resourceTags", []):
                tags[tag_entry["key"]] = tag_entry["value"]
            for key, value in project.get("tags", {}).items():
                tags[key] = value

        # Fetch human-readable names
        names = _fetch_names(dz_client, domain_id, project_id)

        logger.info("Tags for %s/%s: %s, names: %s", domain_id, project_id, json.dumps(tags), json.dumps(names))
        item = {"domainId": domain_id, "projectId": project_id, **names, **tags}
        table.put_item(Item=item)
        return item

    _retry_with_backoff(
        _do, domain_id=domain_id, project_id=project_id, operation="CreateProject"
    )
    return {
        "statusCode": 200,
        "body": json.dumps(
            {
                "operation": "create",
                "domainId": domain_id,
                "projectId": project_id,
                "success": True,
            }
        ),
    }


def _handle_update(dz_client, table, domain_id: str, project_id: str, detail: dict) -> dict:
    """Extract tags from event or fetch via GetProject, upsert record in DynamoDB."""

    def _do():
        # First try to get tags from the CloudTrail event payload
        tags = _extract_tags_from_event(detail)
        
        # Fallback: if no tags in event, call GetProject API
        if not tags:
            project = dz_client.get_project(
                domainIdentifier=domain_id, identifier=project_id
            )
            for tag_entry in project.get("resourceTags", []):
                tags[tag_entry["key"]] = tag_entry["value"]
            for key, value in project.get("tags", {}).items():
                tags[key] = value

        # Fetch human-readable names
        names = _fetch_names(dz_client, domain_id, project_id)

        logger.info("Tags for %s/%s: %s, names: %s", domain_id, project_id, json.dumps(tags), json.dumps(names))
        item = {"domainId": domain_id, "projectId": project_id, **names, **tags}
        table.put_item(Item=item)  # upsert — overwrites existing record
        return item

    _retry_with_backoff(
        _do, domain_id=domain_id, project_id=project_id, operation="UpdateProject"
    )
    return {
        "statusCode": 200,
        "body": json.dumps(
            {
                "operation": "update",
                "domainId": domain_id,
                "projectId": project_id,
                "success": True,
            }
        ),
    }


def _handle_delete(table, domain_id: str, project_id: str) -> dict:
    """Delete record from DynamoDB. Log info if record doesn't exist."""

    def _do():
        response = table.delete_item(
            Key={"domainId": domain_id, "projectId": project_id},
            ReturnValues="ALL_OLD",
        )
        if "Attributes" not in response:
            logger.info(
                "DeleteProject: no existing record for domainId=%s, projectId=%s",
                domain_id,
                project_id,
            )
        return response

    _retry_with_backoff(
        _do, domain_id=domain_id, project_id=project_id, operation="DeleteProject"
    )
    return {
        "statusCode": 200,
        "body": json.dumps(
            {
                "operation": "delete",
                "domainId": domain_id,
                "projectId": project_id,
                "success": True,
            }
        ),
    }


# ---------------------------------------------------------------------------
# Lambda entry point
# ---------------------------------------------------------------------------

def handler(event: dict, context) -> dict:
    """
    Route DataZone lifecycle events to the appropriate DynamoDB operation.

    Expected event shape (EventBridge → CloudTrail):
        {
            "detail": {
                "eventName": "CreateProject" | "UpdateProject" | "DeleteProject",
                "requestParameters": { "domainIdentifier": "...", "identifier": "..." },
                "responseElements": { "id": "...", "domainId": "..." }
            }
        }
    """
    detail = event.get("detail")
    if not detail:
        logger.warning(
            "Malformed event — missing 'detail': source=%s, detail-type=%s",
            event.get("source"),
            event.get("detail-type"),
        )
        return {
            "statusCode": 400,
            "body": json.dumps({"error": "Malformed event payload — missing 'detail'"}),
        }

    try:
        event_name, domain_id, project_id = _extract_identifiers(detail)
    except ValueError as exc:
        logger.warning("Malformed event payload: %s | source=%s, detail-type=%s", str(exc), event.get("source"), event.get("detail-type"))
        return {
            "statusCode": 400,
            "body": json.dumps({"error": str(exc)}),
        }

    logger.info(
        "Processing %s for domainId=%s, projectId=%s",
        event_name,
        domain_id,
        project_id,
    )

    dz_client, table = _get_clients()

    if event_name == "CreateProject":
        return _handle_create(dz_client, table, domain_id, project_id, detail)
    elif event_name == "UpdateProject":
        return _handle_update(dz_client, table, domain_id, project_id, detail)
    elif event_name == "DeleteProject":
        return _handle_delete(table, domain_id, project_id)
    else:
        logger.warning("Unrecognized eventName: %s", event_name)
        return {
            "statusCode": 400,
            "body": json.dumps({"error": f"Unrecognized eventName: {event_name}"}),
        }
