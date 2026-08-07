# Security Policy

## Reporting a Vulnerability

If you discover a potential security issue in this project, we ask that you notify
AWS/Amazon Security via our [vulnerability reporting page](http://aws.amazon.com/security/vulnerability-reporting/)
or directly via email to aws-security@amazon.com.

Please do **not** create a public GitHub issue for security vulnerabilities.

## Scope and Intended Use

This repository contains **sample/reference code** demonstrating custom tag-based cost
reporting for Amazon SageMaker Unified Studio (SMUS). It is intended for learning and
proof-of-concept purposes. Before deploying any part of this solution to a production
environment, review and apply the hardening recommendations below.

## Production Hardening Recommendations

The following are recommended controls to apply before running this solution in production.
Several of these are already implemented in the CDK stack; verify they meet your
organization's requirements.

### Identity and Access Management (IAM)
- Apply least-privilege scoping to all IAM roles and policies. Glue ETL and Crawler roles
  in this stack are scoped to the specific Glue catalog, database, and table resources
  rather than `*`.
- Review CloudWatch Logs permissions and scope them to specific log group ARNs where
  operationally feasible.
- Enable IAM Access Analyzer to detect unintended external access.

### Data Protection (S3)
- Server-side encryption (`S3_MANAGED`) is enabled on all buckets. Consider using
  AWS KMS customer-managed keys (`KMS`) for stricter key management and audit control.
- Public access is blocked (`BlockPublicAccess.BLOCK_ALL`) on all buckets.
- TLS is enforced (`enforce_ssl=True`) so requests must use HTTPS.
- Enable S3 access logging and object versioning for audit and recovery.
- Configure lifecycle policies to expire or transition data according to retention needs.

### Logging and Monitoring
- Avoid logging full event payloads that may contain sensitive data. The Lambda
  orchestrator logs only non-sensitive metadata fields (`source`, `detail-type`).
- Enable AWS CloudTrail and route Glue/Lambda logs to a centralized, access-controlled
  log store.
- Set CloudWatch alarms on error rates and unexpected invocation patterns.

### Dependency Management
- Dependencies in `requirements.txt` are pinned to exact versions to ensure reproducible,
  reviewable builds.
- Regularly scan dependencies for known CVEs and update pinned versions as patches are
  released.

### Infrastructure Validation
- Run `cdk-nag` against the stack to catch misconfigurations before deployment.
- Deploy first to a non-production account and validate least-privilege access.

## Supported Versions

This is sample code and is provided as-is. Security patches are applied on a best-effort
basis to the `main` branch.
