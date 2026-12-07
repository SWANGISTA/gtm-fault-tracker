from rest_framework.permissions import BasePermission

from . import services


class IsControlCentre(BasePermission):
    """Agents, supervisors and admins."""

    message = "Only Control Centre staff (agents and supervisors) can do this."

    def has_permission(self, request, view):
        return services.is_control_centre(request.user)


class IsSupervisor(BasePermission):
    message = "Only supervisors can do this."

    def has_permission(self, request, view):
        return services.is_supervisor(request.user)


class IsTechnician(BasePermission):
    message = "Only technicians can do this."

    def has_permission(self, request, view):
        return services.is_technician(request.user)


class IsStaff(BasePermission):
    """Any user with a GTM role."""

    message = "Only GTM staff can do this."

    def has_permission(self, request, view):
        return services.role_of(request.user) is not None
