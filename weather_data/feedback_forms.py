from django import forms

from .preferences import PREFERENCE_CHOICES


class FeedbackForm(forms.Form):
    weather_match = forms.ChoiceField(label="天氣與預期符合程度", choices=[("", "請選擇"), ("match", "符合"), ("partial", "部分符合"), ("different", "不符合"), ("unknown", "無法判斷")])
    usefulness = forms.ChoiceField(label="建議實用性", choices=[("", "請選擇"), ("useful", "有幫助"), ("partial", "部分有幫助"), ("not_useful", "幫助不大"), ("unknown", "無法判斷")])
    comment = forms.CharField(label="其他意見（選填）", required=False, max_length=2000, widget=forms.Textarea)
    version = forms.IntegerField(min_value=0, widget=forms.HiddenInput)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        labels = {"rain_tolerance": "雨具偏好方向", "sun_protection_priority": "防曬偏好方向", "air_quality_sensitivity": "空品關注方向", "thermal_preference": "冷熱偏好方向"}
        for key, options in PREFERENCE_CHOICES.items():
            self.fields[key] = forms.ChoiceField(label=labels[key], required=False, choices=[("", "不建議調整")] + list(options))
