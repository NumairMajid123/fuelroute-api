from django.conf import settings
from rest_framework import serializers


class RouteRequestSerializer(serializers.Serializer):
    start = serializers.CharField(max_length=200, trim_whitespace=True,
                                  help_text='"City, ST", ZIP, "lat,lng" or a street address in the USA')
    finish = serializers.CharField(max_length=200, trim_whitespace=True)
    corridor_miles = serializers.FloatField(required=False, min_value=1.0, allow_null=True)

    def validate_corridor_miles(self, value):
        limit = settings.FUELROUTE["MAX_CORRIDOR_MILES"]
        if value is not None and value > limit:
            raise serializers.ValidationError(f"Must be <= {limit:g}.")
        return value


# ---- Response shapes (used for the OpenAPI docs only) ----------------------------------------------------
class LocationSerializer(serializers.Serializer):
    query = serializers.CharField()
    label = serializers.CharField()
    lat = serializers.FloatField()
    lng = serializers.FloatField()
    resolved_by = serializers.ChoiceField(["coordinates", "zip", "city", "nominatim"])


class StationSerializer(serializers.Serializer):
    id = serializers.CharField()
    name = serializers.CharField()
    address = serializers.CharField()
    city = serializers.CharField()
    state = serializers.CharField()
    lat = serializers.FloatField()
    lng = serializers.FloatField()


class FuelStopSerializer(serializers.Serializer):
    stop = serializers.IntegerField()
    station = StationSerializer()
    price_per_gallon = serializers.FloatField()
    route_mile = serializers.FloatField(help_text="Miles from the start where the station is closest to the route")
    off_route_miles = serializers.FloatField()
    gallons_purchased = serializers.FloatField()
    cost_usd = serializers.FloatField()
    fuel_on_arrival_gallons = serializers.FloatField()
    fuel_after_fill_gallons = serializers.FloatField()


class InitialTankSerializer(serializers.Serializer):
    gallons_used = serializers.FloatField()
    price_per_gallon = serializers.FloatField()
    cost_usd = serializers.FloatField()
    priced_at_station = serializers.DictField()


class FuelSummarySerializer(serializers.Serializer):
    total_fuel_cost_usd = serializers.FloatField(help_text="Money spent on all fuel burned on the trip")
    total_gallons_burned = serializers.FloatField()
    gallons_purchased_at_stops = serializers.FloatField()
    cost_of_purchases_at_stops_usd = serializers.FloatField()
    initial_tank = InitialTankSerializer()
    gallons_left_at_destination = serializers.FloatField()
    average_price_per_gallon = serializers.FloatField(allow_null=True)


class RouteSerializer(serializers.Serializer):
    distance_miles = serializers.FloatField()
    duration_hours = serializers.FloatField()


class VehicleSerializer(serializers.Serializer):
    range_miles = serializers.FloatField()
    mpg = serializers.FloatField()
    tank_gallons = serializers.FloatField()


class MapSerializer(serializers.Serializer):
    geojson = serializers.DictField(help_text="GeoJSON FeatureCollection: route LineString + start/finish/fuel_stop points")
    html_url = serializers.URLField(help_text="Interactive map page for the same route")


class MetaSerializer(serializers.Serializer):
    cached = serializers.BooleanField()
    routing_api_calls = serializers.IntegerField()
    geocoding_api_calls = serializers.IntegerField()
    candidate_stations_in_corridor = serializers.IntegerField(required=False)
    elapsed_ms = serializers.IntegerField(required=False)


class RouteResponseSerializer(serializers.Serializer):
    start = LocationSerializer()
    finish = LocationSerializer()
    route = RouteSerializer()
    vehicle = VehicleSerializer()
    fuel_stops = FuelStopSerializer(many=True)
    fuel_summary = FuelSummarySerializer()
    map = MapSerializer()
    assumptions = serializers.ListField(child=serializers.CharField())
    meta = MetaSerializer()


class ErrorBodySerializer(serializers.Serializer):
    code = serializers.CharField()
    message = serializers.CharField()
    details = serializers.DictField(required=False)


class ErrorSerializer(serializers.Serializer):
    error = ErrorBodySerializer()
