"""SMS sending, behind one small interface so the provider can change later.

Set SMS_BACKEND in .env to the dotted path of a backend class. To add a South African
gateway (Clickatell, BulkSMS, Africa's Talking), write a subclass of BaseSMSBackend whose
send() calls the provider's API, and point SMS_BACKEND at it.
"""

import logging

from django.conf import settings
from django.utils.module_loading import import_string

logger = logging.getLogger("gtm.sms")


class BaseSMSBackend:
    def send(self, phone, text):
        """Send one SMS. Raise an exception if it could not be sent."""
        raise NotImplementedError


class ConsoleSMSBackend(BaseSMSBackend):
    """Prints messages instead of sending them (for development and demos)."""

    def send(self, phone, text):
        print(f"\n----- SMS to {phone} -----\n{text}\n--------------------------")


def get_sms_backend():
    """The configured backend, or None when SMS is switched off."""
    if not settings.SMS_BACKEND:
        return None
    return import_string(settings.SMS_BACKEND)()
