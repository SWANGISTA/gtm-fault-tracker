from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import User


@admin.register(User)
class StaffUserAdmin(UserAdmin):
    list_display = ("username", "first_name", "last_name", "role", "department", "phone", "is_active")
    list_filter = ("role", "department", "is_active", "is_staff")
    search_fields = ("username", "first_name", "last_name", "email", "phone")
    list_select_related = ("department",)
    fieldsets = UserAdmin.fieldsets + (("GTM", {"fields": ("role", "department", "phone")}),)
    add_fieldsets = UserAdmin.add_fieldsets + (
        ("GTM", {"fields": ("first_name", "last_name", "email", "role", "department", "phone")}),
    )
