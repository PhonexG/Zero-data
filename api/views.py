import json
import os
import uuid
from django.http import FileResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from celery.result import AsyncResult
from core.schema import SchemaValidator
from .tasks import generate_data_task


@csrf_exempt
def generate_data_view(request):
    if request.method != "POST":
        return JsonResponse({"error": "Method Not Allowed"}, status=405)

    try:
        config_data = json.loads(request.body)
        
        validation_errors = SchemaValidator.validate(config_data)
        if validation_errors:
            return JsonResponse(
                {"error": "Schema validation failed", "details": validation_errors},
                status=400,
            )

        task_id = str(uuid.uuid4())
        generate_data_task.apply_async(args=[config_data, task_id], task_id=task_id)

        return JsonResponse({"task_id": task_id, "status": "processing"}, status=202)

    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON format"}, status=400)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


@csrf_exempt
def check_task_status(request, task_id):
    if request.method != "GET":
        return JsonResponse({"error": "Method Not Allowed"}, status=405)

    task_result = AsyncResult(task_id)

    response_data = {
        "task_id": task_id,
        "status": task_result.status,
    }

    if task_result.status == "SUCCESS":
        response_data["download_url"] = f"/api/v1/download/{task_id}/"
    elif task_result.status == "FAILURE":
        response_data["error"] = str(task_result.result)
    elif task_result.status == 'PROGRESS':
        response_data["progress"] = task_result.info
    

    return JsonResponse(response_data)


@csrf_exempt
def download_generated_file(request, task_id):
    if request.method != "GET":
        return JsonResponse({"error": "Method Not Allowed"}, status=405)

    task_result = AsyncResult(task_id)

    if task_result.status != "SUCCESS":
        return JsonResponse({"error": "File is not ready yet"}, status=400)

    file_path = task_result.result.get("file_path")

    if not file_path or not os.path.exists(file_path):
        return JsonResponse({"error": "File not found on server"}, status=404)

    filename = os.path.basename(file_path)
    file_ext = os.path.splitext(file_path)[1].lower()

    content_type_map = {
        ".csv": "text/csv",
        ".json": "application/json",
        ".zip": "application/zip",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".parquet": "application/octet-stream",
    }

    content_type = content_type_map.get(file_ext, "application/octet-stream")

    response = FileResponse(open(file_path, "rb"), content_type=content_type)
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response
