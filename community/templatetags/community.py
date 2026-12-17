from django import template

register = template.Library()


@register.filter
def resident_name(user):
    """Return how a post's author is shown to other residents.

    Uses the name an administrator entered on the account. Without one, falls back to the username, with any email
    domain removed so usernames that are email addresses are not shown in full to every resident.
    """
    if user is None:
        return "Former resident"
    full_name = user.get_full_name().strip()
    if full_name:
        return full_name
    return user.get_username().split("@", 1)[0]
