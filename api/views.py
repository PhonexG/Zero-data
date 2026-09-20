import json
import os
from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from core.main import DataGenerator

@csrf_exempt
def generate_data_view(request):
    if request.method != 'POST':
        return HttpResponse("Method Not Allowed", status=405)
    
    try:
        config_data = json.loads(request.body)
        
        generator = DataGenerator(config=config_data)
        file_path = generator.save()
        
        if not file_path or not os.path.exists(file_path):
            return JsonResponse({"error": "Generated file not found"}, status=404)
            
        with open(file_path, 'rb') as f:
            response = HttpResponse(f.read(), content_type='text/csv')
            response['Content-Disposition'] = 'attachment; filename="clients.csv"'
            return response

    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON format"}, status=400)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)
