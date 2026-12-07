from django.conf import settings

from faults import services


def site(request):
    return {
        "DEMO_BANNER": settings.DEMO_BANNER,
        "user_role": services.role_of(getattr(request, "user", None)),
    }
