import json
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from core.ai_operator import AIOperator
from core.schema import SchemaValidator


@csrf_exempt
def prompt_to_config_view(request):
    """
    Translates user natural language prompt into a valid data generator schema.
    Returns the schema configuration for the frontend builder.
    """
    if request.method != "POST":
        return JsonResponse({"error": "Method Not Allowed"}, status=405)

    try:
        data = json.loads(request.body)
        prompt = (data.get("prompt") or "").strip()

        if not prompt:
            return JsonResponse({"error": "Промпт не може бути порожнім"}, status=400)

        operator = AIOperator()
        config = operator.generate_config(prompt)

        # Validate resulting configuration schema
        validation_errors = SchemaValidator.validate(config)
        if validation_errors:
            return JsonResponse(
                {
                    "error": "Згенерована конфігурація містить помилки схеми",
                    "details": validation_errors,
                },
                status=400,
            )

        return JsonResponse({
            "status": "success",
            "prompt": prompt,
            "config": config,
        })

    except json.JSONDecodeError:
        return JsonResponse({"error": "Некоректний JSON формат"}, status=400)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)
