from django.urls import path
from django.contrib.auth import views as auth_views
from weather_data.feedback_views import feedback_edit, candidate_list, candidate_generate, candidate_action
from weather_data.guest_views import guest_conversation, saved_guest_detail

from weather_data.views import GuestAwareLoginView, location_options, register, preference_view, preference_deactivate, itinerary_list, itinerary_edit, itinerary_results, itinerary_draft, itinerary_explanation

urlpatterns = [
    path("", guest_conversation, name="guest-conversation"),
    path("saved-experiences/<int:pk>/", saved_guest_detail, name="saved-guest-detail"),
    path("locations/", location_options, name="location-options"),
    path("accounts/register/", register, name="register"),
    path("accounts/login/", GuestAwareLoginView.as_view(), name="login"),
    path("accounts/logout/", auth_views.LogoutView.as_view(next_page="login"), name="logout"),
    path("preferences/", preference_view, name="preferences"),
    path("preferences/deactivate/", preference_deactivate, name="preference-deactivate"),
    path("itineraries/", itinerary_list, name="itinerary-list"),
    path("itineraries/draft/", itinerary_draft, name="itinerary-draft"),
    path("itineraries/new/", itinerary_edit, name="itinerary-create"),
    path("itineraries/<int:pk>/edit/", itinerary_edit, name="itinerary-edit"),
    path("itineraries/<int:pk>/results/", itinerary_results, name="itinerary-results"),
    path("itineraries/<int:pk>/explanation/", itinerary_explanation, name="itinerary-explanation"),
    path("itineraries/<int:pk>/feedback/", feedback_edit, name="feedback-edit"),
    path("preference-candidates/", candidate_list, name="candidate-list"),
    path("preference-candidates/generate/", candidate_generate, name="candidate-generate"),
    path("preference-candidates/<int:pk>/", candidate_action, name="candidate-action"),
]
