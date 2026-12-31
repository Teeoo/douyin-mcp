/* Browser-environment stubs for running the production bdms VM bundle outside a browser. */
var console = { log: function () {}, warn: function () {}, error: function () {}, info: function () {} };

var __memStore = function () {
  var m = {};
  return {
    getItem: function (k) { k = String(k); return k in m ? m[k] : null; },
    setItem: function (k, v) { m[String(k)] = String(v); },
    removeItem: function (k) { delete m[String(k)]; },
    clear: function () { m = {}; },
    key: function (i) { var ks = Object.keys(m); return i < ks.length ? ks[i] : null; },
    get length() { return Object.keys(m).length; },
  };
};

var __B64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=";
var atob = function (s) {
  s = String(s).replace(/[^A-Za-z0-9+/]/g, "");
  var out = "";
  for (var i = 0; i < s.length; ) {
    var e1 = __B64.indexOf(s.charAt(i++));
    var e2 = __B64.indexOf(s.charAt(i++));
    var e3 = __B64.indexOf(s.charAt(i++));
    var e4 = __B64.indexOf(s.charAt(i++));
    var x = (e1 << 18) | (e2 << 12) | ((e3 < 0 ? 0 : e3) << 6) | (e4 < 0 ? 0 : e4);
    out += String.fromCharCode((x >> 16) & 255);
    if (e3 >= 0) out += String.fromCharCode((x >> 8) & 255);
    if (e4 >= 0) out += String.fromCharCode(x & 255);
  }
  return out;
};
var btoa = function (s) {
  s = String(s);
  var out = "";
  for (var i = 0; i < s.length; i += 3) {
    var x = (s.charCodeAt(i) << 16) | ((i + 1 < s.length ? s.charCodeAt(i + 1) : 0) << 8) | (i + 2 < s.length ? s.charCodeAt(i + 2) : 0);
    out += __B64.charAt((x >> 18) & 63) + __B64.charAt((x >> 12) & 63);
    out += i + 1 < s.length ? __B64.charAt((x >> 6) & 63) : "=";
    out += i + 2 < s.length ? __B64.charAt(x & 63) : "=";
  }
  return out;
};

var __env = (typeof __ENV__ !== "undefined" && __ENV__) ? __ENV__ : {
  ua: "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/161.0.0.0 Safari/537.36",
  lang: "zh-CN", langs: ["zh-CN", "zh"],
  width: 1440, height: 960, cores: 20, mem: 32, touch: 10,
  availWidth: 1440, availHeight: 912,
  plugins: { length: 5 },
  uad: {
    brands: [{ brand: "Not?A_Brand", version: "99" }, { brand: "Chromium", version: "161" }, { brand: "Google Chrome", version: "161" }],
    mobile: false, platform: "Windows",
  },
};
var __major = (/Chrome\/(\d+)/.exec(__env.ua) || ["", "161"])[1];

var screen = {
  width: __env.width, height: __env.height,
  availWidth: __env.availWidth, availHeight: __env.availHeight,
  colorDepth: 24, pixelDepth: 24, availLeft: 0, availTop: 0,
  sizeWidth: __env.width, sizeHeight: __env.height,
};
var location = {
  href: "https://www.douyin.com/jingxuan", search: "", pathname: "/jingxuan",
  origin: "https://www.douyin.com", host: "www.douyin.com", hostname: "www.douyin.com",
  protocol: "https:", port: "", ancestorOrigins: {},
};
var navigator = {
  userAgent: __env.ua, platform: "Win32", language: __env.lang, languages: __env.langs,
  hardwareConcurrency: __env.cores, deviceMemory: __env.mem,
  appVersion: "5.0", appName: "Netscape", product: "Gecko",
  webdriver: false, maxTouchPoints: __env.touch, cookieEnabled: true,
  plugins: __env.plugins, mimeTypes: { length: 2 },
  vendorSubs: undefined, connection: { effectiveType: "4g", downlink: 10, rtt: 50 },
  userAgentData: __env.uad,
};
var document = {
  cookie: "", referrer: "", title: "", characterSet: "UTF-8", readyState: "complete",
  visibilityState: "visible", hidden: false,
  addEventListener: function () {}, removeEventListener: function () {}, dispatchEvent: function () { return true; },
  createElement: function () {
    return {
      style: {}, setAttribute: function () {}, appendChild: function () {}, removeChild: function () {},
      getContext: function () { return null; }, toDataURL: function () { return ""; },
      classList: { add: function () {}, remove: function () {}, contains: function () { return false; } },
    };
  },
  createEvent: function () { return { initEvent: function () {} }; },
  documentElement: { style: {}, clientWidth: __env.width, clientHeight: __env.height },
  body: { appendChild: function () {}, removeChild: function () {}, style: {} },
  head: { appendChild: function () {} },
  querySelector: function () { return null; }, querySelectorAll: function () { return []; },
  getElementsByTagName: function () { return []; },
  getElementById: function () { return null; },
};
var performance = {
  now: function () { return +new Date() % 100000; },
  timeOrigin: 0, timing: null,
  getEntriesByName: function () { return []; }, getEntriesByType: function () { return []; },
};

