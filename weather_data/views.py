from pathlib import Path
from datetime import datetime, timedelta
import os
import math

from django import forms
from django.conf import settings
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.views import LoginView
from django.db import IntegrityError, OperationalError, transaction
from django.db.models import Prefetch
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from pyproj.exceptions import ProjError
from shapely.errors import GEOSException

from .forms import LocationChoiceForm, SegmentForm
from .decision_inputs import InputPolicy
from .decisions import decide_segment
from .forecast_service import refresh_forecasts
from .geography import GeographyError, load_boundaries, load_townships, townships_by_county, validate_position
from .models import CurrentPreference, Itinerary, ItinerarySegment, SavedGuestExperience
from .guest_views import save_pending_guest
from .official_sources import SourceError, fetch_configured_dataset, fetch_configured_latest_forecast, parse_aqi, parse_cwa_forecast
from .preferences import PreferenceOptionsForm, save_current_preference, deactivate_current_preference
from .recommendations import TEMPLATES, present, preference_note
from .stations import distance_km, stations_from_aqi, township_reference
from .language_drafts import parse_draft
from .language_explanations import explain_decisions
from .llm_client import LanguageServiceError

WEATHER_MAX_AGE = timedelta(hours=8)
AIR_FORECAST_MAX_AGE = timedelta(hours=14)
OBSERVATION_MAX_AGE = timedelta(hours=2)


def display_forecasts(segment, snapshots):
    """顯示完整涵蓋行程的最近預報，不把查閱資料提升為決策依據。"""
    fields = (("temperature", "氣溫", "°C"), ("precipitation_probability", "降雨機率", "%"),
              ("uv_index", "紫外線指數", ""), ("aqi", "空品區預報 AQI", ""))
    output = []
    for key, label, unit in fields:
        candidates = [s for s in snapshots if s.data_kind == "forecast"
                      and (s.source_name == "中央氣象署" if key != "aqi" else s.source_name == "環境部" and s.source_type == "aqf_p_01")
                      and s.valid_from <= segment.start_time < segment.end_time <= s.valid_until
                      and s.published_at <= timezone.now()
                      and isinstance(s.values.get(key), (int, float)) and not isinstance(s.values.get(key), bool)
                      and math.isfinite(s.values[key])]
        if candidates:
            selected = max(candidates, key=lambda s: (s.published_at, -(s.valid_until - s.valid_from).total_seconds(), s.pk))
            output.append({"label": label, "value": selected.values[key], "unit": unit, "snapshot": selected})
    return output


def station_preview(county, township, reference: tuple[float, float] | None = None):
    source = "目前位置" if reference is not None else "氣象署鄉鎮代表點"
    if reference is None:
        try:
            weather = parse_cwa_forecast(fetch_configured_dataset(f"cwa:{county}:short"))
            reference = township_reference(weather, county, township)
            if reference is None:
                return {"error": "氣象署未提供可確認的鄉鎮代表點，無法選擇測站"}
        except SourceError:
            return {"error": "無法取得氣象署鄉鎮代表點，請檢查憑證或稍後再試"}
    try:
        records = parse_aqi(fetch_configured_dataset("moenv_aqi"))
        stations = [s for s in stations_from_aqi(records) if s.station_id and s.name
                    and math.isfinite(s.latitude) and math.isfinite(s.longitude)
                    and -90 <= s.latitude <= 90 and -180 <= s.longitude <= 180]
        if not stations:
            return {"error": "環境部未提供可定位的測站資料"}
        station = min(stations, key=lambda s: (distance_km(*reference, s.latitude, s.longitude), s.station_id))
        return {"station": station, "distance": distance_km(*reference, station.latitude, station.longitude),
                "reference_source": source}
    except SourceError:
        return {"error": "無法取得環境部測站資料，請檢查憑證或稍後再試"}


