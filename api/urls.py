import os
import json
from django.contrib import admin
from django.urls import path
from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt

@csrf_exempt
def generate_data_view(request):
    if request.method != 'POST':
        return JsonResponse({"error": "Only POST method allowed"}, status=405)
    
    try:
        config = json.loads(request.body) if request.body else {}
        
        file_path = os.path.join('output', 'clients.csv')
        
        if not os.path.exists(file_path):
            return JsonResponse({"error": "Generated dataset not found"}, status=404)
            
        with open(file_path, 'rb') as f:
            response = HttpResponse(f.read(), content_type='text/csv')
            response['Content-Disposition'] = 'attachment; filename="clients.csv"'
            return response
            
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=400)

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/v1/generate/', generate_data_view, name='generate-data'),
]
