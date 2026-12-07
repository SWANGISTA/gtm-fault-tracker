from django import forms
from django.core.validators import FileExtensionValidator

from accounts.models import User
from faults import services
from faults.models import Category, Fault, FaultPhoto, Priority, Village, Ward

MAX_PHOTO_MB = 5


def check_photo_size(photo):
    if photo and photo.size > MAX_PHOTO_MB * 1024 * 1024:
        raise forms.ValidationError(f"Each photo must be {MAX_PHOTO_MB} MB or smaller.")


PHOTO_VALIDATORS = [FileExtensionValidator(["jpg", "jpeg", "png", "webp"]), check_photo_size]


class CategoryChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return obj.name


def grouped_category_choices():
    """Categories grouped under their department, for <optgroup>."""
    groups = {}
    for cat in Category.objects.filter(is_active=True).select_related("department"):
        groups.setdefault(cat.department.name, []).append((cat.id, cat.name))
    return [("", "Choose what is wrong")] + list(groups.items())


class VillageSelect(forms.Select):
    """Adds data-ward to each option so the page can show only the chosen ward's villages."""

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(name, value, label, selected, index, subindex, attrs)
        if value and hasattr(value, "instance"):
            option["attrs"]["data-ward"] = value.instance.ward_id
        return option


class BaseFaultForm(forms.ModelForm):
    category = CategoryChoiceField(queryset=Category.objects.filter(is_active=True), label="What is the problem?")
    ward = forms.ModelChoiceField(queryset=Ward.objects.all(), empty_label="Choose your ward")
    village = forms.ModelChoiceField(
        queryset=Village.objects.select_related("ward"), required=False, widget=VillageSelect,
        empty_label="Choose your village or area", label="Village or area",
    )
    photo = forms.ImageField(required=False, validators=PHOTO_VALIDATORS,
                             widget=forms.ClearableFileInput(attrs={"accept": "image/*", "data-compress": "1"}))

    class Meta:
        model = Fault
        fields = ["category", "ward", "village", "description", "address", "latitude", "longitude",
                  "reporter_name", "reporter_phone", "reporter_email"]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 4, "placeholder": "What did you see, and since when?"}),
            "address": forms.TextInput(attrs={"placeholder": "Street, stand number or landmark"}),
            "latitude": forms.HiddenInput(),
            "longitude": forms.HiddenInput(),
            "reporter_phone": forms.TextInput(attrs={"type": "tel", "autocomplete": "tel",
                                                     "placeholder": "082 123 4567"}),
            "reporter_email": forms.EmailInput(attrs={"autocomplete": "email"}),
            "reporter_name": forms.TextInput(attrs={"autocomplete": "name"}),
        }
        labels = {
            "reporter_name": "Your name",
            "reporter_phone": "Your phone number",
            "reporter_email": "Email",
            "address": "Address or landmark",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].choices = grouped_category_choices()

    def clean_reporter_phone(self):
        try:
            return services.normalize_phone(self.cleaned_data["reporter_phone"])
        except services.RuleError as exc:
            raise forms.ValidationError(str(exc))

    def clean(self):
        cleaned = super().clean()
        village, ward = cleaned.get("village"), cleaned.get("ward")
        if village and ward and village.ward_id != ward.id:
            self.add_error("village", f"{village} is not in {ward}.")
        return cleaned

    def fault_data(self):
        """Field values for services.create_fault (a blank priority means the category default)."""
        return {f: self.cleaned_data[f] for f in self.Meta.fields}


class ResidentReportForm(BaseFaultForm):
    consent = forms.BooleanField(
        label="I agree that the municipality may store my name and phone number to handle this fault "
              "and contact me about it.",
        error_messages={"required": "Please agree so we can contact you about this fault."},
    )
    # Spam trap: hidden from people with CSS, but bots fill it in.
    website = forms.CharField(required=False, label="Leave this empty",
                              widget=forms.TextInput(attrs={"autocomplete": "off", "tabindex": "-1"}))

    def clean_website(self):
        if self.cleaned_data.get("website"):
            raise forms.ValidationError("Spam check failed.")
        return ""