def location_options(request):
    default_path = Path(settings.BASE_DIR) / "local_data" / "town-boundaries-1140318.zip"
    archive_path = Path(os.environ.get("TOWN_BOUNDARY_ARCHIVE", str(default_path)))
    try:
        townships = load_townships(archive_path)
    except GeographyError:
        return HttpResponse("行政區圖資不可用，請依 README 設定官方資料", status=503, content_type="text/plain; charset=utf-8")
    groups = townships_by_county(townships)
    form = LocationChoiceForm((request.POST if request.method == "POST" else request.GET) or None, townships=townships)
    result = None
    if form.is_bound and form.is_valid():
        if form.cleaned_data["latitude"] is not None:
            if request.method != "POST":
                result = {"error": "定位資料請使用頁面上的定位按鈕提交"}
            else:
                try:
                    data = form.cleaned_data
                    state = validate_position(load_boundaries(archive_path), county=data["county"], township=data["township"],
                                              latitude=data["latitude"], longitude=data["longitude"], accuracy=data["accuracy"])
                    result = station_preview(data["county"], data["township"], (data["latitude"], data["longitude"]))
                    if state == "mismatch":
                        result["warning"] = "目前位置與選擇的行政區不一致；以下僅為目前位置附近的測站資訊，不能作為所選行政區的已驗證資料"
                    elif state != "valid":
                        result["warning"] = "定位誤差範圍可能跨越行政區邊界，無法確認位置；以下僅為目前位置附近的測站資訊"
                except (GeographyError, ProjError, GEOSException):
                    result = station_preview(data["county"], data["township"], (data["latitude"], data["longitude"]))
                    result["warning"] = "無法驗證定位與行政區；以下僅為目前位置附近的測站資訊"
        else:
            result = station_preview(form.cleaned_data["county"], form.cleaned_data["township"])
    options = {county: [town.name for town in rows] for county, rows in groups.items()}
    return render(request, "weather_data/location_options.html", {"form": form, "options": options, "result": result})
def register(request):
    form = UserCreationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user)
        saved = save_pending_guest(request)
        if saved:
            return redirect("saved-guest-detail", pk=saved.pk)
        return redirect("itinerary-list")
    return render(request, "weather_data/register.html", {"form": form})


class GuestAwareLoginView(LoginView):
    template_name = "weather_data/login.html"

    def form_valid(self, form):
        response = super().form_valid(form)
        saved = save_pending_guest(self.request)
        return redirect("saved-guest-detail", pk=saved.pk) if saved else response


@login_required
def preference_view(request):
    current = CurrentPreference.objects.filter(user=request.user).select_related("preference").first()
    preference = current.preference if current else None
    initial = {field: getattr(preference, field) for field in PreferenceOptionsForm.base_fields} if preference else None
    form = PreferenceOptionsForm(request.POST or None, initial=initial, legacy_values=initial)
    error = None
    if request.method == "POST" and form.is_valid():
        try:
            raw_version = request.POST.get("version", "")
            expected = int(raw_version) if raw_version else None
            save_current_preference(request.user, form.cleaned_data, expected)
            return redirect("preferences")
        except (ValueError, IntegrityError, OperationalError):
            error = "偏好已變更或暫時無法儲存，請重新載入後再試"
    return render(request, "weather_data/preferences.html", {"form": form, "preference": preference, "error": error})


@login_required
@require_POST
def preference_deactivate(request):
    try:
        deactivate_current_preference(request.user, int(request.POST.get("version", "")))
    except (ValueError, IntegrityError, OperationalError):
        return HttpResponse("偏好已變更或暫時無法停用，請重新載入後再試", status=409)
    return redirect("preferences")


@login_required
def itinerary_list(request):
    current_segments = ItinerarySegment.objects.filter(is_current=True).order_by("id")
    itineraries = Itinerary.objects.filter(user=request.user).prefetch_related(
        Prefetch("segments", queryset=current_segments, to_attr="current_segments")
    ).order_by("id")
    saved_experiences = SavedGuestExperience.objects.filter(user=request.user).order_by("-created_at")
    return render(request, "weather_data/itinerary_list.html", {"itineraries": itineraries, "saved_experiences": saved_experiences})


@login_required
def itinerary_draft(request):
    text = request.POST.get("text", "") if request.method == "POST" else ""
    error = None
    if request.method == "POST":
        try:
            request.session["itinerary_draft"] = parse_draft(text)
            request.session["itinerary_draft_text"] = text
            return redirect("itinerary-create")
        except LanguageServiceError as exc:
            error = str(exc)
    return render(request, "weather_data/itinerary_draft.html", {"text": text, "error": error})


