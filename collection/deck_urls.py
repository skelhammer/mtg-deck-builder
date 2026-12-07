from django.urls import path

from . import deck_views as views

app_name = "decks"

urlpatterns = [
    path("", views.deck_list, name="list"),
    path("new/", views.deck_new, name="new"),
    path("paste/", views.deck_paste, name="paste"),
    path("<int:pk>/", views.deck_view, name="view"),
    path("<int:pk>/edit/", views.deck_edit, name="edit"),
    path("<int:pk>/settings/", views.deck_settings, name="settings"),
    path("<int:pk>/delete/", views.deck_delete, name="delete"),
    path("<int:pk>/slots/add/", views.slot_add, name="slot_add"),
    path("<int:pk>/slots/<int:slot_pk>/", views.slot_update, name="slot_update"),
    path("<int:pk>/slots/<int:slot_pk>/remove/", views.slot_remove, name="slot_remove"),
]
