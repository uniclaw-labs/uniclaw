class KiaApiError(Exception):
    pass


class AuthError(KiaApiError):
    pass


class RateError(KiaApiError):
    pass


class ActionAlreadyInProgressError(KiaApiError):
    pass


class OtpRequired(KiaApiError):
    pass


class OtpTimeout(KiaApiError):
    pass