@login_required
def itinerary_edit(request, pk=None):
    itinerary = get_object_or_404(Itinerary, pk=pk, user=request.user) if pk is not None else None
    archive = Path(os.environ.get("TOWN_BOUNDARY_ARCHIVE", str(Path(settings.BASE_DIR) / "local_data" / "town-boundaries-1140318.zip")))
    try:
        townships = load_townships(archive)
        boundaries = load_boundaries(archive)
    except GeographyError:
        return HttpResponse("行政區圖資不可用，請依 README 設定官方資料", status=503)
    initial = []
    if itinerary is None:
        initial = request.session.get("itinerary_draft", [])
    if itinerary:
        for segment in itinerary.segments.filter(is_current=True).order_by("id"):
            initial.append({field: getattr(segment, field) for field in ("place_name", "county", "township", "latitude", "longitude", "start_time", "end_time", "activity_type", "outdoor_exposure")} | {"accuracy": segment.position_accuracy_m})
    formset_class = forms.formset_factory(SegmentForm, extra=1, can_delete=True, min_num=1, validate_min=True, max_num=20, validate_max=True)
    formset = formset_class(request.POST if request.method == "POST" else None, initial=initial, form_kwargs={"townships": townships, "boundaries": boundaries})
    name = request.POST.get("name", "").strip() if request.method == "POST" else (itinerary.name if itinerary else "")
    name_error = request.method == "POST" and (not name or len(name) > 200)
    if request.method == "POST" and formset.is_valid() and not name_error:
        with transaction.atomic():
            if itinerary is None:
                itinerary = Itinerary.objects.create(user=request.user, name=name)
            else:
                itinerary.name = name
                itinerary.save(update_fields=["name"])
                itinerary.segments.filter(is_current=True).update(is_current=False)
            for form in formset:
                data = form.cleaned_data
                if not data or data.get("DELETE"):
                    continue
                ItinerarySegment.objects.create(itinerary=itinerary, **{field: data[field] for field in ("place_name", "county", "township", "latitude", "longitude", "start_time", "end_time", "activity_type", "outdoor_exposure")}, position_accuracy_m=data["accuracy"])
        request.session.pop("itinerary_draft", None)
        request.session.pop("itinerary_draft_text", None)
        return redirect("itinerary-results", pk=itinerary.pk)
    options = {county: [town.name for town in rows] for county, rows in townships_by_county(townships).items()}
    return render(request, "weather_data/itinerary_form.html", {"formset": formset, "name": name, "name_error": name_error, "options": options, "draft_review": itinerary is None and bool(request.session.get("itinerary_draft")), "draft_text": request.session.get("itinerary_draft_text", "") if itinerary is None else ""})


