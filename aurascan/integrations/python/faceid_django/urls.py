from django.urls import path

from . import views

app_name = "faceid"
urlpatterns = [
    path("redirect/", views.redirect_to_faceid, name="redirect"),
    path("callback/", views.callback, name="callback"),
    path("token/", views.sdk_token, name="token"),
    path("link/", views.link, name="link"),
]
