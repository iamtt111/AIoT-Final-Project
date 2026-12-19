from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import IntegrityError, OperationalError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .feedback import completed_trip, generate_candidates, resolve_candidate, save_feedback
from .feedback_forms import FeedbackForm
from .models import CurrentPreference, FeedbackVersion, Itinerary, PreferenceCandidate
from .preferences import PREFERENCE_CHOICES, PreferenceOptionsForm


@login_required
def feedback_edit(request, pk):
    itinerary = get_object_or_404(Itinerary, pk=pk, user=request.user)
    if not completed_trip(itinerary):
        return HttpResponse("行程尚未完成或沒有有效站點", status=400)
    previous = itinerary.feedback_versions.order_by("-version").first()
    initial = {"version": previous.version if previous else 0}
    if previous:
        initial.update({"weather_match": previous.weather_match, "usefulness": previous.usefulness, "comment": previous.comment, **previous.directions})
    form = FeedbackForm(request.POST if request.method == "POST" else None, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            save_feedback(request.user, itinerary, form.cleaned_data, form.cleaned_data["version"])
            return redirect("feedback-edit", pk=pk)
        except ValidationError as error:
            form.add_error(None, error)
        except (IntegrityError, OperationalError):
            form.add_error(None, "回饋儲存衝突，請重新載入後再試")
    return render(request, "weather_data/feedback_form.html", {"itinerary": itinerary, "form": form, "previous": previous})


@login_required
def candidate_list(request):
    current = CurrentPreference.objects.filter(user=request.user).first()
    candidates = list(PreferenceCandidate.objects.filter(user=request.user).order_by("-created_at", "-id"))
    for candidate in candidates:
        candidate.is_stale = candidate.status == "pending" and (not current or current.preference_id != candidate.base_preference_id)
        candidate.value_label = dict(PREFERENCE_CHOICES.get(candidate.preference_key, ())).get(candidate.proposed_value, candidate.proposed_value)
        preference_field = PreferenceOptionsForm.base_fields.get(candidate.preference_key)
        candidate.preference_label = preference_field.label if preference_field else "偏好"
        candidate.legacy_fields = [(key, getattr(candidate.base_preference, key)) for key, choices in PREFERENCE_CHOICES.items()
                                   if getattr(candidate.base_preference, key) not in dict(choices)]
        ids = [item.get("id") for item in candidate.evidence]
        candidate.feedback_items = FeedbackVersion.objects.filter(pk__in=ids, itinerary__user=request.user).select_related("itinerary").order_by("id")
    return render(request, "weather_data/candidates.html", {"candidates": candidates})


@login_required
@require_POST
def candidate_generate(request):
    try:
        generate_candidates(request.user)
    except (ValidationError, IntegrityError, OperationalError):
        return HttpResponse("候選暫時無法評估，請稍後重試", status=409)
    return redirect("candidate-list")


@login_required
@require_POST
def candidate_action(request, pk):
    get_object_or_404(PreferenceCandidate, pk=pk, user=request.user)
    try:
        resolve_candidate(request.user, pk, request.POST.get("action", ""))
    except (ValidationError, IntegrityError, OperationalError):
        return HttpResponse("候選已處理或資料已變更，請重新載入", status=409)
    return redirect("candidate-list")
