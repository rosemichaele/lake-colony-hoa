"""HTTP middleware for the Lake Colony site."""

# Everything the site loads comes from its own origin: no inline scripts, CDNs or third-party embeds.
# Inline styles stay allowed because Django admin uses style attributes.
CONTENT_SECURITY_POLICY = "; ".join(
    (
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data:",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    )
)


def content_security_policy(get_response):
    """Add a Content-Security-Policy header to every response that does not set its own."""

    def middleware(request):
        """Set the default policy on the response."""
        response = get_response(request)
        response.headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
        return response

    return middleware