@login_required
def itinerary_results(request, pk):
    itinerary = get_object_or_404(Itinerary, pk=pk, user=request.user)
    current = CurrentPreference.objects.filter(user=request.user).select_related("preference").first()
    if request.method == "POST":
        if not current or not current.preference:
            return redirect("preferences")
        preference_id = current.preference_id
        archive = Path(os.environ.get("TOWN_BOUNDARY_ARCHIVE", str(Path(settings.BASE_DIR) / "local_data" / "town-boundaries-1140318.zip")))
        try:
            townships = load_townships(archive)
            boundaries = load_boundaries(archive)
        except GeographyError:
            return HttpResponse("行政區圖資不可用，請依 README 設定官方資料", status=503)
        for segment in itinerary.segments.filter(is_current=True).order_by("id"):
            source = f"cwa:{segment.county}:short"
            week_source = f"cwa:{segment.county}:week"
            result = refresh_forecasts(segment, get_weather=lambda: parse_cwa_forecast(fetch_configured_dataset(source)),
                get_air=fetch_configured_latest_forecast,
                get_observations=lambda: parse_aqi(fetch_configured_dataset("moenv_aqi")),
                get_weather_week=lambda: parse_cwa_forecast(fetch_configured_dataset(week_source)),
                townships=townships, weather_max_age=WEATHER_MAX_AGE, air_max_age=AIR_FORECAST_MAX_AGE, weather_source=source,
                observation_max_age=OBSERVATION_MAX_AGE,
                boundaries=boundaries, position_accuracy_m=segment.position_accuracy_m, include_unverified=True)
            with transaction.atomic():
                current = CurrentPreference.objects.select_for_update().filter(user=request.user).select_related("preference").first()
                if not current or current.preference_id != preference_id:
                    return HttpResponse("偏好已變更，請重新查詢", status=409)
                if not ItinerarySegment.objects.filter(pk=segment.pk, itinerary__user=request.user, is_current=True).exists():
                    return HttpResponse("行程已變更，請重新查詢", status=409)
                policy = InputPolicy(max_age=None, max_age_by_source={source: WEATHER_MAX_AGE, week_source: WEATHER_MAX_AGE, "aqf_p_01": AIR_FORECAST_MAX_AGE, "aqx_p_432": OBSERVATION_MAX_AGE})
                decisions = decide_segment(segment, current.preference, result.snapshots, at=timezone.now(), policy=policy)
                for decision in decisions:
                    decision.limitations.extend(result.limitations)
                    decision.evidence["limitations"] = decision.limitations
                    decision.save(update_fields=["limitations", "evidence"])
        return redirect("itinerary-results", pk=pk)
    segments = []
    all_decisions = []
    history = request.GET.get("history") == "1"
    segment_query = itinerary.segments.all() if history else itinerary.segments.filter(is_current=True)
    for segment in segment_query.order_by("id"):
        decisions = list(segment.decisions.order_by("-id") if history else segment.decisions.order_by("-id")[:4])
        for decision in decisions:
            decision.display_text = TEMPLATES.get(decision.evidence.get("result", {}).get("code"), "")
            decision.preference_note = preference_note(decision.evidence)
        all_decisions.extend(decisions)
        observations = segment.raw_observations.order_by("-published_at", "-id")
        snapshots = list(segment.snapshots.order_by("-published_at", "-fetched_at", "-id"))
        if not history:
            newest: dict[str, tuple[datetime, datetime]] = {}
            for snapshot in snapshots:
                newest.setdefault(snapshot.source_type, (snapshot.published_at, snapshot.fetched_at))
            snapshots = [snapshot for snapshot in snapshots if (snapshot.published_at, snapshot.fetched_at) == newest[snapshot.source_type]]
        segments.append({"segment": segment, "decisions": decisions, "snapshots": snapshots,
                         "forecast_values": display_forecasts(segment, snapshots),
                         "observations": observations if history else observations[:1]})
    summary = present(all_decisions)
    return render(request, "weather_data/itinerary_results.html", {"itinerary": itinerary, "segments": segments, "summary": summary, "preference": current.preference if current else None, "history": history})


@login_required
@require_POST
def itinerary_explanation(request, pk):
    itinerary = get_object_or_404(Itinerary, pk=pk, user=request.user)
    decisions = []
    history = request.POST.get("history") == "1"
    segments = list((itinerary.segments.all() if history else itinerary.segments.filter(is_current=True)).order_by("id"))
    for segment in segments:
        decisions.extend(segment.decisions.order_by("-id") if history else segment.decisions.order_by("-id")[:4])
    is_summary = request.POST.get("action") == "summary"
    question = "摘要所有站點的所有面向" if is_summary else request.POST.get("question", "")
    error = None
    result = None
    revision = max((decision.pk for decision in decisions), default=0)
    history_key = f"explanation_history_{itinerary.pk}_{int(history)}_{revision}"
    chat_history = request.session.get(history_key, [])
    try:
        result = explain_decisions(decisions, question, summary=is_summary, history=chat_history)
        request.session[history_key] = (chat_history + [{"question": question, "answer": result["narrative"]}])[-4:]
    except LanguageServiceError as exc:
        error = str(exc)
    original = present(decisions)
    return render(request, "weather_data/itinerary_explanation.html", {"itinerary": itinerary, "result": result, "original": original, "error": error, "history": history, "chat_history": request.session.get(history_key, [])})

