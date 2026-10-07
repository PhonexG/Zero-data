from django.urls import path, include
from django.views.generic import TemplateView
from . import views, catalog_views, ai_views

v1_patterns = [
    path("catalog/", catalog_views.list_templates, name="list_templates"),
    path("catalog/<str:template_id>/", catalog_views.get_template, name="get_template"),
    path("generate/", views.generate_data_view, name="generate_data"),
    path("tasks/<str:task_id>/", views.check_task_status, name="check_task_status"),
    path("download/<str:task_id>/", views.download_generated_file, name="download_file"),
    path("ai/prompt/", ai_views.prompt_to_config_view, name="ai_prompt_to_config"),
]

urlpatterns = [
    path("", TemplateView.as_view(template_name="index.html"), name="home"),
    path("api/v1/", include(v1_patterns)),
    path("v1/", include(v1_patterns)),
]
