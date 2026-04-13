"""Standalone Kia Connect USA API client.

Reimplemented from the ha_kia_hyundai_USA Home Assistant integration
(https://github.com/MarcusTaz/ha_kia_hyundai_USA). Communicates with the
Kia Connect cloud API to control Kia vehicles registered in the United States.
"""

import json
import ssl
import uuid
from datetime import UTC, datetime
from email.utils import formatdate
from enum import IntEnum
from pathlib import Path
from typing import Any

import aiohttp
import certifi

from uniclaw.errors import (
    ActionAlreadyInProgressError,
    AuthError,
    VehicleApiError,
)
from uniclaw.logging import get_logger

logger = get_logger(__name__)

API_URL_BASE = "https://api.owners.kia.com/apigw/v1/"
API_URL_HOST = "api.owners.kia.com"

# Auth-failure error codes from the Kia API
_AUTH_ERROR_CODES = {1003, 1005, 1037, 1165, 1168}
_ACTION_IN_PROGRESS_CODES = {1001, 1132}


class SeatSetting(IntEnum):
    OFF = 0
    COOL_LOW = 1
    COOL_MEDIUM = 2
    COOL_HIGH = 3
    HEAT_LOW = 4
    HEAT_MEDIUM = 5
    HEAT_HIGH = 6


# Maps SeatSetting -> (heatVentType, heatVentLevel, heatVentStep)
_SEAT_MAP = {
    SeatSetting.OFF: (0, 1, 0),
    SeatSetting.COOL_LOW: (2, 2, 3),
    SeatSetting.COOL_MEDIUM: (2, 3, 2),
    SeatSetting.COOL_HIGH: (2, 4, 1),
    SeatSetting.HEAT_LOW: (1, 2, 3),
    SeatSetting.HEAT_MEDIUM: (1, 3, 2),
    SeatSetting.HEAT_HIGH: (1, 4, 1),
}


def _build_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context(cafile=certifi.where())
    # Kia Connect USA servers do not advertise TLS renegotiation_info (RFC 5746).
    # OP_LEGACY_SERVER_CONNECT and SECLEVEL=1 are required for the connection to
    # succeed. Certificate verification (chain + hostname) remains fully enabled —
    # this only lowers the handshake cipher set, it does NOT disable cert checks.
    ctx.options |= ssl.OP_LEGACY_SERVER_CONNECT
    ctx.set_ciphers("DEFAULT:@SECLEVEL=1")
    return ctx


def _seat_payload(setting: SeatSetting) -> dict:
    t, l, s = _SEAT_MAP[setting]
    return {"heatVentType": t, "heatVentLevel": l, "heatVentStep": s}