class StaffFaultForm(BaseFaultForm):
    channel = forms.ChoiceField(choices=Fault.Channel.choices, initial=Fault.Channel.PHONE,
                                label="How was it reported?")
    priority = forms.ChoiceField(choices=[("", "Use the category default")] + list(Priority.choices),
                                 required=False)

    class Meta(BaseFaultForm.Meta):
        fields = BaseFaultForm.Meta.fields + ["channel", "priority"]
        labels = {**BaseFaultForm.Meta.labels, "reporter_name": "Caller's name",
                  "reporter_phone": "Caller's phone number"}


class TrackForm(forms.Form):
    ref_no = forms.CharField(label="Reference number", max_length=20,
                             widget=forms.TextInput(attrs={"placeholder": "GTM-2026-00123",
                                                           "autocapitalize": "characters"}))
    phone = forms.CharField(label="Phone number you reported with", max_length=20,
                            widget=forms.TextInput(attrs={"type": "tel", "autocomplete": "tel"}))

    def clean_ref_no(self):
        return self.cleaned_data["ref_no"].strip().upper()


class ConfirmForm(forms.Form):
    fixed = forms.TypedChoiceField(choices=[("yes", "Yes"), ("no", "No")], coerce=lambda v: v == "yes")
    comment = forms.CharField(required=False, max_length=1000,
                              widget=forms.Textarea(attrs={"rows": 2, "placeholder": "Anything we should know?"}))


# ---------------------------------------------------------------------------
# Control Centre and field actions
# ---------------------------------------------------------------------------


class AssignForm(forms.Form):
    technician = forms.ModelChoiceField(queryset=User.objects.none(), empty_label="Choose a technician")
    comment = forms.CharField(required=False, max_length=500)

    def __init__(self, *args, fault=None, **kwargs):
        super().__init__(*args, **kwargs)
        qs = User.objects.filter(role=User.Role.TECHNICIAN, is_active=True)
        if fault is not None:
            qs = qs.filter(department=fault.department)
        self.fields["technician"].queryset = qs.order_by("first_name", "last_name")


class PriorityForm(forms.Form):
    priority = forms.ChoiceField(choices=Priority.choices)


class StatusForm(forms.Form):
    status = forms.ChoiceField(choices=Fault.Status.choices)
    comment = forms.CharField(required=False, max_length=2000, widget=forms.Textarea(attrs={"rows": 2}))


class DuplicateForm(forms.Form):
    parent_ref_no = forms.CharField(label="Original fault's reference number", max_length=20)

    def clean_parent_ref_no(self):
        value = self.cleaned_data["parent_ref_no"].strip()
        try:
            return Fault.objects.get(ref_no__iexact=value)
        except Fault.DoesNotExist:
            raise forms.ValidationError(f"No fault with reference {value}.")


class MultiPhotoInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultiPhotoField(forms.ImageField):
    widget = MultiPhotoInput

    def clean(self, data, initial=None):
        files = data if isinstance(data, (list, tuple)) else ([data] if data else [])
        if len(files) > 5:
            raise forms.ValidationError("Add at most 5 photos at a time.")
        return [super(MultiPhotoField, self).clean(f, initial) for f in files]


class FieldUpdateForm(forms.Form):
    status = forms.ChoiceField(choices=[("", "Keep the current status")] + list(Fault.Status.choices),
                               required=False)
    comment = forms.CharField(required=False, max_length=2000,
                              widget=forms.Textarea(attrs={"rows": 3, "placeholder": "What did you find or do?"}))
    photos = MultiPhotoField(required=False, validators=PHOTO_VALIDATORS,
                             widget=MultiPhotoInput(attrs={"accept": "image/*", "capture": "environment",
                                                           "data-compress": "1"}))
    photo_kind = forms.ChoiceField(choices=[(FaultPhoto.Kind.BEFORE, "Before work"),
                                            (FaultPhoto.Kind.AFTER, "After work")],
                                   initial=FaultPhoto.Kind.AFTER, label="These photos are")