function __URLSearchParams(init) {
  var pairs = [];
  var self = this;
  function push(k, v) { pairs.push([String(k), String(v)]); }
  if (typeof init === "string") {
    var q = init.charAt(0) === "?" ? init.slice(1) : init;
    if (q) q.split("&").forEach(function (kv) { if (!kv) return; var i = kv.indexOf("="); if (i < 0) push(decodeURIComponent(kv), ""); else push(decodeURIComponent(kv.slice(0, i)), decodeURIComponent(kv.slice(i + 1).replace(/\+/g, " "))); });
  }
  this.append = function (k, v) { push(k, v); };
  this.get = function (k) { for (var i = 0; i < pairs.length; i++) if (pairs[i][0] === String(k)) return pairs[i][1]; return null; };
  this.getAll = function (k) { return pairs.filter(function (p) { return p[0] === String(k); }).map(function (p) { return p[1]; }); };
  this.has = function (k) { return pairs.some(function (p) { return p[0] === String(k); }); };
  this.delete = function (k) { pairs = pairs.filter(function (p) { return p[0] !== String(k); }); };
  this.set = function (k, v) { var hit = false; pairs = pairs.filter(function (p) { if (p[0] === String(k) && !hit) { hit = true; return false; } return true; }); push(k, v); };
  this.sort = function () { pairs.sort(function (a, b) { return a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0; }); };
  this.forEach = function (cb) { pairs.forEach(function (p) { cb(p[1], p[0]); }); };
  this.keys = function () { return pairs.map(function (p) { return p[0]; }); };
  this.values = function () { return pairs.map(function (p) { return p[1]; }); };
  this.entries = function () { return pairs.map(function (p) { return [p[0], p[1]]; }); };
  this.toString = function () {
    return pairs.map(function (p) { return encodeURIComponent(p[0]) + "=" + encodeURIComponent(p[1]); }).join("&");
  };
  Object.defineProperty(this, "size", { value: pairs.length });
}
function __URL(u) {
  var s = String(u);
  var m = /^([A-Za-z][A-Za-z0-9+.-]*:\/\/)([^/?#]*)([^?#]*)(\?[^#]*)?(#.*)?$/.exec(s) || [];
  this.href = s;
  this.protocol = (m[1] || "").toLowerCase();
  this.host = m[2] || "";
  this.hostname = (m[2] || "").replace(/:\d+$/, "");
  this.port = (/:\d+$/.exec(m[2] || "") || [""])[0].replace(":", "");
  this.pathname = m[3] || "/";
  this.search = m[4] || "";
  this.hash = m[5] || "";
  this.origin = this.protocol + "//" + this.host;
  var sp = new __URLSearchParams(this.search);
  Object.defineProperty(this, "searchParams", {
    get: function () { return sp; },
    set: function (v) { sp = v; },
  });
  this.toString = function () { return this.href; };
}
__URLSearchParams.prototype = {
  append: __URLSearchParams.prototype.append,
};

function __FakeXHR() {
  this.readyState = 0; this.status = 0;
  this.responseText = ""; this.response = ""; this.responseType = "";
  this.withCredentials = false; this.timeout = 0; this.responseURL = "";
  this._h = {};
}
__FakeXHR.prototype.open = function (m, u) { this._m = m; this._u = String(u); this.responseURL = this._u; this._h = {}; this.readyState = 1; };
__FakeXHR.prototype.setRequestHeader = function (k, v) { this._h[k] = v; };
__FakeXHR.prototype.send = function (b) { this.readyState = 4; this.status = 200; this.responseText = "{}"; this.response = "{}"; };
__FakeXHR.prototype.getAllResponseHeaders = function () { return ""; };
__FakeXHR.prototype.getResponseHeader = function () { return null; };
__FakeXHR.prototype.addEventListener = function () {};
__FakeXHR.prototype.removeEventListener = function () {};
__FakeXHR.prototype.abort = function () {};
__FakeXHR.prototype.overrideMimeType = function () {};

var __noopClass = function () {
  function C() { this.observe = function () {}; this.disconnect = function () {}; this.unobserve = function () {}; }
  return C;
};

var window = {
  screen: screen, navigator: navigator, location: location, document: document,
  performance: performance, console: console,
  innerWidth: __env.width, innerHeight: __env.height,
  outerWidth: __env.width, outerHeight: __env.height,
  screenX: 0, screenY: 0, screenLeft: 0, screenTop: 0,
  scrollX: 0, scrollY: 0, pageXOffset: 0, pageYOffset: 0,
  devicePixelRatio: 1, onblur: null, onfocus: null,
  history: { length: 2, pushState: function () {}, replaceState: function () {}, go: function () {}, back: function () {} },
  localStorage: __memStore(), sessionStorage: __memStore(),
  XMLHttpRequest: __FakeXHR,
  URL: __URL, URLSearchParams: __URLSearchParams,
  atob: atob, btoa: btoa,
  setTimeout: typeof setTimeout === "function" ? setTimeout : function (f) { return 1; },
  clearTimeout: typeof clearTimeout === "function" ? clearTimeout : function () {},
  setInterval: typeof setInterval === "function" ? setInterval : function () { return 1; },
  clearInterval: typeof clearInterval === "function" ? clearInterval : function () {},
  queueMicrotask: typeof queueMicrotask === "function" ? queueMicrotask : function (f) { f(); },
  requestAnimationFrame: function (f) {
    if (typeof setTimeout === "function") setTimeout(function () { try { f(+new Date()); } catch (e) {} }, 0);
    return 1;
  },
  cancelAnimationFrame: function () {},
  requestIdleCallback: function (f) { if (typeof setTimeout === "function") setTimeout(function () { try { f({ didTimeout: false, timeRemaining: function () { return 20; } }); } catch (e) {} }, 0); return 1; },
  cancelIdleCallback: function () {},
  matchMedia: function (q) { return { media: q, matches: false, onchange: null, addEventListener: function () {}, removeEventListener: function () {}, addListener: function () {}, removeListener: function () {}, dispatchEvent: function () { return true; } }; },
  getComputedStyle: function () { return { getPropertyValue: function () { return ""; } }; },
  addEventListener: function () {}, removeEventListener: function () {}, dispatchEvent: function () { return true; },
  MutationObserver: __noopClass(), ResizeObserver: __noopClass(), IntersectionObserver: __noopClass(),
  PerformanceObserver: __noopClass(),
  Image: function () { this.width = 0; this.height = 0; this.setAttribute = function () {}; this.addEventListener = function () {}; },
  Event: function (t, o) { this.type = t; for (var k in (o || {})) this[k] = o[k]; },
  CustomEvent: function (t, o) { this.type = t; this.detail = (o || {}).detail; },
  MouseEvent: function (t, o) { this.type = t; for (var k in (o || {})) this[k] = o[k]; },
  KeyboardEvent: function (t, o) { this.type = t; for (var k in (o || {})) this[k] = o[k]; },
  WheelEvent: function (t, o) { this.type = t; for (var k in (o || {})) this[k] = o[k]; },
  PointerEvent: function (t, o) { this.type = t; for (var k in (o || {})) this[k] = o[k]; },
  TouchEvent: function (t, o) { this.type = t; for (var k in (o || {})) this[k] = o[k]; },
  TextDecoder: typeof TextDecoder === "function" ? TextDecoder : function () { return { decode: function () { return ""; } }; },
  TextEncoder: typeof TextEncoder === "function" ? TextEncoder : function () { return { encode: function () { return []; } }; },
  fetch: function () { return Promise.resolve({ ok: true, status: 200, text: function () { return Promise.resolve("{}"); }, json: function () { return Promise.resolve({}); } }); },
  Date: Date, Math: Math, JSON: JSON, Object: Object, Array: Array, String: String, Number: Number,
  RegExp: RegExp, Error: Error, TypeError: TypeError, Promise: Promise, Map: Map, Set: Set,
  parseInt: parseInt, parseFloat: parseFloat, isNaN: isNaN, encodeURIComponent: encodeURIComponent,
  decodeURIComponent: decodeURIComponent, encodeURI: encodeURI, decodeURI: decodeURI,
};
window.window = window;
window.self = window;
window.top = window;
window.parent = window;
window.globalThis = window;
/* the VM resolves globals through globalThis[name], so mirror window onto it */
(function () {
  var g = typeof globalThis !== "undefined" ? globalThis : window;
  for (var k in window) {
    if (g[k] === undefined) { try { g[k] = window[k]; } catch (e) {} }
  }
})();
