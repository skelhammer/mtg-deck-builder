from django.urls import path

from . import ai_views, export, precon_views, share_views
from . import deck_views as views

app_name = "decks"

urlpatterns = [
    path("", views.deck_list, name="list"),
    path("new/", views.deck_new, name="new"),
    path("paste/", views.deck_paste, name="paste"),
    path("from-binder/", views.deck_from_binder, name="from_binder"),
    path("compare/", views.deck_compare, name="compare"),
    path("explore/", precon_views.explore, name="explore"),
    path("explore/<str:file_name>/", precon_views.precon_view, name="precon"),
    path("explore/<str:file_name>/copy/", precon_views.precon_copy, name="precon_copy"),
    path("explore/<str:file_name>/own/", precon_views.precon_own, name="precon_own"),
    path("<int:pk>/commander/", views.set_commander, name="set_commander"),
    path("<int:pk>/", views.deck_view, name="view"),
    path("<int:pk>/edit/", views.deck_edit, name="edit"),
    path("<int:pk>/play/", views.deck_play, name="play"),
    path("<int:pk>/share/", share_views.deck_share, name="share"),
    path("<int:pk>/history/", views.deck_history, name="history"),
    path("<int:pk>/popular/", views.deck_popular, name="popular"),
    path("<int:pk>/upgrades/", views.deck_upgrades, name="upgrades"),
    path("<int:pk>/ask/", ai_views.ask_page, name="ask"),
    path("<int:pk>/export/<str:kind>/", export.export_deck, name="export"),
    path("<int:pk>/ask/send/", ai_views.ask_post, name="ask_post"),
    path("<int:pk>/history/save/", views.version_save, name="version_save"),
    path("<int:pk>/history/<int:version_pk>/restore/", views.version_restore, name="version_restore"),
    path("<int:pk>/settings/", views.deck_settings, name="settings"),
    path("<int:pk>/delete/", views.deck_delete, name="delete"),
    path("<int:pk>/slots/add/", views.slot_add, name="slot_add"),
    path("<int:pk>/slots/<int:slot_pk>/", views.slot_update, name="slot_update"),
    path("<int:pk>/slots/<int:slot_pk>/step/", views.slot_step, name="slot_step"),
    path("<int:pk>/slots/<int:slot_pk>/remove/", views.slot_remove, name="slot_remove"),
    path("<int:pk>/slots/<int:slot_pk>/tags/", views.slot_tags, name="slot_tags"),
    path("<int:pk>/slots/<int:slot_pk>/version/", views.slot_version, name="slot_version"),
    path("<int:pk>/slots/bulk/", views.slots_bulk, name="slots_bulk"),
]
