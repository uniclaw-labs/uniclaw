"""Authentication manager with OTP state machine.

Handles the vehicle provider OTP flow asynchronously so that:
1. Login can be triggered (which may require OTP)
2. If OTP is needed, the state is held pending
3. An external caller (e.g. messaging channel via the API) submits the OTP code
4. Login completes and the session is persisted
"""

import asyncio
import contextlib

from uniclaw.errors import AuthError, OtpTimeout
from uniclaw.logging import get_logger

from .client import KiaClient

logger = get_logger(__name__)


class AuthManager:
    def __init__(
        self,
        username: str,
        password: str,
        vehicle_id: str = "",
        token_path: str = "./vehicle_session.json",
        default_notify: str = "EMAIL",
        encryption_key: bytes | None = None,
    ):
        self.vehicle_id = vehicle_id
        self.token_path = token_path
        self.default_notify = default_notify
        self._encryption_key = encryption_key
        self.client = KiaClient.load_session(
            path=token_path,
            username=username,
            password=password,
            encryption_key=encryption_key,
        )
        self._authenticated = False

        # OTP state
        self._otp_pending = False
        self._otp_destination: str | None = None
        self._otp_event = asyncio.Event()
        self._otp_code: str | None = None
        self._login_lock = asyncio.Lock()
        self._login_error: str | None = None

        # OTP brute-force protection
        self._otp_attempts: int = 0
        self._max_otp_attempts: int = 5

    @property
    def otp_pending(self) -> bool:
        return self._otp_pending

    @property
    def otp_destination(self) -> str | None:
        return self._otp_destination

    @property
    def authenticated(self) -> bool:
        return self._authenticated

    @property
    def login_error(self) -> str | None:
        return self._login_error

    async def ensure_authenticated(self) -> bool:
        """Ensure we have an active session. Returns True if ready."""
        if self._authenticated:
            return True

        async with self._login_lock:
            if self._authenticated:
                return True
            try:
                await self._do_login()
                return True
            except AuthError as e:
                self._login_error = str(e)
                logger.error("Auth failed: %s", e)
                return False

    async def _do_login(self):
        """Attempt login. If OTP is needed, send it and wait for the code."""
        self._login_error = None

        # Try using the saved session first (avoids OTP on restart)
        if self.client.session_id:
            try:
                await self._discover_vehicle()
                self._authenticated = True
                logger.info("Resumed with saved session (no OTP needed)")
                return
            except Exception as e:
                logger.info("Saved session expired: %s — trying refresh token", e)
                self.client.session_id = None

        # Try refreshing with the saved refresh token (avoids OTP)
        if self.client.refresh_token:
            refreshed = await self.client.refresh_with_token()
            if refreshed:
                self._authenticated = True
                self._persist()
                await self._discover_vehicle()
                logger.info("Refreshed session via rmtoken (no OTP needed)")
                return
            logger.info("Refresh token didn't work — falling back to password login")

        try:
            payload = await self.client.login_with_password()
        except AuthError as e:
            logger.info("Password login failed: %s — will attempt OTP flow", e)
            payload = {}

        # Check if we got a session (login succeeded without OTP)
        if self.client.session_id:
            self._authenticated = True
            self._persist()
            await self._discover_vehicle()
            logger.info("Login succeeded (no OTP needed)")
            return

        # Check if the API indicated OTP is needed (otpKey in payload)
        if payload.get("otpKey") or self.client.otp_key:
            logger.info("OTP required, sending to %s", self.default_notify)
        else:
            # No session and no OTP hint — try sending OTP anyway
            logger.info("No session obtained, attempting OTP flow via %s", self.default_notify)

        try:
            await self.client.send_otp(self.default_notify)
        except Exception as e:
            raise AuthError(f"Failed to send OTP: {e}") from e

        self._otp_pending = True
        self._otp_destination = self.default_notify
        self._otp_event.clear()
        self._otp_attempts = 0

        logger.info("Waiting for OTP code (5 minute timeout)...")
        try:
            await asyncio.wait_for(self._otp_event.wait(), timeout=300)
        except TimeoutError:
            self._otp_pending = False
            raise OtpTimeout("No OTP code provided within 5 minutes")

        code = self._otp_code
        self._otp_code = None
        self._otp_pending = False

        # Step 1: Verify the OTP — returns sid and rmtoken from headers
        sid, rmtoken = await self.client.verify_otp(code)
        logger.info("OTP verified, completing login...")

        # Step 2: Complete login with sid/rmtoken to get final session
        await self.client.complete_login_with_otp(sid, rmtoken)
        self._authenticated = True
        self._persist()
        await self._discover_vehicle()
        logger.info("Login succeeded (with OTP)")

    async def _discover_vehicle(self):
        """Fetch vehicle list and validate the configured vehicle ID."""
        if self.vehicle_id:
            vehicles = await self.client.get_vehicles()
            logger.info(
                "Found %d vehicle(s): %s",
                len(vehicles),
                [v.get("vehicleIdentifier", "?") for v in vehicles],
            )
        else:
            vehicles = await self.client.get_vehicles()
            logger.info("Vehicles on account: %s", vehicles)

    def submit_otp(self, code: str):
        """Called when the user provides their OTP code."""
        self._otp_attempts += 1
        if self._otp_attempts > self._max_otp_attempts:
            logger.warning(
                "OTP attempt limit exceeded (%d/%d)",
                self._otp_attempts,
                self._max_otp_attempts,
            )
            raise AuthError(
                f"Too many OTP attempts ({self._max_otp_attempts} max). "
                "Request a new OTP by re-triggering login."
            )
        self._otp_code = code
        self._otp_event.set()

    async def refresh_session(self) -> bool:
        """Try to refresh the session using the refresh token.

        Returns True if successful, False if OTP will be needed.
        """
        async with self._login_lock:
            refreshed = await self.client.refresh_with_token()
            if refreshed:
                self._authenticated = True
                self._persist()
                with contextlib.suppress(Exception):
                    await self._discover_vehicle()
                logger.info("Session refreshed successfully")
                return True
            logger.warning("Session refresh failed — OTP will be needed on next request")
            self._authenticated = False
            return False

    def invalidate(self):
        """Force re-authentication on next request."""
        self._authenticated = False
        self.client.session_id = None

    def _persist(self):
        # Never write Kia session material in plaintext.
        # If no encryption key is available, keep session in-process only.
        if not self._encryption_key:
            logger.warning(
                "Kia session persistence skipped: encryption key unavailable; "
                "session will remain memory-only"
            )
            return
        self.client.save_session(self.token_path, encryption_key=self._encryption_key)

    def get_status(self) -> dict:
        return {
            "authenticated": self._authenticated,
            "otp_pending": self._otp_pending,
            "otp_destination": self._otp_destination,
            "vehicle_id": self.vehicle_id,
            "device_id": self.client.device_id,
            "has_refresh_token": self.client.refresh_token is not None,
            "login_error": self._login_error,
        }
