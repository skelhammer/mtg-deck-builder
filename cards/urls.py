from django.urls import path

from . import views

app_name = "cards"

urlpatterns = [
    path("", views.search, name="search"),
    path("<uuid:oracle_id>/", views.detail, name="detail"),
    path("<uuid:oracle_id>/panel/", views.panel, name="panel"),
    path("img/<uuid:scryfall_id>/<str:size>/<int:face>.jpg", views.image, name="image"),
    path("autocomplete/", views.autocomplete, name="autocomplete"),
    path("banned/", views.banlist, name="banned"),
    path("settings/", views.data_settings, name="settings"),
    path("settings/sync/", views.start_sync, name="sync"),
    path("settings/sync/status/", views.sync_status, name="sync_status"),
]
