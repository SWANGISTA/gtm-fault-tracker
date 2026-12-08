from django.contrib import admin
from django.db import connection
from django.http import JsonResponse
from django.urls import include, path

from web.views import protected_media

admin.site.site_header = "GTM Fault Tracker"
admin.site.site_title = "GTM Fault Tracker"
admin.site.index_title = "Administration"


def health(request):
    """Returns 200 when the app is up and the database answers."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        db = "ok"
    except Exception:
        db = "error"
    status = 200 if db == "ok" else 503
    return JsonResponse({"status": "ok" if db == "ok" else "error", "database": db}, status=status)


urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/health", health),
    path("api/v1/", include("faults.urls")),
    # Photos are private: served to staff only (with S3 storage, photo links go to the bucket).
    path("media/<path:path>", protected_media, name="protected-media"),
    path("", include("web.urls")),
]
