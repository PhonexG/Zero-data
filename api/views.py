import json
import os
from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt

@csrf_exempt
def generate_data_view(request):
    if request.method != 'POST':
        return HttpResponse("Method Not Allowed", status=405)
    
    try:
        config_data = json.loads(request.body)
        
        file_path = os.path.join('output', 'clients.csv')
        
        if not os.path.exists(file_path):
            return JsonResponse({"error": "Generated file not found"}, status=404)
            
        with open(file_path, 'rb') as f:
            response = HttpResponse(f.read(), content_type='text/csv')
            response['Content-Disposition'] = 'attachment; filename="clients.csv"'
            return response

    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON format"}, status=400)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)
