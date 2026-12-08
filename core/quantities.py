"""Configurable one-day relief planning amounts."""

WATER_LITRES_PER_PERSON_PER_DAY = 3
FOOD_PACKS_PER_PERSON_PER_DAY = 2
BLANKETS_PER_PERSON = 1
PEOPLE_PER_FAMILY = 4
HYGIENE_KITS_PER_FAMILY = 1
PEOPLE_PER_MEDICINE_KIT = 10

PER_PERSON = {
    "water": WATER_LITRES_PER_PERSON_PER_DAY,
    "food packs": FOOD_PACKS_PER_PERSON_PER_DAY,
    "blankets": BLANKETS_PER_PERSON,
}


def supply_quantities(people: int, items: list[str]) -> dict[str, int]:
    """Calculate default quantities, rounding up to cover partial families."""
    families = (people + PEOPLE_PER_FAMILY - 1) // PEOPLE_PER_FAMILY
    allotments = {
        **{item: people * count for item, count in PER_PERSON.items()},
        "hygiene kits": families * HYGIENE_KITS_PER_FAMILY,
        "medicine": (people + PEOPLE_PER_MEDICINE_KIT - 1) // PEOPLE_PER_MEDICINE_KIT,
        "medicine kits": (people + PEOPLE_PER_MEDICINE_KIT - 1) // PEOPLE_PER_MEDICINE_KIT,
    }
    return {item: allotments.get(item.casefold(), people) for item in items}
