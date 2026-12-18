from django import forms

from .geography import Township, townships_by_county


class LocationChoiceForm(forms.Form):
    county = forms.ChoiceField(label="縣市")
    township = forms.ChoiceField(label="區／鄉鎮")
    latitude = forms.FloatField(required=False, min_value=-90, max_value=90, widget=forms.HiddenInput)
    longitude = forms.FloatField(required=False, min_value=-180, max_value=180, widget=forms.HiddenInput)
    accuracy = forms.FloatField(required=False, min_value=0.01, widget=forms.HiddenInput)

    def __init__(self, *args, townships: tuple[Township, ...], **kwargs):
        super().__init__(*args, **kwargs)
        groups = townships_by_county(townships)
        self.fields["county"].choices = [("", "請選擇縣市")] + [(name, name) for name in groups]
        county = self.data.get("county", "") if self.is_bound else self.initial.get("county", "")
        self.fields["township"].choices = [("", "請選擇區／鄉鎮")] + [
            (item.name, item.name) for item in groups.get(county, ())
        ]

    def clean(self):
        cleaned = super().clean()
        latitude, longitude = cleaned.get("latitude"), cleaned.get("longitude")
        if (latitude is None) != (longitude is None):
            raise forms.ValidationError("緯度與經度必須同時填寫")
        if latitude is not None and cleaned.get("accuracy") is None:
            raise forms.ValidationError("定位精度不可用，無法確認行政區")
        return cleaned
