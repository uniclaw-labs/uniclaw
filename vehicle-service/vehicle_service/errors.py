class VehicleApiError(Exception):
    pass


class AuthError(VehicleApiError):
    pass


class RateError(VehicleApiError):
    pass


class ActionAlreadyInProgressError(VehicleApiError):
    pass


class OtpRequired(VehicleApiError):
    pass


class OtpTimeout(VehicleApiError):
    pass


# Backward compatibility alias
KiaApiError = VehicleApiError
