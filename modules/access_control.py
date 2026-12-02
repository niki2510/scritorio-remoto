"""
Control de acceso por IP pública: lista blanca, lista negra y códigos de
verificación de 6 dígitos.

Las listas solo contienen IP públicas. Un equipo de la red local del servidor
(conexión directa desde una IP privada) pertenece a la IP pública del propio
servidor, que siempre está autorizada; un equipo de otra red llega con la IP
pública de esa red, así que autorizarla autoriza a todos sus equipos locales.

En IPv6 cada equipo tiene su propia IP pública y la cambia a menudo, por lo
que se autoriza o bloquea el prefijo /64 (la red completa).
"""
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import threading
import time
import urllib.request

WHITELIST = "whitelist"
BLACKLIST = "blacklist"

MAX_FAILURES = 5
CODE_LIFETIME = 10 * 60
RESEND_COOLDOWN = 60
MAX_CODES_PER_HOUR = 6
MAX_CODES_PER_HOUR_TOTAL = 30   # entre todas las IP: protege el buzón del administrador

_PUBLIC_IP_SERVICES = (
    "https://api.ipify.org",
    "https://ipv4.icanhazip.com",
    "https://checkip.amazonaws.com",
)


class AccessError(ValueError):
    """Error con un mensaje apto para mostrar al usuario."""


def _parse_ip(value):
    try:
        address = ipaddress.ip_address(str(value).strip().split("%", 1)[0])
    except ValueError:
        return None
    return getattr(address, "ipv4_mapped", None) or address


def resolve_client_ip(remote_addr, headers) -> str:
    """IP real del visitante. Las cabeceras de proxy solo se creen cuando la
    conexión viene de este mismo equipo (cloudflared o Nginx locales); desde
    fuera cualquiera podría inventarlas."""
    remote = _parse_ip(remote_addr)
    if remote is None:
        return ""
    if remote.is_loopback:
        forwarded = headers.get("CF-Connecting-IP") or headers.get("X-Forwarded-For", "").split(",")[-1]
        forwarded = forwarded.strip()
        if forwarded:
            address = _parse_ip(forwarded)
            return str(address) if address else ""
    return str(remote)


def public_key(ip):
    """Clave con la que una IP pública figura en las listas; None si es local."""
    address = _parse_ip(ip)
    if address is None or not address.is_global:
        return None
    if address.version == 6:
        return str(ipaddress.ip_network(f"{address}/64", strict=False))
    return str(address)


def is_local(ip) -> bool:
    address = _parse_ip(ip)
    return address is not None and not address.is_global


def normalize_entry(value) -> str:
    text = str(value or "").strip()
    if text.endswith("/64") and ":" in text:
        text = text[:-3]
    key = public_key(text)
    if key is None:
        raise AccessError("Indica una IP pública válida (las IP locales no se admiten en las listas).")
    return key


def detect_public_ip(timeout=6) -> str:
    for url in _PUBLIC_IP_SERVICES:
        try:
            with urllib.request.urlopen(url, timeout=timeout) as response:
                key = public_key(response.read(100).decode("ascii", "ignore"))
        except (OSError, ValueError):
            continue
        if key:
            return key
    return ""


