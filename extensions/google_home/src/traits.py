"""Google Home Smart Home device trait handlers."""

import logging

from .vehicle_api import VehicleApiClient

logger = logging.getLogger(__name__)
api_client = VehicleApiClient()


def _f_to_c(f: float) -> float:
    """Convert Fahrenheit to Celsius (Google Smart Home uses Celsius internally)."""
    return round((f - 32) * 5 / 9, 1)


def vehicle_to_device(vehicle: dict) -> dict:
    """Convert a Vehicle API vehicle to a Google Home device object."""
    device_id = vehicle["id"]
    name = vehicle.get("name", vehicle.get("model", "Car"))
    provider = vehicle.get("provider", "unknown")
    model = vehicle.get("model", "Vehicle")
    year = vehicle.get("year", "")

    return {
        "id": device_id,
        "type": "action.devices.types.VEHICLE",
        "traits": [
            "action.devices.traits.LockUnlock",
            "action.devices.traits.TemperatureSetting",
            "action.devices.traits.EnergyStorage",
            "action.devices.traits.OnOff",
        ],
        "name": {
            "name": name,
            "defaultNames": [f"{provider.title()} {model}"],
            "nicknames": [name, model],
        },
        "willReportState": False,
        "deviceInfo": {
            "manufacturer": provider.title(),
            "model": f"{model} {year}".strip(),
            "swVersion": "1.0",
        },
        "attributes": {
            "availableThermostatModes": ["off", "heat", "cool", "on"],
            "thermostatTemperatureRange": {
                "minThresholdCelsius": 15,
                "maxThresholdCelsius": 28,
            },
            "thermostatTemperatureUnit": "F",
            "queryOnlyEnergyStorage": True,
            "energyStorageDistanceUnitForUX": "MILES",
            "isRechargeable": True,
        },
    }


async def handle_query(device_id: str) -> dict:
    """Handle a QUERY request for a device."""
    try:
        status = await api_client.get_status(device_id)
        result = {
            "online": True,
            "status": "SUCCESS",
        }

        # LockUnlock trait
        if status.get("doors_locked") is not None:
            result["isLocked"] = bool(status["doors_locked"])
            result["isJammed"] = False

        # EnergyStorage trait
        battery = status.get("battery_percent")
        if battery is not None:
            result["descriptiveCapacityRemaining"] = "FULL" if battery > 80 else "MEDIUM" if battery > 30 else "LOW"
            result["capacityRemaining"] = [
                {"rawValue": battery, "unit": "PERCENTAGE"},
            ]
            ev_range = status.get("ev_range_miles")
            if ev_range:
                result["capacityRemaining"].append(
                    {"rawValue": ev_range, "unit": "MILES"}
                )
            result["isCharging"] = bool(status.get("is_charging"))
            result["isPluggedIn"] = bool(status.get("is_plugged_in"))

        # TemperatureSetting / OnOff trait
        result["on"] = bool(status.get("climate_on"))
        temp = status.get("climate_temp")
        if temp:
            try:
                # Vehicle API returns Fahrenheit; Google Smart Home uses Celsius internally
                temp_c = _f_to_c(float(temp))
                result["thermostatTemperatureAmbient"] = temp_c
                result["thermostatTemperatureSetpoint"] = temp_c
            except (ValueError, TypeError):
                pass
        result["thermostatMode"] = "on" if status.get("climate_on") else "off"

        return result
    except Exception:
        return {"online": False, "status": "ERROR", "errorCode": "transientError"}


async def handle_execute(device_id: str, command: str, params: dict) -> dict:
    """Handle an EXECUTE request for a device."""
    try:
        if command == "action.devices.commands.LockUnlock":
            if params.get("lock"):
                await api_client.lock(device_id)
                return {"status": "SUCCESS", "states": {"isLocked": True}}
            else:
                await api_client.unlock(device_id)
                return {"status": "SUCCESS", "states": {"isLocked": False}}

        elif command == "action.devices.commands.OnOff":
            if params.get("on"):
                await api_client.start_climate(device_id)
                return {"status": "SUCCESS", "states": {"on": True}}
            else:
                await api_client.stop_climate(device_id)
                return {"status": "SUCCESS", "states": {"on": False}}

        elif command == "action.devices.commands.ThermostatTemperatureSetpoint":
            temp_c = params.get("thermostatTemperatureSetpoint", 22)
            temp_f = int(temp_c * 9 / 5 + 32)
            await api_client.start_climate(device_id, temp=temp_f)
            return {
                "status": "SUCCESS",
                "states": {
                    "thermostatTemperatureSetpoint": temp_c,
                    "thermostatMode": "on",
                    "on": True,
                },
            }

        elif command == "action.devices.commands.ThermostatSetMode":
            mode = params.get("thermostatMode", "off")
            if mode == "off":
                await api_client.stop_climate(device_id)
                return {"status": "SUCCESS", "states": {"thermostatMode": "off", "on": False}}
            else:
                await api_client.start_climate(device_id)
                return {"status": "SUCCESS", "states": {"thermostatMode": mode, "on": True}}

        elif command == "action.devices.commands.Charge":
            if params.get("charge"):
                await api_client.start_charge(device_id)
            else:
                await api_client.stop_charge(device_id)
            return {"status": "SUCCESS", "states": {"isCharging": params.get("charge", False)}}

        return {"status": "ERROR", "errorCode": "functionNotSupported"}
    except Exception:
        logger.exception("EXECUTE failed for %s command %s", device_id, command)
        return {"status": "ERROR", "errorCode": "transientError"}
