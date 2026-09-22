from django.urls import path
from . import views

urlpatterns = [
    path("", views.index_view, name="index"),
    path("v1/generate/", views.generate_data_view, name="generate"),
]