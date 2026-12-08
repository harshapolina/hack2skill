import json
from pathlib import Path

from .models import Hazard, Point, ReliefRequest, Route, Vehicle, Warehouse


def point(lat, lon):
    return Point(lat=lat, lon=lon)


DEPOT = point(17.44, 78.38)
A = point(17.46, 78.42)
B = point(17.415, 78.425)
ITEMS = ["Water", "Food packs", "Blankets", "Hygiene kits"]
FLOOD = Hazard(id="bridge-flood", center=point(17.45, 78.398), radius_m=600,
               polygon=[point(17.444, 78.392), point(17.456, 78.392),
                        point(17.456, 78.404), point(17.444, 78.404)])
SEED = json.loads((Path(__file__).resolve().parents[1] / "data" / "seed.json").read_text(encoding="utf8"))


def scenario():
    return [ReliefRequest.model_validate(record) for record in SEED["shelters"]]


class DemoProviders:
    def weather(self, points):
        return [{"temperature": 26, "condition": "Rain watch", "source": "Simulation"} for _ in points]

    def fleet(self):
        return [Vehicle.model_validate(record) for record in SEED["fleet"]]

    def inventory(self):
        return [Warehouse.model_validate(record) for record in SEED["warehouses"]]

    def routes(self, assignment):
        end = assignment.request.location
        if end == A:
            paths = [([point(17.45, 78.398)], 840, 4900),
                     ([point(17.475, 78.389), point(17.475, 78.419)], 1320, 7000)]
        else:
            paths = [([point(17.422, 78.399)], 1080, 5700)]
        return [Route(path=[assignment.vehicle.location, assignment.warehouse.location, *through, end],
                      seconds=seconds, meters=meters, source="Simulation") for through, seconds, meters in paths]
