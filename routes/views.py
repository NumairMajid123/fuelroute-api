"""Route planning endpoint: one OSRM route call, local fuel-price optimization."""
from django.http import JsonResponse
from django.views.decorators.http import require_GET

from .services import RouteError, plan_route


@require_GET
def route_view(request):
    start = request.GET.get("start", "").strip()
    finish = request.GET.get("finish", "").strip()
    if not start or not finish:
        return JsonResponse({"error": "Both 'start' and 'finish' are required."}, status=400)
    try:
        result = plan_route(start, finish)
    except RouteError as exc:
        return JsonResponse({"error": str(exc)}, status=exc.status_code)
    return JsonResponse(result)
