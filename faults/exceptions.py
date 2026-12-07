from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler

from .services import NotAllowed, RuleError


def api_exception_handler(exc, context):
    """Turn service-layer rule errors into clean API responses."""
    if isinstance(exc, RuleError):
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    if isinstance(exc, NotAllowed):
        return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
    return exception_handler(exc, context)
