from django.urls import path
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from . import views

urlpatterns = [
    # Public (no login)
    path("public/faults", views.PublicReportView.as_view(), name="public-report"),
    path("public/faults/<str:ref_no>", views.PublicTrackView.as_view(), name="public-track"),
    path("public/faults/<str:ref_no>/confirm", views.PublicConfirmView.as_view(), name="public-confirm"),
    path("lookups", views.LookupsView.as_view(), name="lookups"),
    # Login
    path("auth/token", TokenObtainPairView.as_view(), name="token"),
    path("auth/token/refresh", TokenRefreshView.as_view(), name="token-refresh"),
    path("auth/me", views.MeView.as_view(), name="me"),
    # Staff
    path("faults", views.FaultListCreateView.as_view(), name="fault-list"),
    path("faults/<int:pk>", views.FaultDetailView.as_view(), name="fault-detail"),
    path("faults/<int:pk>/link-duplicate", views.LinkDuplicateView.as_view(), name="fault-link-duplicate"),
    path("faults/<int:pk>/updates", views.FaultUpdateCreateView.as_view(), name="fault-updates"),
    path("my-jobs", views.MyJobsView.as_view(), name="my-jobs"),
    path("technicians", views.TechnicianListView.as_view(), name="technicians"),
    path("reports/summary", views.SummaryReportView.as_view(), name="report-summary"),
]
