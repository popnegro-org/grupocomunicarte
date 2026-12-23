# SMTP2GO activity audit

This workflow reads delivery events through the read-only /activity/search API endpoint. It does not send email or change SMTP, DNS, Render, or mailbox configuration.

## One-time setup

1. In the GitHub repository, open **Settings → Secrets and variables → Actions**.
2. Create a repository secret named **SMTP2GO_API_KEY**.
3. Paste the SMTP2GO API key into the secret value and save it. Do not put the key in source files, workflow inputs, issues, or chat.
4. Ensure the SMTP2GO API key has permission for **/activity/search** only.

## Run and retrieve the report

- Manual: **Actions → SMTP2GO delivery audit → Run workflow**. Choose a 1–5 day window.
- Automatic: daily at 10:17 UTC after this workflow is merged into the repository's default branch.
- Download the run artifact. It contains summary.md (event counts and SMTP diagnostics), activity.csv, and activity.json.

## Artifact privacy

The repository is public. GitHub documents that people with read access can download workflow artifacts; therefore, every uploaded artifact must be treated as public.

The report generator uses an explicit field allowlist. It excludes sender and recipient addresses, To/Cc lists, subjects, raw SMTP2GO message IDs, and other unneeded API fields. Email addresses appearing inside SMTP response text are redacted. A truncated SHA-256 reference is used only to correlate events belonging to the same message.

Historical artifacts created before this sanitization change may still contain personal or business information until they expire or are deleted. Review and remove those historical artifacts through the GitHub Actions UI if their continued public availability is not acceptable.

## Retention and interpretation

SMTP2GO documents up to 5 days of activity search history on Free plans. The script therefore limits the requested range to 1–5 days. A daily run reduces the risk of losing detail, but a missed run older than the retention window cannot be reconstructed from this API.

A delivered event means the destination server accepted the message; it does not prove Inbox placement or that a person read it. Inspect smtp_response for deferred, bounced, rejected, or spam events before changing mail infrastructure.

## Local validation

    python -m unittest discover -s tests -p 'test_smtp2go_activity_audit.py' -v
    python scripts/smtp2go_activity_audit.py --days 1 --output smtp2go-report


## Client-facing weekly report

The audit also generates client-report.pdf, an aggregate-only executive summary intended for the customer. It contains the audited time window, processed and delivered event counts, bounce/rejection/spam counts, a qualified status, and the delivery-acceptance limitation. It does not include message addresses, subjects, SMTP response text, hosts, outbound IPs, or message references.

The PDF is generated only after the authenticated audit succeeds. Pull requests install the report dependency and run unit tests, but do not query SMTP2GO or generate customer reports. The PDF is stored in the same seven-day GitHub Actions artifact; no email is sent automatically.

Status wording is deliberately conservative:
- SIN ACTIVIDAD REGISTRADA: no events were returned; this is not evidence of service availability.
- SIN INCIDENCIAS REGISTRADAS: events exist, with no soft bounce, hard bounce, rejection, or spam event.
- REQUIERE REVISIÓN: at least one of those issue events exists.

A delivered event means the destination server accepted the message, not that it reached Inbox or was read.
