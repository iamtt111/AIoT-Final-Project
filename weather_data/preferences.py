"""可供偏好表單選擇的預設值，保留既有自由文字資料相容性。"""

from django import forms
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Max

from .models import CurrentPreference, PreferenceVersion


PREFERENCE_CHOICES = {
    "rain_tolerance": (("normal", "一般"), ("carry", "願意攜帶雨具"), ("avoid", "希望避免攜帶雨具"), ("umbrella", "偏好攜帶雨傘"), ("raincoat", "偏好攜帶雨衣")),
    "sun_protection_priority": (("normal", "一般"), ("high", "希望加強防曬準備"), ("sunscreen", "偏好準備防曬乳"), ("shade", "偏好準備帽子或遮陽傘"), ("combined", "希望準備多種防曬用品")),
    "air_quality_sensitivity": (("normal", "一般"), ("sensitive", "希望特別留意空品"), ("mask", "希望留意口罩準備"), ("indoor", "希望留意室內活動選擇")),
    "thermal_preference": (("normal", "一般"), ("cold", "較怕冷"), ("hot", "較怕熱"), ("very_cold", "明顯怕冷"), ("very_hot", "明顯怕熱"), ("variable", "對冷熱變化都較敏感")),
}


class PreferenceOptionsForm(forms.Form):
    rain_tolerance = forms.ChoiceField(label="雨具偏好", choices=PREFERENCE_CHOICES["rain_tolerance"], initial="normal")
    sun_protection_priority = forms.ChoiceField(label="防曬偏好", choices=PREFERENCE_CHOICES["sun_protection_priority"], initial="normal")
    air_quality_sensitivity = forms.ChoiceField(label="空品關注", choices=PREFERENCE_CHOICES["air_quality_sensitivity"], initial="normal")
    thermal_preference = forms.ChoiceField(label="冷熱偏好", choices=PREFERENCE_CHOICES["thermal_preference"], initial="normal")

    def __init__(self, *args, legacy_values=None, **kwargs):
        super().__init__(*args, **kwargs)
        for key, value in (legacy_values or {}).items():
            if key in self.fields and value and value not in dict(PREFERENCE_CHOICES[key]):
                self.fields[key].choices = list(self.fields[key].choices) + [(value, f"舊版偏好：{value}")]


@transaction.atomic
def save_current_preference(user, values, expected_version):
    # Serialize updates on databases with row locking; the unique version constraint
    # prevents simultaneous writers from silently overwriting one another on SQLite.
    get_user_model().objects.select_for_update().get(pk=user.pk)
    current = CurrentPreference.objects.filter(user=user).select_related("preference").first()
    actual = current.preference.version if current and current.preference else None
    if actual != expected_version:
        raise ValueError("偏好已在其他頁面變更，請重新載入後再試")
    latest = PreferenceVersion.objects.filter(user=user).aggregate(value=Max("version"))["value"] or 0
    preference = PreferenceVersion.objects.create(user=user, version=latest + 1, **values)
    CurrentPreference.objects.update_or_create(user=user, defaults={"preference": preference})
    return preference


@transaction.atomic
def deactivate_current_preference(user, expected_version):
    get_user_model().objects.select_for_update().get(pk=user.pk)
    current = CurrentPreference.objects.select_for_update().filter(user=user).select_related("preference").first()
    actual = current.preference.version if current and current.preference else None
    if actual != expected_version or actual is None:
        raise ValueError("偏好已在其他頁面變更，請重新載入後再試")
    current.preference = None
    current.save(update_fields=["preference"])
