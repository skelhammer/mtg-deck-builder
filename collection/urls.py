from django.urls import path

from . import views

app_name = "collection"

urlpatterns = [
    path("", views.collection_list, name="list"),
    path("copy/<int:pk>/", views.copy_edit, name="copy_edit"),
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
]
