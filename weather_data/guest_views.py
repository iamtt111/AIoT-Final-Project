"""訪客暫存的對話草稿，不建立共用帳號或永久行程。"""

import os
from pathlib import Path
from uuid import uuid4
from datetime import datetime, timedelta
import re

from django import forms
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods
from django.utils import timezone

from .language_drafts import apply_explicit_geography, parse_draft, suggest_missing_districts
from .llm_client import LanguageServiceError
from .forms import LocationChoiceForm
from .geography import GeographyError, load_townships, townships_by_county
from .guest_weather import guest_forecasts
from .guest_advice import answer_guest
from .models import AdviceFeedback, SavedGuestExperience
from .preferences import PreferenceOptionsForm

SESSION_KEY = "guest_conversation_v1"
MAX_TEXT_BYTES = 8000
SESSION_SECONDS = 3600
FEEDBACK_HINTS = {"helpful": "先前的提醒有幫助，繼續保持清楚實用",
                  "shorter": "使用者希望提醒更精簡",
                  "clearer": "使用者希望提醒更清楚易懂",
                  "accuracy": "使用者希望更審慎核對數據及限制"}


def recent_advice_feedback(user):
    if not user.is_authenticated:
        return []
    ratings = AdviceFeedback.objects.filter(user=user).order_by("-updated_at").values_list("rating", flat=True)[:3]
    return [FEEDBACK_HINTS[rating] for rating in ratings if rating in FEEDBACK_HINTS]


def save_pending_guest(request):
    state = request.session.get(SESSION_KEY, {})
    if not state.get("pending_save") or not state.get("results") or not state.get("save_token"):
        return None
    with transaction.atomic():
        saved, _ = SavedGuestExperience.objects.get_or_create(
            token=state["save_token"], user=request.user,
            defaults={"payload": {key: state.get(key) for key in ("turns", "confirmed", "preference", "results", "advice", "chat")}},
        )
    request.session.pop(SESSION_KEY, None)
    return saved


@login_required
@require_http_methods(["GET", "POST"])
def saved_guest_detail(request, pk):
    saved = get_object_or_404(SavedGuestExperience, pk=pk, user=request.user)
    try:
        stops = saved.payload.get("confirmed") or []
        ended = bool(stops) and all(datetime.fromisoformat(stop["end_time"]).utcoffset() is not None and datetime.fromisoformat(stop["end_time"]) <= timezone.now() for stop in stops)
    except (TypeError, ValueError, KeyError):
        ended = False
    if request.method == "POST":
        if not ended:
            return HttpResponse("行程尚未結束，無法提供行後回饋", status=400)
        feedback = request.POST.get("feedback", "").strip()
        if not feedback or len(feedback) > 2000:
            return render(request, "weather_data/saved_guest_detail.html", {"saved": saved, "ended": ended, "feedback_error": "請輸入不超過 2000 字的回饋"}, status=400)
        saved.feedback = feedback
        saved.save(update_fields=["feedback"])
        return redirect("saved-guest-detail", pk=saved.pk)
    return render(request, "weather_data/saved_guest_detail.html", {"saved": saved, "ended": ended})


