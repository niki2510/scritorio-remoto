"""Puente TCP hacia robots AlphaMini que solo ve el agente de un PC remoto.

La Jetson no puede entrar en la Wi-Fi del PC del usuario (otro router, NAT). El agente de ese PC
detecta los AlphaMini de su red por la MAC (sin tocar el puerto 8800) y los anuncia. Aquí se abre
para cada robot una dirección local 127.77.0.N con sus puertos (8800 SDK, 8801 herramientas,
8898 cámara, 8900 micrófono); cada conexión a ella viaja por el Socket.IO del agente hasta el
robot real. Solo escucha en loopback: nada de esto es accesible desde fuera de la Jetson.

Socket.IO puede entregar los eventos en paralelo, así que cada bloque lleva un número de
secuencia y el receptor los reordena.
"""
import ipaddress
import socket
import threading
import time
import uuid

PORTS = (8800, 8801, 8898, 8900)
ADDRESS_PREFIX = "127.77.0."
CHUNK = 32 * 1024


def _valid_robot(item):
    if not isinstance(item, dict):
        return None
    try:
        ip = ipaddress.ip_address(str(item.get("ip", "")))
    except ValueError:
        return None
    mac = str(item.get("mac", "")).lower().replace(":", "-")[:17]
    if not ip.is_private or ip.is_loopback or len(mac) != 17:
        return None
    return {"ip": str(ip), "mac": mac}


class _Conn:
    def __init__(self, conn_id, sock, agent):
        self.id = conn_id
        self.sock = sock
        self.agent = agent
        self.send_seq = 0
        self.recv_seq = 0
        self.pending = {}
        self.lock = threading.Lock()
        self.closed = False


class RobotBridge:
    def __init__(self, emit, log=print):
        self._emit = emit          # emit(evento, datos, sid_del_agente)
        self._log = log
        self._lock = threading.Lock()
        self._robots = {}          # mac → {"agent", "ip", "mac", "bridge", "listeners"}
        self._addresses = {}       # mac → 127.77.0.N (estable mientras corre el servidor)
        self._conns = {}           # id → _Conn

    # --- Robots anunciados por los agentes ---------------------------------------------------
    def update_agent(self, agent, robots):
        robots = [r for r in (_valid_robot(item) for item in (robots or [])[:16]) if r]
        stale = []
        with self._lock:
            macs = {r["mac"] for r in robots}
            for robot in robots:
                entry = self._robots.get(robot["mac"])
                if entry:
                    entry.update(agent=agent, ip=robot["ip"])
                    continue
                address = self._addresses.get(robot["mac"])
                if not address:
                    address = ADDRESS_PREFIX + str(len(self._addresses) + 1)
                    self._addresses[robot["mac"]] = address
                entry = {"agent": agent, "ip": robot["ip"], "mac": robot["mac"], "bridge": address, "listeners": []}
                self._robots[robot["mac"]] = entry
                self._start_listeners(entry)
                self._log(f"Puente AlphaMini: {robot['ip']} ({robot['mac']}) del agente disponible en {address}")
            for mac, entry in list(self._robots.items()):
                if entry["agent"] == agent and mac not in macs:
                    stale.append(self._robots.pop(mac))
        for entry in stale:
            self._stop_listeners(entry)

    def agent_gone(self, agent):
        with self._lock:
            gone = [self._robots.pop(mac) for mac, e in list(self._robots.items()) if e["agent"] == agent]
            conns = [c for c in self._conns.values() if c.agent == agent]
        for entry in gone:
            self._stop_listeners(entry)
        for conn in conns:
            self._close(conn, notify=False)

    def robots_for(self, agent):
        with self._lock:
            return [{"ip": e["ip"], "mac": e["mac"], "bridge": e["bridge"]}
                    for e in self._robots.values() if e["agent"] == agent]

    # --- Escuchas locales ----------------------------------------------------------------------
    def _start_listeners(self, entry):
        for port in PORTS:
            server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                server.bind((entry["bridge"], port))
                server.listen(8)
            except OSError as error:
                self._log(f"Puente AlphaMini: no se pudo escuchar en {entry['bridge']}:{port} ({error})")
                server.close()
                continue
            entry["listeners"].append(server)
            threading.Thread(target=self._accept_loop, args=(entry, server, port), daemon=True,
                             name=f"puente-{entry['bridge']}-{port}").start()

    @staticmethod
    def _stop_listeners(entry):
        for server in entry["listeners"]:
            # En Linux close() no despierta al hilo bloqueado en accept(): shutdown() sí.
            try:
                server.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                server.close()
            except OSError:
                pass
        entry["listeners"] = []

    def _accept_loop(self, entry, server, port):
        while True:
            try:
                sock, _ = server.accept()
            except OSError:
                return
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            with self._lock:
                current = self._robots.get(entry["mac"])
                agent, ip = (current["agent"], current["ip"]) if current else (None, None)
                conn = _Conn(uuid.uuid4().hex, sock, agent)
                if agent:
                    self._conns[conn.id] = conn
            if not agent:
                sock.close()
                continue
            self._emit("robot_bridge_open", {"conn": conn.id, "ip": ip, "port": port}, agent)
            threading.Thread(target=self._read_loop, args=(conn,), daemon=True, name="puente-lectura").start()

    def _read_loop(self, conn):
        while not conn.closed:
            try:
                data = conn.sock.recv(CHUNK)
            except OSError:
                data = b""
            if not data:
                break
            self._emit("robot_bridge_data", {"conn": conn.id, "seq": conn.send_seq, "data": data}, conn.agent)
            conn.send_seq += 1
        self._close(conn, notify=True)

    # --- Eventos del agente --------------------------------------------------------------------
    def on_agent_data(self, agent, message):
        conn = self._get(agent, message)
        if not conn:
            return
        with conn.lock:
            conn.pending[int(message.get("seq", 0))] = bytes(message.get("data") or b"")
            while conn.recv_seq in conn.pending:
                chunk = conn.pending.pop(conn.recv_seq)
                conn.recv_seq += 1
                try:
                    conn.sock.sendall(chunk)
                except OSError:
                    break

    def on_agent_close(self, agent, message):
        conn = self._get(agent, message)
        if not conn:
            return
        # Se espera a que lleguen los bloques que aún estaban en camino.
        total = int(message.get("sent", conn.recv_seq))
        deadline = time.monotonic() + 3
        while conn.recv_seq < total and time.monotonic() < deadline:
            time.sleep(0.02)
        self._close(conn, notify=False)

    def _get(self, agent, message):
        with self._lock:
            conn = self._conns.get(str((message or {}).get("conn", "")))
        return conn if conn and conn.agent == agent else None

    def _close(self, conn, notify):
        with self._lock:
            if conn.closed:
                return
            conn.closed = True
            self._conns.pop(conn.id, None)
        try:
            conn.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        conn.sock.close()
        if notify:
            self._emit("robot_bridge_close", {"conn": conn.id, "sent": conn.send_seq}, conn.agent)
