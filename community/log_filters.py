"""Logging filters referenced from LOGGING in lakecolony/settings.py."""


def not_health_check(record):
    """Return False for log records about requests to the health check, so they are not emailed.

    An uptime monitor polls /healthz/ every few minutes and alerts on its own when it fails; emailing each failed
    poll as well would flood the admins during an outage. The records still reach the console log.
    """
    match = getattr(getattr(record, "request", None), "resolver_match", None)
    return getattr(match, "url_name", None) != "healthz"
