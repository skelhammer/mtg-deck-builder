from django.urls import path

from . import views

app_name = "collection"

urlpatterns = [
    path("", views.collection_list, name="list"),
    path("copy/<int:pk>/", views.copy_edit, name="copy_edit"),
    path("add/<uuid:oracle_id>/", views.copy_add, name="copy_add"),
    path("import/", views.import_upload, name="import"),
    path("import/<int:pk>/", views.import_preview, name="import_preview"),
    path("import/<int:pk>/cancel/", views.import_cancel, name="import_cancel"),
    path("warnings/", views.ownership_warnings, name="warnings"),
]
