from django.core.validators import FileExtensionValidator
from rest_framework import serializers

from accounts.models import User

from . import services
from .models import Category, Fault, FaultPhoto, FaultUpdate, Priority, Village, Ward

MAX_PHOTO_MB = 5
MAX_PHOTOS_PER_UPDATE = 5


def validate_photo_size(photo):
    if photo.size > MAX_PHOTO_MB * 1024 * 1024:
        raise serializers.ValidationError(f"Each photo must be {MAX_PHOTO_MB} MB or smaller.")


def photo_field(**kwargs):
    return serializers.ImageField(
        validators=[FileExtensionValidator(["jpg", "jpeg", "png", "webp"]), validate_photo_size],
        **kwargs,
    )


# ---------------------------------------------------------------------------
# Lookups
# ---------------------------------------------------------------------------


class CategoryLookupSerializer(serializers.ModelSerializer):
    department = serializers.CharField(source="department.name")

    class Meta:
        model = Category
        fields = ["id", "name", "department", "sla_hours", "default_priority"]


class WardLookupSerializer(serializers.ModelSerializer):
    label = serializers.CharField(source="__str__")

    class Meta:
        model = Ward
        fields = ["id", "number", "name", "label"]


class VillageLookupSerializer(serializers.ModelSerializer):
    class Meta:
        model = Village
        fields = ["id", "name", "ward"]


# ---------------------------------------------------------------------------
# Creating a fault (resident or agent)
# ---------------------------------------------------------------------------


class BaseFaultCreateSerializer(serializers.ModelSerializer):
    category = serializers.PrimaryKeyRelatedField(queryset=Category.objects.filter(is_active=True))
    photo = photo_field(required=False, write_only=True)

    class Meta:
        model = Fault
        fields = [
            "category", "ward", "village", "description", "address", "latitude", "longitude",
            "reporter_name", "reporter_phone", "reporter_email", "photo",
        ]

    def validate_reporter_phone(self, value):
        try:
            return services.normalize_phone(value)
        except services.RuleError as exc:
            raise serializers.ValidationError(str(exc))

    def validate(self, attrs):
        village = attrs.get("village")
        if village and village.ward_id != attrs["ward"].id:
            raise serializers.ValidationError({"village": f"{village} is not in {attrs['ward']}."})
        return attrs


class PublicFaultCreateSerializer(BaseFaultCreateSerializer):
    consent = serializers.BooleanField(
        write_only=True,
        help_text="The resident agrees that GTM may store their details to handle this fault (POPIA).",
    )

    class Meta(BaseFaultCreateSerializer.Meta):
        fields = BaseFaultCreateSerializer.Meta.fields + ["consent"]

    def validate_consent(self, value):
        if not value:
            raise serializers.ValidationError("Please agree to the privacy notice so we can contact you.")
        return value


class StaffFaultCreateSerializer(BaseFaultCreateSerializer):
    channel = serializers.ChoiceField(choices=Fault.Channel.choices, default=Fault.Channel.PHONE)
    priority = serializers.ChoiceField(choices=Priority.choices, required=False)

    class Meta(BaseFaultCreateSerializer.Meta):
        fields = BaseFaultCreateSerializer.Meta.fields + ["channel", "priority"]


# ---------------------------------------------------------------------------
# Resident tracking
# ---------------------------------------------------------------------------


class PublicTimelineSerializer(serializers.ModelSerializer):
    status_display = serializers.CharField(source="get_status_display")

    class Meta:
        model = FaultUpdate
        fields = ["status", "status_display", "created_at"]


class PublicFaultStatusSerializer(serializers.ModelSerializer):
    """What a resident sees: no staff names, internal comments or other residents' details."""

    category = serializers.CharField(source="category.name")
    ward = serializers.CharField(source="ward.__str__")
    village = serializers.CharField(source="village.name", default=None)
    status_display = serializers.CharField(source="get_status_display")
    can_confirm = serializers.SerializerMethodField()
    timeline = PublicTimelineSerializer(source="updates", many=True)

    class Meta:
        model = Fault
        fields = [
            "ref_no", "category", "ward", "village", "address", "status", "status_display",
            "logged_at", "resolved_at", "resolution_notes", "resident_confirmed", "can_confirm",
            "timeline",
        ]

    def get_can_confirm(self, obj):
        return obj.status == Fault.Status.RESOLVED and obj.resident_confirmed is None


