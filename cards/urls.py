from django.urls import path

from . import set_views, views

app_name = "cards"

urlpatterns = [
    path("", views.search, name="search"),
    path("<uuid:oracle_id>/", views.detail, name="detail"),
    path("<uuid:oracle_id>/panel/", views.panel, name="panel"),
    path("<uuid:oracle_id>/versions/", views.versions, name="versions"),
    path("img/<uuid:scryfall_id>/<str:size>/<int:face>.jpg", views.image, name="image"),
    path("img/token/<uuid:scryfall_id>/<str:size>.jpg", views.token_image, name="token_image"),
    path("autocomplete/", views.autocomplete, name="autocomplete"),
    path("banned/", views.banlist, name="banned"),
    path("saved/", views.search_save, name="search_save"),
    path("saved/<int:pk>/forget/", views.search_forget, name="search_forget"),
    path("sets/", set_views.set_list, name="sets"),
    path("sets/<str:code>/", set_views.set_detail, name="set"),
    path("sets/<str:code>/icon.svg", set_views.set_icon, name="set_icon"),
    path("sets/<str:code>/missing/", set_views.set_missing_to_wishlist, name="set_missing"),
    path("settings/", views.data_settings, name="settings"),
    path("settings/sync/", views.start_sync, name="sync"),
    path("settings/sync/status/", views.sync_status, name="sync_status"),
]
