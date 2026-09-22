import json
import os
from django.http import FileResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from core.main import DataGenerator
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

def index_view(request):
    return FileResponse(
        open(BASE_DIR / "ui" / "index.html", "rb"),
        content_type="text/html",
    )

@csrf_exempt
def generate_data_view(request):
    if request.method != 'POST':
        return JsonResponse({"error": "Method Not Allowed"}, status=405)
    
    try:
        config_data = json.loads(request.body)
        
        generator = DataGenerator(config=config_data)
        output_files = generator.save()
        
        if not output_files or not os.path.exists(output_files[0]):
            return JsonResponse({"error": "Generated file not found"}, status=404)
            
        file_path = output_files[0]
        filename = os.path.basename(file_path)
        
        response = FileResponse(open(file_path, 'rb'), content_type='text/csv')
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response

    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON format"}, status=400)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)
