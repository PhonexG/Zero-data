from django.urls import path
from django.views.generic import TemplateView
from . import views, catalog_views

urlpatterns = [
    path("", TemplateView.as_view(template_name="index.html"), name="home"),

    path("api/v1/catalog/", catalog_views.list_templates, name="list_templates"),
    path("api/v1/catalog/<str:template_id>/", catalog_views.get_template, name="get_template"),
    path("api/v1/generate/", views.generate_data_view, name="generate_data"),
    path("api/v1/tasks/<str:task_id>/", views.check_task_status, name="check_task_status"),
    path("api/v1/download/<str:task_id>/", views.download_generated_file, name="download_file"),
]
