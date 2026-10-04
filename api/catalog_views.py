from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from core.rag import RecipeRetriever

retriever = RecipeRetriever()


@csrf_exempt
def list_templates(request):
    if request.method != "GET":
        return JsonResponse({"error": "Method Not Allowed"}, status=405)

    templates = []
    for domain_id, recipe in retriever.recipes.items():
        templates.append(
            {
                "id": domain_id,
                "name": recipe.get("title", domain_id),
                "description": recipe.get("description", ""),
                "tables_count": len(recipe.get("tables", [])),
                "keywords": recipe.get("keywords", []),
            }
        )

    return JsonResponse(templates, safe=False)


@csrf_exempt
def get_template(request, template_id):
    if request.method != "GET":
        return JsonResponse({"error": "Method Not Allowed"}, status=405)

    recipe = retriever.get_recipe(template_id)
    if not recipe:
        return JsonResponse({"error": f"Template '{template_id}' not found"}, status=404)

    return JsonResponse(recipe)
