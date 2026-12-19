from django import forms

class FeedbackForm(forms.Form):
    weather_match = forms.ChoiceField(label="天氣與預期符合程度", choices=[("", "請選擇"), ("match", "符合"), ("partial", "部分符合"), ("different", "不符合"), ("unknown", "無法判斷")])
    usefulness = forms.ChoiceField(label="建議實用性", choices=[("", "請選擇"), ("useful", "有幫助"), ("partial", "部分有幫助"), ("not_useful", "幫助不大"), ("unknown", "無法判斷")])
    comment = forms.CharField(label="其他意見（選填）", required=False, max_length=2000, widget=forms.Textarea)
    version = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
