from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import IntegrityError, OperationalError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from .feedback import completed_trip, save_feedback
from .feedback_forms import FeedbackForm
from .models import Itinerary


@login_required
def feedback_edit(request, pk):
    itinerary = get_object_or_404(Itinerary, pk=pk, user=request.user)
    if not completed_trip(itinerary):
        return HttpResponse("行程尚未完成或沒有有效站點", status=400)
    previous = itinerary.feedback_versions.order_by("-version").first()
    initial = {"version": previous.version if previous else 0}
    if previous:
        initial.update({"weather_match": previous.weather_match, "usefulness": previous.usefulness, "comment": previous.comment})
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
