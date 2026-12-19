from django import forms

from .geography import Township, townships_by_county
from .geography import GeographyError, validate_position
from pyproj.exceptions import ProjError
from shapely.errors import GEOSException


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
        county = self.data.get(self.add_prefix("county"), "") if self.is_bound else self.initial.get("county", "")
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


class SegmentForm(LocationChoiceForm):
    place_name = forms.CharField(label="地點名稱", max_length=200)
    start_time = forms.DateTimeField(label="開始時間（臺北時間）", widget=forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"), input_formats=["%Y-%m-%dT%H:%M"])
    end_time = forms.DateTimeField(label="結束時間（臺北時間）", widget=forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"), input_formats=["%Y-%m-%dT%H:%M"])
    activity_type = forms.CharField(label="活動", max_length=100)
    outdoor_exposure = forms.ChoiceField(label="戶外暴露", choices=[("", "請選擇"), ("outdoor", "戶外"), ("indoor", "室內"), ("mixed", "室內與戶外")])

    def __init__(self, *args, boundaries=None, **kwargs):
        self.boundaries = boundaries
        super().__init__(*args, **kwargs)

    def clean(self):
        data = super().clean()
        start, end = data.get("start_time"), data.get("end_time")
        if start and end and end <= start:
            self.add_error("end_time", "結束時間必須晚於開始時間")
        if data.get("latitude") is not None and data.get("longitude") is not None and data.get("accuracy") is not None and data.get("county") and data.get("township"):
            try:
                state = validate_position(self.boundaries or (), county=data["county"], township=data["township"], latitude=data["latitude"], longitude=data["longitude"], accuracy=data["accuracy"])
            except (GeographyError, ProjError, GEOSException):
                state = "unknown"
            if state != "valid":
                raise forms.ValidationError("目前位置與行政區不一致或定位範圍無法確認，請重新定位或改用行政區代表點")
        return data
