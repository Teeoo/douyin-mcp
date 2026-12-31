"""``a_bogus`` from the production bdms VM, evaluated through py_mini_racer.

Source of the algorithm
-----------------------
``bdms_1.0.1.19_fix.js`` is byte-for-byte the bundle douyin.com serves at
``https://p-pc-weboff.byteimg.com/tos-cn-i-9r5gewecjs/bdms_1.0.1.19_fix.js``
(147,530 bytes, sha256 ``a0e46f84476d63a1fa57bdcb47223e0e545c6ce0c3dacdd2818180dfa087909e``,
version tag ``V 1.0.1.19-fix.01``). It was recovered from a headful Chrome session
and reverse-engineered with rea-agents plus a disassembler written against the
bundle's own bytecode.

How the bundle signs
--------------------
The bundle is a VM. ``J`` base64-decodes an embedded blob, XOR-decodes and inflates
it into two tables -- ``Z`` (1001 strings) and ``z`` (796 programs) -- and ``D``
turns each program into a closure registered in ``Y``. ``X`` is the interpreter;
globals are resolved through ``globalThis``, which is why the whole thing runs
outside a browser as long as the host stubs in ``prod_env.js`` are in place.

The signer is the closure registered for program **103**. It is what the bundle's
own ``XMLHttpRequest``/``fetch`` hooks call: it reads ``performance.now()``, strips
a ``multipart/form-data`` body, normalises ``navigator.userAgent``, and forwards

    ``(1, 0, 8, uri, body, userAgent, pageId, aid, "1.0.1.19-fi...")``

to program 150 -- the real algorithm -- which returns the ``a_bogus`` string.
Programs 104-115 install the XHR/fetch hooks; 103 is reachable directly, so no
hooking is needed here.

Two source patches expose those internals (see :data:`PATCHES`). They are applied
at load time so the bundled file stays identical to what the CDN serves.

Validation
----------
* Output length lands in the same {184, 188} family as captured browser traffic.
* Per-column character profiles are a subset of the captured ones.
* Live probes (search / detail / profile / hot search / watch-later / self / feed)
  all returned ``status_code == 0`` with this signer.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs

from py_mini_racer import MiniRacer

_VENDOR = Path(__file__).resolve().parent

#: ``J`` builds one export-scope object per call; record them so the VM's own
#: scope table becomes reachable from the host.
_PATCH_J = (
    "function J(t,r,e,n){return Z.length||",
    "function J(t,r,e,n){(window.__jscope=window.__jscope||{})[t]=n;return Z.length||",
)
#: ``D`` is the closure factory; leave its registry ``Y`` on ``window`` so any
#: program can be looked up by index.
_PATCH_D = (
    "return Y.set(t,n),V.set(n,[e,r]),n}",
    "return Y.set(t,n),V.set(n,[e,r]),(window.__Y=Y,n)}",
)
PATCHES = (_PATCH_J, _PATCH_D)

#: Program index of the signing entry point in the VM's program table.
SIGN_PROG = 103
#: ``aid`` / ``pageId`` the bundle is initialised with on douyin.com.
AID = 6383
PAGE_ID = 7571
#: Content type the bundle's own hooks pass for form-encoded requests.
FORM_CONTENT_TYPE = "application/x-www-form-urlencoded"


def _load(name: str) -> str:
    return (_VENDOR / name).read_text(encoding="utf-8", errors="surrogatepass")


def build_src(bundle: Optional[str] = None) -> str:
    """Return the bundle source with the introspection patches applied."""
    src = bundle if bundle is not None else _load("bdms_1.0.1.19_fix.js")
    for old, new in PATCHES:
        if src.count(old) != 1:
            raise ValueError("patch anchor not unique (%d matches): %r" % (src.count(old), old))
        src = src.replace(old, new)
    return src


def _literal(value: str) -> str:
    """A JavaScript string literal.

    JSON escaping is valid JS *and* escapes what a bare single-quoted literal
    cannot: protobuf bodies are full of raw ``0x0A``/``0x0D``/``0x00`` bytes, and
    one of those inside a quote makes the whole ``eval`` fail to parse (which
    py_mini_racer reports as ``Unknown JavaScript error during parse``) instead of
    signing.
    """
    return json.dumps(value, ensure_ascii=True)


def _query_values(query_params: str) -> dict[str, str]:
    parsed = parse_qs(query_params, keep_blank_values=True)
    return {key: values[-1] for key, values in parsed.items() if values}


class ProdSigner:
    """Signs a query string with the production bundle, one fresh VM per call."""

    _instance: Optional["ProdSigner"] = None
    #: Cached, patched bundle source and the host-environment prelude.
    _bundle: Optional[str] = None
    _prelude: Optional[str] = None

    @classmethod
    def get_instance(cls) -> "ProdSigner":
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @classmethod
    def _sources(cls) -> tuple[str, str]:
        if ProdSigner._bundle is None:
            ProdSigner._bundle = build_src()
            ProdSigner._prelude = _load("prod_env.js")
        return ProdSigner._bundle, ProdSigner._prelude or ""

    def sign(self, query_params: str, post_data: str = "", user_agent: str = "",
             environment: Optional[dict] = None,
             content_type: str = FORM_CONTENT_TYPE) -> str:
        """Return the ``a_bogus`` for ``query_params`` (URL-encoded, unsigned)."""
        if environment is None:
            from .sign import _browser_environment
            environment = _browser_environment(user_agent, _query_values(query_params))
        src, prelude = self._sources()
        ctx = MiniRacer()
        ctx.eval("var __ENV__ = "
                 + json.dumps(environment, ensure_ascii=False, separators=(",", ":")) + ";")
        ctx.eval(prelude)
        ctx.eval(src)
        ctx.eval("window.__jscope[0][18].aid = %d; window.__jscope[0][18].pageId = %d;"
                 % (AID, PAGE_ID))
        result = ctx.eval("%s(%s, %s, %s)" % (
            "window.__Y.get(%d)" % SIGN_PROG,
            _literal(query_params), _literal(post_data), _literal(content_type),
        ))
        return result if isinstance(result, str) else ""


def get_prod_a_bogus(query_params: str, post_data: str = "", user_agent: str = "") -> str:
    """Sign ``query_params`` with the production bdms VM."""
    return ProdSigner.get_instance().sign(query_params, post_data, user_agent)