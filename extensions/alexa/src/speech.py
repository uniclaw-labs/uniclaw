"""Speech response templates for Alexa."""


def status_response(status: dict, vehicle_name: str = "your car") -> str:
    parts = []
    battery = status.get("battery_percent")
    if battery is not None:
        parts.append(f"{vehicle_name} is at {battery}% battery")
        ev_range = status.get("ev_range_miles")
        if ev_range:
            parts.append(f"with about {int(ev_range)} miles of range")
    else:
        fuel_range = status.get("fuel_range_miles")
        if fuel_range:
            parts.append(f"{vehicle_name} has about {int(fuel_range)} miles of fuel range")

    if status.get("is_charging"):
        parts.append("and is currently charging")
    elif status.get("is_plugged_in"):
        parts.append("and is plugged in but not charging")

    locked = status.get("doors_locked")
    if locked is True:
        parts.append("Doors are locked")
    elif locked is False:
        parts.append("Doors are unlocked")

    if status.get("climate_on"):
        temp = status.get("climate_temp", "unknown")
        parts.append(f"Climate is running at {temp} degrees")

    if not parts:
        return f"I got the status for {vehicle_name}, but there's not much to report right now."

    return ". ".join(parts) + "."


def location_response(location: dict) -> str:
    lat = location.get("lat")
    lon = location.get("lon")
    if lat and lon:
        return f"Your car is located at latitude {round(lat, 4)}, longitude {round(lon, 4)}."
    return "I couldn't determine your car's location right now."


def error_response() -> str:
    return "Sorry, I had trouble communicating with your vehicle. Please try again in a moment."


def no_vehicles_response() -> str:
    return "I don't see any vehicles connected to your UniClaw account. Please check your configuration."


def multi_vehicle_prompt(vehicles: list[dict]) -> str:
    names = [v.get("name", v.get("model", "Unknown")) for v in vehicles]
    return (
        f"You have {len(vehicles)} vehicles: {', '.join(names)}. Which one would you like to use?"
    )