class KiaClient:
    """Async client for the Kia Connect USA API."""

    def __init__(
        self,
        username: str,
        password: str,
        device_id: str | None = None,
        refresh_token: str | None = None,
    ):
        self.username = username
        self.password = password
        self.device_id = device_id or str(uuid.uuid4())
        self.refresh_token = refresh_token
        self.session_id: str | None = None
        self.vehicles: list[dict] = []
        self.last_action: dict | None = None
        self._session: aiohttp.ClientSession | None = None
        self._ssl = _build_ssl_context()

        # OTP state — set externally by the auth manager
        self.otp_key: str | None = None
        self.otp_xid: str | None = None
        self.notify_type: str | None = None

    async def _ensure_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30))
        return self._session

    async def close(self):
        if self._session and not self._session.closed:
            await self._session.close()

    def _headers(self, vehicle_key: str | None = None) -> dict[str, str]:
        utc_offset = round(
            datetime.now(UTC).astimezone().utcoffset().total_seconds() / 3600
        )
        client_uuid = str(uuid.uuid5(uuid.NAMESPACE_DNS, self.device_id))
        headers = {
            "content-type": "application/json;charset=utf-8",
            "accept": "application/json",
            "apptype": "L",
            "appversion": "7.22.0",
            "clientid": "SPACL716-APL",
            "clientuuid": client_uuid,
            "date": formatdate(usegmt=True),
            "deviceid": self.device_id,
            "from": "SPA",
            "host": API_URL_HOST,
            "language": "0",
            "offset": str(utc_offset),
            "ostype": "iOS",
            "osversion": "15.8.5",
            "phonebrand": "iPhone",
            "secretkey": "sydnat-9kykci-Kuhtep-h5nK",
            "to": "APIGW",
            "tokentype": "A",
            "user-agent": "KIAPrimo_iOS/37 CFNetwork/1335.0.3.4 Darwin/21.6.0",
        }
        if self.session_id:
            headers["sid"] = self.session_id
        if self.refresh_token:
            headers["rmtoken"] = self.refresh_token
        if vehicle_key:
            headers["vinkey"] = vehicle_key
        return headers

    async def _post(
        self,
        endpoint: str,
        body: dict | None = None,
        extra_headers: dict | None = None,
        vehicle_key: str | None = None,
    ) -> dict:
        session = await self._ensure_session()
        headers = self._headers(vehicle_key)
        if extra_headers:
            headers.update(extra_headers)
        url = API_URL_BASE + endpoint
        logger.debug("POST %s", url)
        async with session.post(
            url, json=body or {}, headers=headers, ssl=self._ssl
        ) as resp:
            return await self._handle_response(resp)

    async def _get(
        self,
        endpoint: str,
        extra_headers: dict | None = None,
        vehicle_key: str | None = None,
    ) -> dict:
        session = await self._ensure_session()
        headers = self._headers(vehicle_key)
        if extra_headers:
            headers.update(extra_headers)
        url = API_URL_BASE + endpoint
        logger.debug("GET %s", url)
        async with session.get(url, headers=headers, ssl=self._ssl) as resp:
            return await self._handle_response(resp)

    async def _handle_response(self, resp: aiohttp.ClientResponse) -> dict:
        # Capture response headers with lowercase keys for consistent lookups
        # (Kia API uses mixed casing, e.g. "rmToken" vs "sid")
        resp_headers = {k.lower(): v for k, v in resp.headers.items()}

        # Try to parse JSON regardless of content-type (Kia API sometimes
        # returns valid JSON with a non-standard content-type header)
        text = await resp.text()
        try:
            data = json.loads(text)
        except (json.JSONDecodeError, ValueError):
            logger.error("Non-JSON response (ct=%s): %s", resp_headers.get("content-type"), text[:500])
            raise AuthError(f"Non-JSON response (status {resp.status})")

        # Attach response headers so callers can read sid, rmtoken, xid
        data["_resp_headers"] = resp_headers
        status = data.get("status", {})
        code = status.get("statusCode", -1)
        if code == 0:
            return data
        error_code = status.get("errorCode", -1)
        error_msg = status.get("errorMessage", str(status))
        if error_code in _AUTH_ERROR_CODES:
            raise AuthError(error_msg)
        if error_code in _ACTION_IN_PROGRESS_CODES:
            raise ActionAlreadyInProgressError(error_msg)
        raise VehicleApiError(f"API error {error_code}: {error_msg}")

    # ── Authentication ──────────────────────────────────────────────

    def _auth_body(self) -> dict:
        """Build the correct login payload for prof/authUser."""
        return {
            "deviceKey": self.device_id,
            "deviceType": 2,
            "userCredential": {
                "userId": self.username,
                "password": self.password,
            },
            "tncFlag": 1,
        }

    def _extract_auth_headers(self, data: dict):
        """Extract session_id and refresh_token from response headers."""
        resp_headers = data.get("_resp_headers", {})
        sid = resp_headers.get("sid")
        if sid:
            self.session_id = sid
        rmtoken = resp_headers.get("rmtoken")
        if rmtoken:
            self.refresh_token = rmtoken

    def _otp_headers(self) -> dict[str, str]:
        """Build headers for OTP endpoints (no sid/rmtoken — unauthenticated)."""
        # OTP endpoints must NOT include sid/rmtoken from a prior partial login.
        # Temporarily clear them, build headers, then restore.
        saved_sid, saved_rt = self.session_id, self.refresh_token
        self.session_id = None
        self.refresh_token = None
        headers = self._headers()
        self.session_id, self.refresh_token = saved_sid, saved_rt

        if self.otp_key is not None:
            headers["otpkey"] = self.otp_key
        if self.notify_type is not None:
            headers["notifytype"] = self.notify_type
        if self.otp_xid is not None:
            headers["xid"] = self.otp_xid
        return headers

    async def login_with_password(self) -> dict:
        """Initial login step. Returns the response data.

        The session_id comes from response HEADERS (not the JSON body).
        If OTP is required, the payload will contain an 'otpKey' field.
        """
        data = await self._post("prof/authUser", self._auth_body())

        payload = data.get("payload", {})
        resp_headers = data.get("_resp_headers", {})

        # Check if OTP is required (payload contains otpKey)
        if "otpKey" in payload:
            self.otp_key = payload["otpKey"]
            # xid comes from RESPONSE HEADERS, not payload
            self.otp_xid = resp_headers.get("xid", "")
            logger.info("OTP required — proceeding to OTP flow")
            # Do NOT extract auth headers when OTP is pending — the sid/rmtoken
            # from this response are temporary and must not leak into OTP calls.
            return payload

        # No OTP needed — extract session headers
        self._extract_auth_headers(data)
        return payload

    async def send_otp(self, notify_type: str = "EMAIL") -> dict:
        """Request an OTP be sent to the user's email or phone.

        The notify type is passed as a HEADER, and the body is EMPTY.
        """
        self.notify_type = notify_type
        # OTP endpoints use dedicated headers (otpkey, notifytype, xid)
        session = await self._ensure_session()
        headers = self._otp_headers()
        url = API_URL_BASE + "cmm/sendOTP"
        logger.debug("POST %s (OTP send)", url)
        async with session.post(
            url, json={}, headers=headers, ssl=self._ssl
        ) as resp:
            data = await self._handle_response(resp)
        return data.get("payload", {})

    async def verify_otp(self, otp_code: str) -> tuple[str, str]:
        """Verify the OTP code. Returns (sid, rmtoken) from response headers."""
        session = await self._ensure_session()
        headers = self._otp_headers()
        url = API_URL_BASE + "cmm/verifyOTP"
        body = {"otp": otp_code}
        logger.info("POST %s (OTP verify)", url)
        async with session.post(
            url, json=body, headers=headers, ssl=self._ssl
        ) as resp:
            data = await self._handle_response(resp)

        resp_headers = data.get("_resp_headers", {})
        logger.info("verifyOTP complete (sid=%s)", bool(resp_headers.get("sid")))
        sid = resp_headers.get("sid")
        rmtoken = resp_headers.get("rmtoken")
        if not sid or not rmtoken:
            raise AuthError("No sid/rmtoken in OTP verification response")
        return sid, rmtoken

    async def complete_login_with_otp(self, sid: str, rmtoken: str) -> str:
        """Final login step after OTP: send authUser with sid+rmtoken to get final session."""
        body = {
            "deviceKey": self.device_id,
            "deviceType": 2,
            "userCredential": {
                "userId": self.username,
                "password": self.password,
            },
        }
        session = await self._ensure_session()
        headers = self._headers()
        headers["sid"] = sid
        headers["rmtoken"] = rmtoken
        url = API_URL_BASE + "prof/authUser"
        logger.debug("POST %s (complete login with OTP)", url)
        async with session.post(
            url, json=body, headers=headers, ssl=self._ssl
        ) as resp:
            data = await self._handle_response(resp)

        resp_headers = data.get("_resp_headers", {})
        final_sid = resp_headers.get("sid")
        if not final_sid:
            raise AuthError("No final sid after OTP login completion")
        self.session_id = final_sid
        # Prefer fresh rmtoken from final response; fall back to OTP-provided one
        new_rt = resp_headers.get("rmtoken") or rmtoken
        self.refresh_token = new_rt
        return final_sid

    async def refresh_with_token(self) -> bool:
        """Try to get a new session using the refresh token (no OTP needed).

        Returns True if a new session was obtained, False otherwise.
        """
        if not self.refresh_token:
            logger.info("No refresh token available")
            return False

        try:
            data = await self._post("prof/authUser", self._auth_body())
            payload = data.get("payload", {})

            # If OTP is required, refresh failed
            if "otpKey" in payload:
                logger.info("Refresh via rmtoken still requires OTP")
                self.otp_key = payload["otpKey"]
                self.otp_xid = data.get("_resp_headers", {}).get("xid", "")
                return False

            self._extract_auth_headers(data)
            if self.session_id:
                logger.info("Session refreshed via rmtoken (new sid obtained)")
                return True
            return False
        except Exception as e:
            logger.warning("Refresh with token failed: %s", e)
            return False

    # ── Vehicle Discovery ───────────────────────────────────────────

    async def get_vehicles(self) -> list[dict]:
        """Get the list of vehicles on this account."""
        data = await self._get("ownr/gvl")
        payload = data.get("payload", {})
        # Kia API returns vehicles under "vehicleSummary", not "vehicles"
        self.vehicles = payload.get("vehicleSummary", payload.get("vehicles", []))
        return self.vehicles

    def find_vehicle_key(self, vehicle_id: str) -> str:
        """Look up vehicleKey from vehicleIdentifier (VIN)."""
        for v in self.vehicles:
            if v.get("vehicleIdentifier") == vehicle_id:
                return v["vehicleKey"]
        raise VehicleApiError(f"Vehicle {vehicle_id} not found in account")

    # ── Vehicle Status ──────────────────────────────────────────────

    async def get_cached_vehicle_status(self, vehicle_id: str) -> dict:
        """Get cached vehicle status (does not wake the car)."""
        vk = self.find_vehicle_key(vehicle_id)
        body = {
            "vehicleConfigReq": {
                "airTempRange": "0",
                "maintenance": "1",
                "seatHeatCoolOption": "1",
                "vehicle": "1",
                "vehicleFeature": "1",
            },
            "vehicleInfoReq": {
                "drivingActivty": "0",
                "dtc": "1",
                "enrollment": "1",
                "functionalCards": "0",
                "location": "1",
                "vehicleStatus": "1",
                "weather": "0",
            },
            "vinKey": [vk],
        }
        data = await self._post("cmm/gvi", body, vehicle_key=vk)
        vehicle_info_list = data.get("payload", {}).get("vehicleInfoList", [])
        if not vehicle_info_list:
            raise VehicleApiError("No vehicle info returned")
        return vehicle_info_list[0]

    async def request_vehicle_data_sync(self, vehicle_id: str) -> dict:
        """Force the vehicle to upload fresh data (wakes the car)."""
        vk = self.find_vehicle_key(vehicle_id)
        data = await self._post(
            "rems/rvs", {"requestType": 0}, vehicle_key=vk
        )
        payload = data.get("payload", {})
        self.last_action = payload
        return payload

    # ── Door Lock / Unlock ──────────────────────────────────────────

    async def lock(self, vehicle_id: str) -> dict:
        vk = self.find_vehicle_key(vehicle_id)
        data = await self._get("rems/door/lock", vehicle_key=vk)
        payload = data.get("payload", {})
        self.last_action = payload
        return payload

    async def unlock(self, vehicle_id: str) -> dict:
        vk = self.find_vehicle_key(vehicle_id)
        data = await self._get("rems/door/unlock", vehicle_key=vk)
        payload = data.get("payload", {})
        self.last_action = payload
        return payload

    # ── Climate Control ─────────────────────────────────────────────

    async def start_climate(
        self,
        vehicle_id: str,
        set_temp: int = 72,
        defrost: bool = False,
        climate: bool = True,
        heating: bool = False,
        steering_wheel_heat: int = 0,
        duration: int | None = None,
        driver_seat: SeatSetting = SeatSetting.OFF,
        passenger_seat: SeatSetting = SeatSetting.OFF,
        left_rear_seat: SeatSetting = SeatSetting.OFF,
        right_rear_seat: SeatSetting = SeatSetting.OFF,
    ) -> dict:
        vk = self.find_vehicle_key(vehicle_id)

        remote_climate: dict[str, Any] = {
            "airCtrl": climate,
            "airTemp": {"unit": 1, "value": str(set_temp)},
            "defrost": defrost,
            "heatingAccessory": {
                "rearWindow": int(heating),
                "sideMirror": int(heating),
                "steeringWheel": 1 if steering_wheel_heat > 0 else int(heating),
                "steeringWheelStep": steering_wheel_heat,
            },
        }

        if duration is not None:
            remote_climate["ignitionOnDuration"] = {
                "unit": 4,
                "value": duration,
            }

        any_seat = any(
            s != SeatSetting.OFF
            for s in [driver_seat, passenger_seat, left_rear_seat, right_rear_seat]
        )
        if any_seat:
            remote_climate["heatVentSeat"] = {
                "driverSeat": _seat_payload(driver_seat),
                "passengerSeat": _seat_payload(passenger_seat),
                "rearLeftSeat": _seat_payload(left_rear_seat),
                "rearRightSeat": _seat_payload(right_rear_seat),
            }

        data = await self._post(
            "rems/start", {"remoteClimate": remote_climate}, vehicle_key=vk
        )
        payload = data.get("payload", {})
        self.last_action = payload
        return payload

    async def stop_climate(self, vehicle_id: str) -> dict:
        vk = self.find_vehicle_key(vehicle_id)
        data = await self._get("rems/stop", vehicle_key=vk)
        payload = data.get("payload", {})
        self.last_action = payload
        return payload

    # ── Charging ────────────────────────────────────────────────────

    async def start_charge(self, vehicle_id: str) -> dict:
        vk = self.find_vehicle_key(vehicle_id)
        data = await self._post(
            "evc/charge", {"chargeRatio": 100}, vehicle_key=vk
        )
        payload = data.get("payload", {})
        self.last_action = payload
        return payload

    async def stop_charge(self, vehicle_id: str) -> dict:
        vk = self.find_vehicle_key(vehicle_id)
        data = await self._get("evc/cancel", vehicle_key=vk)
        payload = data.get("payload", {})
        self.last_action = payload
        return payload

    async def set_charge_limits(
        self, vehicle_id: str, ac_limit: int = 90, dc_limit: int = 90
    ) -> dict:
        vk = self.find_vehicle_key(vehicle_id)
        body = {
            "targetSOClist": [
                {"plugType": 0, "targetSOClevel": dc_limit},
                {"plugType": 1, "targetSOClevel": ac_limit},
            ]
        }
        data = await self._post("evc/sts", body, vehicle_key=vk)
        payload = data.get("payload", {})
        return payload

    # ── Action Status ───────────────────────────────────────────────

    async def check_last_action_finished(self, vehicle_id: str) -> bool:
        """Check if the last remote command has completed."""
        if not self.last_action:
            return True
        vk = self.find_vehicle_key(vehicle_id)
        xid = self.last_action.get("xid")
        if not xid:
            return True
        data = await self._post("cmm/gts", {"xid": xid}, vehicle_key=vk)
        payload = data.get("payload", {})
        return all(v == 0 for v in payload.values())

    # ── Session Persistence ─────────────────────────────────────────

    def save_session(self, path: str | Path, encryption_key: bytes | None = None):
        import os

        data = {
            "device_id": self.device_id,
            "refresh_token": self.refresh_token,
            "session_id": self.session_id,
        }
        p = Path(path)
        plaintext = json.dumps(data)
        if encryption_key:
            from cryptography.fernet import Fernet
            payload = Fernet(encryption_key).encrypt(plaintext.encode()).decode()
            # Wrap in a single-key JSON so load_session can detect encryption
            content = json.dumps({"enc": payload})
        else:
            content = plaintext
        p.write_text(content)
        try:
            os.chmod(p, 0o600)
        except OSError as e:
            logger.warning(
                "Could not set file permissions on %s: %s "
                "(session file may be readable by other users)",
                path, e,
            )
        logger.info("Session saved to %s (encrypted=%s)", path, bool(encryption_key))

    @classmethod
    def load_session(
        cls,
        path: str | Path,
        username: str,
        password: str,
        encryption_key: bytes | None = None,
    ) -> "KiaClient":
        """Create a client with a persisted session if the file exists."""
        p = Path(path)
        device_id = None
        refresh_token = None
        session_id = None
        if p.exists():
            raw = json.loads(p.read_text())
            if "enc" in raw:
                if encryption_key:
                    from cryptography.fernet import Fernet
                    try:
                        plaintext = Fernet(encryption_key).decrypt(raw["enc"].encode()).decode()
                        raw = json.loads(plaintext)
                    except Exception as e:
                        logger.warning("Could not decrypt session file %s: %s — ignoring", path, e)
                        raw = {}
                else:
                    logger.warning("Session file %s is encrypted but no key provided — ignoring", path)
                    raw = {}
            device_id = raw.get("device_id")
            refresh_token = raw.get("refresh_token")
            session_id = raw.get("session_id")
            logger.info("Loaded session from %s (sid=%s)", path, bool(session_id))
        client = cls(
            username=username,
            password=password,
            device_id=device_id,
            refresh_token=refresh_token,
        )
        if session_id:
            client.session_id = session_id
        return client
