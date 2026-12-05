"""Account module for CatLink."""

from asyncio import TimeoutError
import base64
import datetime
import hashlib
import time

from aiohttp import ClientConnectorError, ClientError
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import padding

from homeassistant.const import CONF_DEVICES, CONF_PASSWORD, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import aiohttp_client
from homeassistant.helpers.storage import Store

from ..const import (
    _LOGGER,
    CONF_API_BASE,
    CONF_LANGUAGE,
    CONF_PHONE,
    CONF_PHONE_IAC,
    CONF_SCAN_INTERVAL,
    CONF_UPDATE_INTERVAL,
    DEFAULT_API_BASE,
    DOMAIN,
    RSA_PUBLIC_KEY,
    SCAN_INTERVAL,
    SIGN_KEY,
)
from ..helpers import Helper


class Account:
    """Account class for CatLink integration."""

    def __init__(self, hass: HomeAssistant, config: dict) -> None:
        """Initialize the account."""
        self._config = config
        self.hass = hass
        self.http = aiohttp_client.async_create_clientsession(hass, auto_cleanup=False)

    def close(self) -> None:
        """Release the session without closing HA's shared connector."""
        self.http.detach()

    def get_config(self, key, default=None) -> str:
        """Return the config of the account."""
        val = self._config.get(key)
        if val is not None:
            return val
        domain_data = self.hass.data.get(DOMAIN) or {}
        global_config = domain_data.get("config") or {}
        return global_config.get(key, default)

    @property
    def phone(self) -> str:
        """Return the phone of the account."""
        return self._config.get(CONF_PHONE)

    @property
    def password(self) -> str:
        """Return the password of the account."""
        pwd = self._config.get(CONF_PASSWORD)
        if len(pwd) <= 16:
            pwd = self.encrypt_password(pwd)
        return pwd

    @property
    def uid(self):
        """Return the unique id of the account."""
        return f"{self._config.get(CONF_PHONE_IAC)}-{self.phone}"

    @property
    def token(self) -> str:
        """Return the token of the account."""
        return self._config.get(CONF_TOKEN) or ""

    @property
    def update_interval(self) -> datetime.timedelta:
        """Return the update interval of the account. Default is 1 minute."""
        interval = (
            self.get_config(CONF_UPDATE_INTERVAL)
            or self.get_config(CONF_SCAN_INTERVAL)
            or SCAN_INTERVAL
        )
        return Helper.calculate_update_interval(interval)

    def api_url(self, api="") -> str:
        """Return the full url of the api."""
        if api[:6] == "https:" or api[:5] == "http:":
            return api
        bas = self.get_config(CONF_API_BASE) or DEFAULT_API_BASE
        return f"{bas.rstrip('/')}/{api.lstrip('/')}"

    async def request(self, api, pms=None, method="GET", **kwargs) -> dict:
        """Request the api."""
        retried = kwargs.pop("_retried", False)
        retry_auth = kwargs.pop("_retry_auth", True)
        # Never mutate the caller's parameters or reuse an old signature.
        original_method = method.upper()
        original_params = dict(pms or {})
        for key in ("sign", "noncestr", CONF_TOKEN):
            original_params.pop(key, None)
        method = original_method
        url = self.api_url(api)
        kws = {
            "timeout": 60,
            "headers": {
                "language": self.get_config(CONF_LANGUAGE, "en_US"),
                "User-Agent": "CATLINK/4.1.5 (iPhone; iOS 26.2.1; Scale/3.00)",
                "app_version": "4.1.5",
                "system_version": "26.2.1",
                "token": self.token,
            },
        }
        kws.update(kwargs)
        pms = original_params.copy()
        pms["noncestr"] = int(time.time() * 1000)
        if self.token:
            pms[CONF_TOKEN] = self.token
        pms["sign"] = self.params_sign(pms)
        if method in ["GET"]:
            kws["params"] = pms
        elif method in ["POST_GET"]:
            method = "POST"
            kws["params"] = pms
        else:
            kws["data"] = pms
        try:
            req = await self.http.request(method, url, **kws)
            result = await req.json() or {}
            if not isinstance(result, dict):
                _LOGGER.warning("Invalid CATLINK API response")
                return {}
            code = result.get("returnCode")
            _LOGGER.debug(
                "CATLINK API response: %s (code %s)",
                method,
                code if isinstance(code, int) else "unknown",
            )

            # Retry a rejected session once with fresh credentials and signature.
            # A login request must never recursively trigger another login.
            if code == 1002 and retry_auth and not retried and not api.startswith("login/"):
                _LOGGER.info("CATLINK session expired; attempting re-login")
                if await self.async_login():
                    return await self.request(
                        api, original_params, original_method, _retried=True, **kwargs
                    )

            return result
        except (ClientConnectorError, TimeoutError) as exc:  # noqa: UP041
            _LOGGER.error("CATLINK API request failed (%s)", type(exc).__name__)
        return {}

    async def async_login(self) -> bool:
        """Login the account."""
        pms = {
            "platform": "ANDROID",
            "password": self.password,
        }
        is_email = "@" in str(self.phone)
        if is_email:
            pms["email"] = str(self.phone)
        else:
            pms["internationalCode"] = self._config.get(CONF_PHONE_IAC)
            pms["mobile"] = str(self.phone)
        self._config.update(
            {
                CONF_TOKEN: None,
            }
        )
        endpoint = "login/email" if is_email else "login/password"
        rsp = await self.request(endpoint, pms, "POST")
        data = rsp.get("data")
        tok = data.get("token") if isinstance(data, dict) else None
        if not isinstance(tok, str) or not tok or rsp.get("returnCode", 0) != 0:
            _LOGGER.error("CATLINK authentication failed")
            return False
        self._config.update(
            {
                CONF_TOKEN: tok,
            }
        )
        await self.async_check_auth(True)
        return True

    async def async_check_auth(self, save=False) -> dict:
        """Check the auth of the account."""
        fnm = f"{DOMAIN}/auth-{self.uid}.json"
        sto = Store(self.hass, 1, fnm)
        old = await sto.async_load() or {}
        if save:
            cfg = {
                CONF_PHONE: self.phone,
                CONF_TOKEN: self.token,
            }
            if cfg.get(CONF_TOKEN) == old.get(CONF_TOKEN):
                cfg["update_at"] = old.get("update_at")
            else:
                cfg["update_at"] = f"{datetime.datetime.today()}"
            await sto.async_save(cfg)
            return cfg
        if old.get(CONF_TOKEN):
            self._config.update(
                {
                    CONF_TOKEN: old.get(CONF_TOKEN),
                }
            )
        else:
            await self.async_login()
        return old

    async def get_devices(self) -> list:
        """Get the devices of the account."""
        if not self.token:
            if not await self.async_login():
                raise HomeAssistantError("CATLINK device discovery authentication failed")

        refreshed = False
        empty_response = False
        for api in (
            "token/device/union/sortedListV2",
            "token/device/union/list/sorted",
            "token/device/list",
        ):
            # Keep one authentication retry across all discovery endpoints.
            try:
                rsp = await self.request(api, {"type": "NONE"}, _retried=True)
            except (ClientError, ValueError):
                continue
            if isinstance(rsp, dict) and rsp.get("returnCode") == 1002:
                if refreshed or not await self.async_login():
                    raise HomeAssistantError(
                        "CATLINK device discovery authentication failed"
                    )
                refreshed = True
                try:
                    rsp = await self.request(api, {"type": "NONE"}, _retried=True)
                except (ClientError, ValueError):
                    continue
                if isinstance(rsp, dict) and rsp.get("returnCode") == 1002:
                    raise HomeAssistantError(
                        "CATLINK device discovery authentication failed"
                    )

            if not isinstance(rsp, dict) or rsp.get("returnCode") != 0:
                continue
            devices = self._devices_from_data(rsp.get("data"))
            if devices is None:
                continue
            if devices:
                return devices
            empty_response = True

        if empty_response:
            return []
        raise HomeAssistantError("Unable to retrieve CATLINK devices")

    @staticmethod
    def _devices_from_data(data) -> list | None:
        """Read current and legacy lists, preserving unknown device types."""
        if isinstance(data, dict):
            data = data.get(CONF_DEVICES)
            if isinstance(data, dict):
                data = data.get("records")
        if not isinstance(data, list):
            return None

        devices = []
        for item in data:
            if not isinstance(item, dict):
                continue
            device = dict(item)
            online = device.get("onlineStatus")
            if isinstance(online, bool):
                device["online"] = online
            elif online in ("ONLINE", "OFFLINE"):
                device["online"] = online == "ONLINE"
            elif device.get("online") in ("ONLINE", "OFFLINE"):
                device["online"] = device["online"] == "ONLINE"
            devices.append(device)
        if data and not devices:
            return None
        return devices

    async def get_cats(self, timezone_id: str | None = None) -> list:
        """Get the cats of the account."""
        if not self.token:
            if not await self.async_login():
                return []
        api = "token/pet/health/v3/cats"
        params: dict[str, str] = {}
        if timezone_id:
            params["timezoneId"] = timezone_id
        rsp = await self.request(api, params)
        eno = rsp.get("returnCode", 0)
        if eno == 1002:  # Illegal token
            if await self.async_login():
                rsp = await self.request(api, params)
        cats = rsp.get("data", {}).get("cats") or []
        if not cats:
            _LOGGER.warning("CATLINK returned no cat records")
        return cats

    async def get_cat_summary_simple(
        self,
        pet_id: str,
        date: str,
        timezone_id: str | None,
        sport: int = 1,
    ) -> dict:
        """Get a cat summary for a given date."""
        if not self.token:
            if not await self.async_login():
                return {}
        api = "token/pet/health/v3/summarySimple"
        params = {
            "petId": pet_id,
            "date": date,
            "sport": sport,
        }
        if timezone_id:
            params["timezoneId"] = timezone_id
        rsp = await self.request(api, params)
        eno = rsp.get("returnCode", 0)
        if eno == 1002:  # Illegal token
            if await self.async_login():
                rsp = await self.request(api, params)
        return rsp.get("data") or {}

    @staticmethod
    def params_sign(pms: dict) -> str:
        """Sign the params."""
        lst = list(pms.items())
        lst.sort()
        pms = [f"{k}={v}" for k, v in lst]
        pms.append(f"key={SIGN_KEY}")
        pms = "&".join(pms)
        return hashlib.md5(pms.encode()).hexdigest().upper()

    @staticmethod
    def encrypt_password(pwd) -> str:
        """Encrypt the password."""
        pwd = f"{pwd}"
        md5 = hashlib.md5(pwd.encode()).hexdigest().lower()
        sha = hashlib.sha1(md5.encode()).hexdigest().upper()
        pub = serialization.load_der_public_key(
            base64.b64decode(RSA_PUBLIC_KEY), default_backend()
        )
        pad = padding.PKCS1v15()
        return base64.b64encode(pub.encrypt(sha.encode(), pad)).decode()
