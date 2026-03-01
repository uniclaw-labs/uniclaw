"""Response builders for Google Home fulfillment."""


def sync_response(request_id: str, devices: list[dict]) -> dict:
    """Build a SYNC response with all discovered devices."""
    return {
        "requestId": request_id,
        "payload": {
            "agentUserId": "uniclaw-user",
            "devices": devices,
        },
    }


def query_response(request_id: str, device_states: dict[str, dict]) -> dict:
    """Build a QUERY response with device states."""
    return {
        "requestId": request_id,
        "payload": {
            "devices": device_states,
        },
    }


def execute_response(request_id: str, commands: list[dict]) -> dict:
    """Build an EXECUTE response with command results."""
    return {
        "requestId": request_id,
        "payload": {
            "commands": commands,
        },
    }


def disconnect_response(request_id: str) -> dict:
    """Build a DISCONNECT response."""
    return {
        "requestId": request_id,
    }


def error_response(request_id: str, error_code: str = "transientError") -> dict:
    """Build an error response."""
    return {
        "requestId": request_id,
        "payload": {
            "errorCode": error_code,
        },
    }
