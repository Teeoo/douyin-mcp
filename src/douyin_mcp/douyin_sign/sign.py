"""Local a_bogus signing for Douyin web API requests.

Two interchangeable backends, both producing the same V 1.0.1.19-fix.01 family
of signatures (184 or 188 characters -- the length varies intrinsically):

``prod``
    The bundle douyin.com actually serves (``bdms_1.0.1.19_fix.js``), run under
    py_mini_racer against the host stubs in ``prod_env.js``. This is the real
    algorithm; see ``prod_sign`` for how it was recovered and validated.
    Preferred by default.

``port``
    The ByteAcClient port (family of `douyin_sign/a_bogus`), also under
    py_mini_racer. Roughly 25x faster than the VM, and the fallback when the VM
    cannot boot.

The older bundled `douyin.js` (V 1.0.1.5, Chrome-127 era) was stale: it emitted
156-character signatures where the real browser produces 184/188.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs

from py_mini_racer import MiniRacer

from ..capture_defaults import CAPTURED_COMMON_QUERY, CAPTURED_USER_AGENT
from .prod_sign import get_prod_a_bogus

_VENDOR = Path(__file__).resolve().parent

# Browser-environment template; %%ENV_JSON%% is replaced with a double-JSON-
# encoded environment object (a JSON string literal of the env dict).
_ENV_TEMPLATE: str = (_VENDOR / "abogus_env.js").read_text(encoding="utf-8")

# ByteAcClient runtime, in load order.
_SCRIPTS: tuple[str, ...] = tuple(
    (_VENDOR / name).read_text(encoding="utf-8")
    for name in ("abogus_utils.js", "abogus_sm3.js", "abogus_vm.js")
)


def _chrome_major(user_agent: str) -> str:
    match = re.search(r"(?:Chrome|Chromium)/(\d+)", user_agent)
    return match.group(1) if match else "161"


def _browser_environment(user_agent: str = "", params: Optional[dict[str, str]] = None) -> dict:
    """Build the browser environment the ByteAcClient fingerprints.

    Values default to the captured real-browser session (Chrome 161, Win,
    1440x960) and are overridden with anything present in the outgoing common
    query parameters so the signature stays consistent with the request.
    """
    values = dict(CAPTURED_COMMON_QUERY)
    for key, value in (params or {}).items():
        if key in values:
            values[key] = value
    ua = user_agent or CAPTURED_USER_AGENT
    major = _chrome_major(ua)
    width = int(values["screen_width"])
    height = int(values["screen_height"])
    return {
        "ua": ua,
        "lang": values["browser_language"],
        "langs": [values["browser_language"], "en"],
        "width": width,
        "height": height,
        "availWidth": width,
        "availHeight": height - 48,  # Windows taskbar, as captured.
        "cores": int(values["cpu_core_num"]),
        "mem": int(values["device_memory"]),
        "touch": 10,
        "plugins": {"length": 5},
        "uad": {
            "brands": [
                {"brand": "Not?A_Brand", "version": "99"},
                {"brand": "Chromium", "version": major},
                {"brand": "Google Chrome", "version": major},
            ],
            "mobile": False,
            "platform": "Windows",
        },
    }


class DouyinSigner:
    """Singleton wrapper that signs a query string into an a_bogus value."""

    _instance: Optional["DouyinSigner"] = None
    _ctx: Optional[MiniRacer] = None

    @classmethod
    def get_instance(cls) -> "DouyinSigner":
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def _get_context(self, user_agent: str = "", params: Optional[dict[str, str]] = None) -> MiniRacer:
        if self._ctx is None:
            env_json = json.dumps(json.dumps(_browser_environment(user_agent, params),
                                             ensure_ascii=False, separators=(",", ":")))
            ctx = MiniRacer()
            ctx.eval(_ENV_TEMPLATE.replace("%%ENV_JSON%%", env_json))
            for script in _SCRIPTS:
                ctx.eval(script)
            self._ctx = ctx
        return self._ctx

    def sign(self, query_params: str, post_data: str = "", user_agent: str = "") -> str:
        # Fresh context per signature: the query string is embedded in the URL
        # that gets fingerprinted, and a stale runtime state changes output.
        self._ctx = None
        query_values = parse_qs(query_params, keep_blank_values=True)
        params = {key: values[-1] for key, values in query_values.items() if values}
        ctx = self._get_context(user_agent, params)

        def _escape(value: str) -> str:
            return value.replace("\\", "\\\\").replace("'", "\\'")

        js_call = "makeABogus('%s', %s)" % (_escape(query_params), json.dumps(post_data))
        try:
            result = ctx.eval(js_call)
            return result if result else ""
        except Exception as error:
            self._ctx = None
            raise SignError(f"Failed to generate a_bogus signature: {error}") from error

    def reset(self) -> None:
        self._ctx = None


class SignError(Exception):
    pass


#: Environment override selecting the backend: ``auto`` (default), ``prod`` or ``port``.
_BACKEND_ENV = "DOUYIN_SIGN_BACKEND"
_BACKENDS = ("auto", "prod", "port")

#: Which backend served the last signature, how often ``auto`` fell back, and the
#: last failure -- handy when a signature starts being rejected.
_status = {"backend": "", "signer": "", "fallbacks": 0, "last_error": ""}


def _backend() -> str:
    value = os.getenv(_BACKEND_ENV, "auto").strip().lower()
    return value if value in _BACKENDS else "auto"


def signer_status() -> dict:
    """Diagnostics for the most recent :func:`get_a_bogus` call."""
    return dict(_status)


def get_a_bogus(query_params: str, post_data: str = "", user_agent: str = "") -> str:
    """Sign ``query_params`` (already URL-encoded, without a_bogus) and return
    the a_bogus value. ``post_data`` and ``user_agent`` are optional.

    Uses the production bdms VM unless ``DOUYIN_SIGN_BACKEND`` says otherwise;
    with ``auto`` a VM failure falls back to the ported ByteAcClient.
    """
    backend = _backend()
    _status["backend"] = backend
    if backend == "port":
        _status["signer"] = "port"
        return DouyinSigner.get_instance().sign(query_params, post_data, user_agent)
    try:
        signature = get_prod_a_bogus(query_params, post_data, user_agent)
    except Exception as error:
        if backend == "prod":
            _status["signer"] = "prod"
            _status["last_error"] = "%s: %s" % (type(error).__name__, error)
            raise SignError("Failed to generate a_bogus signature: %s" % error) from error
        _status["signer"] = "port"
        _status["fallbacks"] += 1
        _status["last_error"] = "%s: %s" % (type(error).__name__, error)
        return DouyinSigner.get_instance().sign(query_params, post_data, user_agent)
    _status["signer"] = "prod"
    _status["last_error"] = ""
    return signature