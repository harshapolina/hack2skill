"""Weather providers."""

from typing import Protocol

from core.models import Point, WeatherReading

from .maps import GoogleMaps


class Weather(Protocol):
    """Anything that returns current conditions for a list of points."""

    def weather(self, points: list[Point]) -> list[WeatherReading]:
        """Return weather readings for the supplied locations."""
        ...


class RealWeather:
    """Google Weather API current conditions."""

    def __init__(self, maps: GoogleMaps) -> None:
        self.maps = maps

    def weather(self, points: list[Point]) -> list[WeatherReading]:
        """Return weather readings for the supplied locations."""
        return self.maps.weather(points)
