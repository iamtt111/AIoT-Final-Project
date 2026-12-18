from django.urls import path

from weather_data.views import location_options

urlpatterns = [path("locations/", location_options, name="location-options")]
