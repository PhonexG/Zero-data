from django.urls import path
from . import views

urlpatterns = [
    path('v1/generate/', views.generate_data_view, name='generate_data'),
]
