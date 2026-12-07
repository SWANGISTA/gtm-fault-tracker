from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

app_name = "web"

urlpatterns = [
    # Resident site
    path("", views.home, name="home"),
    path("report/", views.report, name="report"),
    path("report/done/", views.report_done, name="report-done"),
    path("track/", views.track, name="track"),
    path("track/confirm/", views.confirm, name="confirm"),
    path("privacy/", views.privacy, name="privacy"),
    # Staff login
    path("login/", auth_views.LoginView.as_view(redirect_authenticated_user=True), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("start/", views.start, name="start"),
    # Control Centre
    path("cc/", views.cc_dashboard, name="cc-dashboard"),
    path("cc/faults/", views.cc_fault_list, name="cc-faults"),
    path("cc/faults/new/", views.cc_fault_new, name="cc-fault-new"),
    path("cc/faults/<int:pk>/", views.cc_fault_detail, name="cc-fault"),
    path("cc/faults/<int:pk>/<str:action>/", views.cc_fault_action, name="cc-fault-action"),
    # Field app (PWA). The service worker lives under /field/ so its scope is the field app only.
    path("field/", views.field_jobs, name="field-jobs"),
    path("field/jobs/<int:pk>/", views.field_job, name="field-job"),
    path("field/offline/", views.field_offline, name="field-offline"),
    path("field/manifest.webmanifest", views.field_manifest, name="field-manifest"),
    path("field/sw.js", views.field_service_worker, name="field-sw"),
]
