from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from accounts import views as account_views
from cards import views as card_views

urlpatterns = [
    path("", card_views.home, name="home"),
    path("cards/", include("cards.urls")),
    path("collection/", include("collection.urls")),
    path("decks/", include("collection.deck_urls")),
    path("login/", auth_views.LoginView.as_view(), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("players/", account_views.players, name="players"),
    path("players/password/", account_views.change_password, name="change_password"),
    path("admin/", admin.site.urls),
]
