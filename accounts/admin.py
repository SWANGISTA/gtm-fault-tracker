from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import User


@admin.register(User)
class StaffUserAdmin(UserAdmin):
    list_display = ("username", "first_name", "last_name", "email", "role", "is_active")
    list_filter = ("role", "is_active", "is_staff")
    fieldsets = UserAdmin.fieldsets + (("GTM", {"fields": ("role", "phone")}),)
    add_fieldsets = UserAdmin.add_fieldsets + (("GTM", {"fields": ("role", "phone")}),)
