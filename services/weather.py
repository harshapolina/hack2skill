from typing import Protocol

from core.models import Point


class Weather(Protocol):
    def weather(self, points: list[Point]) -> list[dict]:
        """Return weather readings for the supplied locations."""
        ...


class RealWeather:
    def __init__(self, maps):
        self.maps = maps

    def weather(self, points: list[Point]) -> list[dict]:
        """Return weather readings for the supplied locations."""
        return self.maps.weather(points)

