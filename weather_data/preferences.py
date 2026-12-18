"""可供偏好表單選擇的預設值，保留既有自由文字資料相容性。"""

from django import forms


PREFERENCE_CHOICES = {
    "rain_tolerance": (("normal", "一般"), ("carry", "願意攜帶雨具"), ("avoid", "希望避免攜帶雨具")),
    "sun_protection_priority": (("normal", "一般"), ("high", "希望加強防曬準備")),
    "air_quality_sensitivity": (("normal", "一般"), ("sensitive", "希望特別留意空品")),
    "thermal_preference": (("normal", "一般"), ("cold", "較怕冷"), ("hot", "較怕熱")),
}


class PreferenceOptionsForm(forms.Form):
    rain_tolerance = forms.ChoiceField(label="雨具偏好", choices=PREFERENCE_CHOICES["rain_tolerance"], initial="normal")
    sun_protection_priority = forms.ChoiceField(label="防曬偏好", choices=PREFERENCE_CHOICES["sun_protection_priority"], initial="normal")
    air_quality_sensitivity = forms.ChoiceField(label="空品關注", choices=PREFERENCE_CHOICES["air_quality_sensitivity"], initial="normal")
    thermal_preference = forms.ChoiceField(label="冷熱偏好", choices=PREFERENCE_CHOICES["thermal_preference"], initial="normal")
