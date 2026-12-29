from django.shortcuts import render
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView, exception_handler

from drf_spectacular.utils import OpenApiExample, OpenApiParameter, extend_schema

from .serializers import ErrorSerializer, RouteRequestSerializer, RouteResponseSerializer
from .services.geocoding import GeocodingError, UpstreamError
from .services.optimizer import NoFeasiblePlan
from .services.planner import build_route_plan


def api_exception_handler(exc, context):
    """Uniform JSON errors: {"error": {"code": ..., "message": ...}}."""
    if isinstance(exc, GeocodingError):
        return Response({"error": {"code": "invalid_location", "message": str(exc)}}, status=status.HTTP_400_BAD_REQUEST)
    if isinstance(exc, NoFeasiblePlan):
        return Response({"error": {"code": "no_feasible_fuel_plan", "message": str(exc)}},
                        status=status.HTTP_422_UNPROCESSABLE_ENTITY)
    if isinstance(exc, UpstreamError):
        return Response({"error": {"code": "upstream_unavailable", "message": str(exc)}},
                        status=status.HTTP_502_BAD_GATEWAY)
    response = exception_handler(exc, context)
    if response is not None:
        detail = response.data
        if getattr(response, "status_code", 0) == 400:
            response.data = {"error": {"code": "validation_error", "message": "Invalid request.", "details": detail}}
        else:
            response.data = {"error": {"code": "error", "message": str(detail.get("detail", detail))
                                       if isinstance(detail, dict) else str(detail)}}
    return response


def _params(request) -> dict:
    data = request.data if request.method == "POST" else getattr(request, "query_params", request.GET)
    ser = RouteRequestSerializer(data=data)
    ser.is_valid(raise_exception=True)
    return ser.validated_data


class RouteView(APIView):
    """GET/POST /api/route/ -> route, fuel stops, total fuel cost, GeoJSON map."""

    def _handle(self, request):
        p = _params(request)
        payload = build_route_plan(p["start"], p["finish"], p.get("corridor_miles"))
        query = {"start": p["start"], "finish": p["finish"]}
        if p.get("corridor_miles"):
            query["corridor_miles"] = p["corridor_miles"]
        from urllib.parse import urlencode
        payload = {**payload, "map": {**payload["map"],
                   "html_url": request.build_absolute_uri("/api/route/map/?" + urlencode(query))}}
        return Response(payload)

    _errors = {
        400: ErrorSerializer,
        422: ErrorSerializer,
        502: ErrorSerializer,
    }

    @extend_schema(
        summary="Route + optimal fuel stops (query string)",
        parameters=[
            OpenApiParameter("start", str, required=True, examples=[
                OpenApiExample("City", "New York, NY"), OpenApiExample("ZIP", "10001"),
                OpenApiExample("Coordinates", "40.7128,-74.0060")],
                description='"City, ST", ZIP, "lat,lng" or a US street address'),
            OpenApiParameter("finish", str, required=True, examples=[OpenApiExample("City", "Los Angeles, CA")]),
            OpenApiParameter("corridor_miles", float, required=False,
                             description="Max distance of a station from the route (1-25, default 10)"),
        ],
        responses={200: RouteResponseSerializer, **_errors},
    )
    def get(self, request):
        return self._handle(request)

    @extend_schema(
        summary="Route + optimal fuel stops (JSON body)",
        request=RouteRequestSerializer,
        examples=[OpenApiExample("Cross-country", {"start": "New York, NY", "finish": "Los Angeles, CA"},
                                 request_only=True)],
        responses={200: RouteResponseSerializer, **_errors},
    )
    def post(self, request):
        return self._handle(request)


def route_map(request):
    """GET /api/route/map/?start=..&finish=.. -> interactive HTML map (Leaflet + OpenStreetMap)."""
    try:
        p = _params(request)
        payload = build_route_plan(p["start"], p["finish"], p.get("corridor_miles"))
    except Exception as exc:  # render errors as a readable page rather than a stack trace
        resp = api_exception_handler(exc, {})
        if resp is None:
            raise
        return render(request, "routing/map_error.html",
                      {"message": resp.data["error"]["message"]}, status=resp.status_code)
    from django.conf import settings
    return render(request, "routing/map.html", {
        "p": payload,
        "tile_url": settings.FUELROUTE["MAP_TILE_URL"],
        "tile_attribution": settings.FUELROUTE["MAP_TILE_ATTRIBUTION"],
    })


def health(request):
    from django.http import JsonResponse
    from .services.stations import get_index
    return JsonResponse({"status": "ok", "stations_loaded": len(get_index())})