class AccessControl:
    def __init__(self, path, clock=time.time):
        self.path = path
        self.clock = clock
        self.lock = threading.RLock()
        self.challenges = {}     # id -> {key, digest, expires}
        self.sent = {}           # clave IP -> momentos de envío
        self.data = {WHITELIST: {}, BLACKLIST: {}, "failures": {}, "server_ip": ""}
        self._load()

    # -- persistencia ------------------------------------------------------
    def _load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as handle:
                self.data.update(json.load(handle))
        except FileNotFoundError:
            pass
        # Un fichero ilegible debe detener el arranque: ignorarlo vaciaría la lista negra.

    def _save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        temporary = self.path + ".tmp"
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(self.data, handle, indent=2)
        os.chmod(temporary, 0o600)
        os.replace(temporary, self.path)

    # -- consultas ---------------------------------------------------------
    @property
    def server_ip(self) -> str:
        return self.data["server_ip"]

    def is_blocked(self, ip) -> bool:
        key = public_key(ip)
        with self.lock:
            return bool(key) and key != self.server_ip and key in self.data[BLACKLIST]

    def is_whitelisted(self, ip) -> bool:
        key = public_key(ip)
        with self.lock:
            return bool(key) and key in self.data[WHITELIST]

    def permits(self, ip, verification_required) -> bool:
        if self.is_blocked(ip):
            return False
        if not verification_required:
            return True
        return is_local(ip) or self.is_whitelisted(ip)

    def snapshot(self) -> dict:
        with self.lock:
            result = {"server_ip": self.server_ip}
            for name in (WHITELIST, BLACKLIST):
                entries = [{"ip": ip, **info, "server": ip == self.server_ip}
                           for ip, info in self.data[name].items()]
                result[name] = sorted(entries, key=lambda entry: entry.get("added_at", 0), reverse=True)
            return result

    # -- gestión de listas -------------------------------------------------
    def _put(self, name, key, note):
        other = BLACKLIST if name == WHITELIST else WHITELIST
        self.data[other].pop(key, None)
        self.data[name][key] = {"note": str(note)[:100], "added_at": int(self.clock())}
        self.data["failures"].pop(key, None)

    def add(self, name, ip, note="") -> str:
        if name not in (WHITELIST, BLACKLIST):
            raise AccessError("Lista desconocida.")
        key = normalize_entry(ip)
        with self.lock:
            if name == BLACKLIST and key == self.server_ip:
                raise AccessError("No se puede bloquear la IP pública de este servidor.")
            self._put(name, key, note)
            self._save()
        return key

    def remove(self, name, ip) -> None:
        if name not in (WHITELIST, BLACKLIST):
            raise AccessError("Lista desconocida.")
        key = normalize_entry(ip)
        with self.lock:
            if name == WHITELIST and key == self.server_ip:
                raise AccessError("La IP pública de este servidor siempre está autorizada.")
            if self.data[name].pop(key, None) is None:
                raise AccessError("Esa IP no está en la lista.")
            self.data["failures"].pop(key, None)
            self._save()

    def set_server_ip(self, ip) -> bool:
        """Autoriza la IP pública actual del servidor y retira la anterior (con
        IP dinámica, la antigua puede pertenecer ya a otra persona)."""
        key = public_key(ip)
        if not key:
            return False
        with self.lock:
            previous = self.server_ip
            if key == previous and key in self.data[WHITELIST]:
                return False
            if previous and previous != key and self.data[WHITELIST].get(previous, {}).get("auto"):
                self.data[WHITELIST].pop(previous)
            manual = self.data[WHITELIST].get(key)
            if manual is None:
                self._put(WHITELIST, key, "IP pública de este servidor")
                self.data[WHITELIST][key]["auto"] = True
            self.data["server_ip"] = key
            self._save()
        return True

    # -- códigos de verificación -------------------------------------------
    @staticmethod
    def _digest(challenge_id, code):
        return hashlib.sha256(f"{challenge_id}:{code}".encode("utf-8")).hexdigest()

    def create_challenge(self, ip):
        """Devuelve (identificador, código). El código solo debe viajar por correo."""
        key = public_key(ip)
        if not key:
            raise AccessError("Esta conexión no necesita código.")
        now = self.clock()
        with self.lock:
            if key in self.data[BLACKLIST]:
                raise AccessError("Acceso bloqueado.")
            recent = [moment for moment in self.sent.get(key, []) if now - moment < 3600]
            if recent and now - recent[-1] < RESEND_COOLDOWN:
                raise AccessError("Ya se envió un código hace menos de un minuto. Espera antes de pedir otro.")
            if len(recent) >= MAX_CODES_PER_HOUR:
                raise AccessError("Se han pedido demasiados códigos. Inténtalo de nuevo dentro de una hora.")
            if sum(1 for moments in self.sent.values() for moment in moments if now - moment < 3600) \
                    >= MAX_CODES_PER_HOUR_TOTAL:
                raise AccessError("Se han pedido demasiados códigos. Inténtalo de nuevo dentro de una hora.")
            self.sent[key] = recent + [now]
            # Un código nuevo invalida los anteriores de la misma IP.
            self.challenges = {cid: item for cid, item in self.challenges.items()
                               if item["key"] != key and item["expires"] > now}
            challenge_id = secrets.token_urlsafe(24)
            code = f"{secrets.randbelow(1_000_000):06d}"
            self.challenges[challenge_id] = {
                "key": key, "digest": self._digest(challenge_id, code), "expires": now + CODE_LIFETIME,
            }
        return challenge_id, code

    def active_challenge(self, ip):
        """Identificador del código vigente de esa IP, para no enviar otro al recargar."""
        key = public_key(ip)
        with self.lock:
            return next((cid for cid, item in self.challenges.items()
                         if item["key"] == key and item["expires"] > self.clock()), None)

    def discard_challenge(self, challenge_id, ip):
        """Anula un código que no llegó a enviarse, sin penalizar el reintento."""
        with self.lock:
            self.challenges.pop(challenge_id, None)
            moments = self.sent.get(public_key(ip))
            if moments:
                moments.pop()

    def verify(self, challenge_id, ip, code):
        """Devuelve (resultado, intentos restantes). Resultados: ``ok``,
        ``wrong``, ``blocked`` o ``expired``. Los fallos se cuentan por IP y no
        se reinician al pedir un código nuevo ni al reiniciar la aplicación."""
        key = public_key(ip)
        with self.lock:
            if key and key in self.data[BLACKLIST]:
                return "blocked", 0
            challenge = self.challenges.get(challenge_id)
            if not challenge or challenge["key"] != key or challenge["expires"] <= self.clock():
                return "expired", 0
            if hmac.compare_digest(challenge["digest"], self._digest(challenge_id, str(code).strip())):
                self.challenges.pop(challenge_id)
                self._put(WHITELIST, key, "Verificada con código por correo")
                self._save()
                return "ok", 0
            failures = self.data["failures"].get(key, 0) + 1
            if failures >= MAX_FAILURES:
                self.challenges.pop(challenge_id)
                self._put(BLACKLIST, key, f"{MAX_FAILURES} códigos incorrectos")
                self._save()
                return "blocked", 0
            self.data["failures"][key] = failures
            self._save()
            return "wrong", MAX_FAILURES - failures
