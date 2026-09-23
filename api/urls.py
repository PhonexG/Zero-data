from django.urls import path
from . import views

urlpatterns = [
    path('v1/generate/', views.generate_data_view, name='generate_data'),
    path('v1/tasks/<str:task_id>/', views.check_task_status, name='check_task_status'),
    path('v1/download/<str:task_id>/', views.download_generated_file, name='download_file'),
]