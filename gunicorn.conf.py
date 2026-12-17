"""Gunicorn settings, loaded automatically because the systemd units start gunicorn in the app checkout.

Bind address and worker count stay in the units (deploy/*.service); deploys update this file like any other code.
"""

# One line per request on stdout, which systemd stores in the journal (journalctl -u lakecolony).
accesslog = "-"
# Caddy is the only client gunicorn sees, so log the visitor address Caddy passes in X-Forwarded-For.
access_log_format = '%({x-forwarded-for}i)s "%(r)s" %(s)s %(b)s %(M)sms "%(a)s"'
