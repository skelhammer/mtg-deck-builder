from django.urls import path

from . import ai_views, arena_views, export, value_views, views, wish_views

app_name = "collection"

urlpatterns = [
    path("", views.collection_list, name="list"),
    path("copy/<int:pk>/", views.copy_edit, name="copy_edit"),
    path("copy/<int:pk>/version/", views.copy_version, name="copy_version"),
    path("copy/<int:pk>/step/", views.copy_step, name="copy_step"),
    path("copies/", views.copies_bulk, name="copies_bulk"),
    path("binders/new/", views.binder_new, name="binder_new"),
    path("binders/rename/", views.binder_rename, name="binder_rename"),
    path("binders/delete/", views.binder_delete, name="binder_delete"),
    path("binders/add/", views.binder_add, name="binder_add"),
    path("add/<uuid:oracle_id>/", views.copy_add, name="copy_add"),
    path("import/", views.import_upload, name="import"),
    path("import/<int:pk>/", views.import_preview, name="import_preview"),
    path("import/<int:pk>/cancel/", views.import_cancel, name="import_cancel"),
    path("warnings/", views.ownership_warnings, name="warnings"),
    path("export.csv", export.export_collection, name="export"),
    path("value/", value_views.value_history, name="value"),
    path("wishlists/<int:pk>/export/", export.export_wishlist, name="wishlist_export"),
    path("ask/", ai_views.ask_page, name="ask"),
    path("ask/send/", ai_views.ask_post, name="ask_post"),
    path("ask/<int:question_pk>/delete/", ai_views.ask_delete, name="ask_delete"),
    path("arena/", arena_views.arena_collection, name="arena"),
    path("arena/import/", arena_views.arena_import, name="arena_import"),
    path("wishlists/", wish_views.wishlist_index, name="wishlists"),
    path("wishlists/new/", wish_views.wishlist_new, name="wishlist_new"),
    path("wishlists/add/", wish_views.wishlist_add, name="wishlist_add_any"),
    path("wishlists/<int:pk>/", wish_views.wishlist_detail, name="wishlist"),
    path("wishlists/<int:pk>/add/", wish_views.wishlist_add, name="wishlist_add"),
    path("wishlists/<int:pk>/rename/", wish_views.wishlist_rename, name="wishlist_rename"),
    path("wishlists/<int:pk>/delete/", wish_views.wishlist_delete, name="wishlist_delete"),
    path("wishlists/item/<int:pk>/step/", wish_views.wishitem_step, name="wishitem_step"),
    path("wishlists/item/<int:pk>/got/", wish_views.wishitem_got, name="wishitem_got"),
    path("wishlists/item/<int:pk>/alert/", wish_views.wishitem_alert, name="wishitem_alert"),
    path("wishlists/from-deck/<int:deck_pk>/", wish_views.wishlist_from_deck, name="wishlist_from_deck"),
]