class GuestStopForm(LocationChoiceForm):
    place_name = forms.CharField(label="地點名稱（選填）", max_length=200, required=False)
    start_time = forms.DateTimeField(label="開始時間（臺北時間）", widget=forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"), input_formats=["%Y-%m-%dT%H:%M"])
    end_time = forms.DateTimeField(label="結束時間（臺北時間）", required=False, widget=forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"), input_formats=["%Y-%m-%dT%H:%M"])

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("start_time") and not cleaned.get("end_time") and "end_time" not in self.errors:
            cleaned["end_time"] = cleaned["start_time"] + timedelta(hours=1)
        if cleaned.get("start_time") and cleaned.get("end_time") and cleaned["end_time"] <= cleaned["start_time"]:
            self.add_error("end_time", "結束時間必須晚於開始時間")
        return cleaned


def draft_formset(request, state, *, bound=False):
    archive = Path(os.environ.get("TOWN_BOUNDARY_ARCHIVE", str(settings.BASE_DIR / "local_data" / "town-boundaries-1140318.zip")))
    townships = load_townships(archive)
    factory = forms.formset_factory(GuestStopForm, extra=0, min_num=1, validate_min=True, max_num=20, validate_max=True)
    initial = []
    for row in state.get("draft", []):
        item = dict(row)
        if item.get("start_time") and not item.get("end_time"):
            try:
                start = datetime.fromisoformat(item["start_time"])
                item["end_time"] = (start + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M")
            except (ValueError, TypeError, OverflowError):
                pass
        initial.append(item)
    formset = factory(request.POST if bound else None, initial=initial, form_kwargs={"townships": townships})
    formset.township_options = {county: [town.name for town in rows] for county, rows in townships_by_county(townships).items()}
    formset.ready = bool(initial) and all(all(item.get(key) for key in ("county", "township", "start_time", "end_time")) for item in initial)
    return formset


@require_http_methods(["GET", "POST"])
def guest_conversation(request):
    state = request.session.get(SESSION_KEY, {"turns": [], "draft": []})
    error = ""
    if request.method == "POST":
        if request.POST.get("action") == "restart":
            request.session.pop(SESSION_KEY, None)
            return redirect("guest-conversation")
        if request.POST.get("action") == "advice-feedback":
            if not request.user.is_authenticated:
                return HttpResponse("請先登入", status=403)
            rating = request.POST.get("rating", "")
            if not state.get("results") or not state.get("save_token") or rating not in FEEDBACK_HINTS:
                return HttpResponse("無法儲存回饋", status=400)
            AdviceFeedback.objects.update_or_create(user=request.user, result_token=state["save_token"], defaults={"rating": rating})
            state["advice_feedback"] = rating
            request.session[SESSION_KEY] = state
            return redirect("guest-conversation")
        if request.POST.get("action") == "manual":
            request.session[SESSION_KEY] = {"turns": [], "draft": [{"place_name": "", "county": "", "township": "", "start_time": "", "end_time": ""}]}
            if not request.user.is_authenticated:
                request.session.set_expiry(SESSION_SECONDS)
            return redirect("guest-conversation")
        if request.POST.get("action") == "save":
            if not state.get("results") or not state.get("save_token"):
                return redirect("guest-conversation")
            state["pending_save"] = True
            request.session[SESSION_KEY] = state
            if request.user.is_authenticated:
                saved = save_pending_guest(request)
                return redirect("saved-guest-detail", pk=saved.pk)
            return redirect("register")
        if request.POST.get("action") == "confirm":
            if not state.get("draft"):
                return redirect("guest-conversation")
            try:
                formset = draft_formset(request, state, bound=True)
            except GeographyError:
                return render(request, "weather_data/guest_conversation.html", {"state": state, "error": "行政區資料不可用"}, status=503)
            if formset.is_valid():
                state["confirmed"] = [{"place_name": row["place_name"], "county": row["county"], "township": row["township"],
                                       "start_time": row["start_time"].isoformat(), "end_time": row["end_time"].isoformat(),
                                       "display_start": timezone.localtime(row["start_time"]).strftime("%Y/%m/%d %H:%M"),
                                       "display_end": timezone.localtime(row["end_time"]).strftime("%Y/%m/%d %H:%M")}
                                      for row in formset.cleaned_data]
                request.session[SESSION_KEY] = state
                return redirect("guest-conversation")
            return render(request, "weather_data/guest_conversation.html", {"state": state, "formset": formset})
        if request.POST.get("action") in {"fetch", "skip-preferences"}:
            if not state.get("confirmed"):
                return redirect("guest-conversation")
            preference = request.POST.get("preference", "").strip()
            if request.POST.get("action") == "skip-preferences":
                preference = ""
            elif any(key in request.POST for key in PreferenceOptionsForm.base_fields):
                pref_form = PreferenceOptionsForm(request.POST)
                if not pref_form.is_valid():
                    return render(request, "weather_data/guest_conversation.html", {"state": state, "preferences": pref_form, "error": "請確認偏好選項"}, status=400)
                preference = "；".join(f"{field.label}：{dict(field.choices)[pref_form.cleaned_data[name]]}" for name, field in pref_form.fields.items())
            if len(preference) > 500:
                return render(request, "weather_data/guest_conversation.html", {"state": state, "error": "本次偏好請勿超過 500 字"}, status=400)
            try:
                archive = Path(os.environ.get("TOWN_BOUNDARY_ARCHIVE", str(settings.BASE_DIR / "local_data" / "town-boundaries-1140318.zip")))
                state["results"] = guest_forecasts(state["confirmed"], load_townships(archive))
            except GeographyError:
                return render(request, "weather_data/guest_conversation.html", {"state": state, "error": "行政區資料不可用"}, status=503)
            state["preference"] = preference
            state.pop("chat", None)
            state.pop("advice", None)
            state.pop("advice_error", None)
            state.pop("advice_feedback", None)
            try:
                state["advice"] = answer_guest(state["results"], preference, "請用親切的繁體中文，依各站預報和使用者偏好，簡短整理適合的出門準備，例如外套或雨具；以短段落與重點條列呈現，資料不足時請說明", [], feedback_hints=recent_advice_feedback(request.user))
            except LanguageServiceError as exc:
                state["advice_error"] = str(exc)
            state["save_token"] = str(uuid4())
            state.pop("pending_save", None)
            request.session[SESSION_KEY] = state
            return redirect("guest-conversation")
        if request.POST.get("action") == "ask":
            if not state.get("results"):
                return redirect("guest-conversation")
            question = request.POST.get("question", "").strip()
            try:
                response = answer_guest(state["results"], state.get("preference", ""), question, state.get("chat", []), feedback_hints=recent_advice_feedback(request.user))
                state["chat"] = [*state.get("chat", []), {"question": question, "answer": response["answer"]}][-4:]
                request.session[SESSION_KEY] = state
                return redirect("guest-conversation")
            except LanguageServiceError as exc:
                return render(request, "weather_data/guest_conversation.html", {"state": state, "error": str(exc), "question": question})
        text = request.POST.get("text", "").strip()
        turns = state.get("turns", [])
        combined = "\n".join([*turns, text])
        if not text or len(combined.encode("utf-8")) > MAX_TEXT_BYTES:
            error = "請輸入行程描述，對話內容合計不可超過限制"
        else:
            try:
                draft = parse_draft(combined, suggest_locations=True)
                try:
                    archive = Path(os.environ.get("TOWN_BOUNDARY_ARCHIVE", str(settings.BASE_DIR / "local_data" / "town-boundaries-1140318.zip")))
                    townships = load_townships(archive)
                    valid = {(town.county, town.name) for town in townships}
                    counties = {town.county for town in townships}
                    for row in draft:
                        row["county"] = row.get("county", "").replace("台", "臺")
                        row["township"] = row.get("township", "").replace("台", "臺")
                        if row["county"] not in counties:
                            row["county"] = ""
                            row["township"] = ""
                        elif (row["county"], row["township"]) not in valid:
                            row["township"] = ""
                    apply_explicit_geography(draft, townships, combined)
                    try:
                        suggest_missing_districts(draft, townships)
                    except LanguageServiceError:
                        pass
                except GeographyError:
                    for row in draft:
                        row["county"], row["township"] = "", ""
                relative_days = re.findall(r"(?<!大)後天|明天|今天", combined)
                if relative_days and len(set(relative_days)) == 1 and not re.search(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}", combined):
                    offset = {"今天": 0, "明天": 1, "後天": 2}[relative_days[0]]
                    for row in draft:
                        row["date_hint"] = (timezone.localdate() + timedelta(days=offset)).isoformat()
                state = {"turns": [*turns, text], "draft": draft}
                request.session[SESSION_KEY] = state
                if not request.user.is_authenticated:
                    request.session.set_expiry(SESSION_SECONDS)
                return redirect("guest-conversation")
            except LanguageServiceError as exc:
                error = str(exc)
        return render(request, "weather_data/guest_conversation.html", {"state": state, "error": error, "text": text})
    formset = None
    if state.get("draft") and not state.get("confirmed"):
        try:
            formset = draft_formset(request, state)
        except GeographyError:
            error = "行政區資料不可用，暫時無法確認行程"
    return render(request, "weather_data/guest_conversation.html", {"state": state, "formset": formset, "error": error, "preferences": PreferenceOptionsForm()})