class ResidentConfirmSerializer(serializers.Serializer):
    phone = serializers.CharField()
    fixed = serializers.BooleanField()
    comment = serializers.CharField(required=False, allow_blank=True, max_length=1000)


# ---------------------------------------------------------------------------
# Staff views of a fault
# ---------------------------------------------------------------------------


class StaffUserSerializer(serializers.ModelSerializer):
    name = serializers.CharField(source="__str__")
    department = serializers.CharField(source="department.name", default=None)

    class Meta:
        model = User
        fields = ["id", "username", "name", "role", "department"]


class FaultListSerializer(serializers.ModelSerializer):
    category = serializers.CharField(source="category.name")
    department = serializers.CharField(source="department.name")
    ward = serializers.IntegerField(source="ward.number")
    village = serializers.CharField(source="village.name", default=None)
    assigned_to = serializers.CharField(source="assigned_to.__str__", default=None)
    assigned_to_id = serializers.IntegerField(read_only=True)
    parent_ref_no = serializers.CharField(source="parent_fault.ref_no", default=None)
    is_overdue = serializers.BooleanField()

    class Meta:
        model = Fault
        fields = [
            "id", "ref_no", "category", "department", "ward", "village", "address", "status",
            "priority", "channel", "assigned_to", "assigned_to_id", "logged_at", "due_at",
            "resolved_at", "is_overdue", "parent_ref_no",
        ]


class PhotoSerializer(serializers.ModelSerializer):
    url = serializers.ImageField(source="file", read_only=True)

    class Meta:
        model = FaultPhoto
        fields = ["id", "kind", "url", "update", "created_at"]


class FaultUpdateSerializer(serializers.ModelSerializer):
    status_display = serializers.CharField(source="get_status_display")
    updated_by = serializers.CharField(source="updated_by.__str__", default=None)

    class Meta:
        model = FaultUpdate
        fields = ["id", "status", "status_display", "comment", "updated_by", "created_at"]


class FaultDetailSerializer(FaultListSerializer):
    updates = FaultUpdateSerializer(many=True)
    photos = PhotoSerializer(many=True)
    duplicates = serializers.SlugRelatedField(slug_field="ref_no", many=True, read_only=True)
    allowed_statuses = serializers.SerializerMethodField()

    class Meta(FaultListSerializer.Meta):
        fields = FaultListSerializer.Meta.fields + [
            "category_id", "ward_id", "village_id", "description", "latitude", "longitude",
            "reporter_name", "reporter_phone", "reporter_email", "resolution_notes",
            "resident_confirmed", "duplicates", "updates", "photos", "allowed_statuses",
        ]

    def get_allowed_statuses(self, obj):
        """Lets the frontend show only the buttons this user may press."""
        user = self.context["request"].user
        return sorted(services.allowed_moves(user, obj))


class FaultPatchSerializer(serializers.Serializer):
    priority = serializers.ChoiceField(choices=Priority.choices, required=False)
    assigned_to = serializers.PrimaryKeyRelatedField(queryset=User.objects.all(), required=False)
    status = serializers.ChoiceField(choices=Fault.Status.choices, required=False)
    comment = serializers.CharField(required=False, allow_blank=True, max_length=2000)


class TechnicianUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Fault.Status.choices, required=False)
    comment = serializers.CharField(required=False, allow_blank=True, max_length=2000)
    photos = serializers.ListField(child=photo_field(), required=False, max_length=MAX_PHOTOS_PER_UPDATE)
    photo_kind = serializers.ChoiceField(
        choices=[FaultPhoto.Kind.BEFORE, FaultPhoto.Kind.AFTER], default=FaultPhoto.Kind.AFTER
    )


class LinkDuplicateSerializer(serializers.Serializer):
    parent_ref_no = serializers.CharField(help_text="Reference number of the original fault.")

    def validate_parent_ref_no(self, value):
        try:
            return Fault.objects.get(ref_no__iexact=value.strip())
        except Fault.DoesNotExist:
            raise serializers.ValidationError(f"No fault with reference {value}.")
