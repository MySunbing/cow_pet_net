# -*- coding: utf-8 -*-
"""
草地牛 · 局域网对等网络层（PetNet 复现版）

纯 Python 标准库 + cryptography，不依赖 Qt，可整体拷走复用。
所有回调都在工作线程触发，宿主层（net_ui.py）负责用 Qt 信号转到 UI 线程。

对应《局域网互动技术文档》全部 17 章，关键实现：
  §4  设备号 + ECDSA P-256 证书 + SPKI 指纹 + DPAPI 私钥保护
  §5  房间码 PBKDF2-HMAC-SHA256(120000) → 32B 密钥
  §6  UDP 47000 逐网卡定向广播 + 回环兜底 + HMAC 房间 tag
  §7  TLS 1.3 双向证书（房间 CA）→ hello → 房间码 HMAC 挑战 → AuthResult 互报
  §8  4B len + 1B type + 4B hdrLen + JSON 头 + 原始二进制体，2MB 单帧上限
  §9  三道去重闸门 + 重复链路收敛 + 邻居介绍私网白名单
  §10 大厅/私聊 + 有界去重表
  §11 文件报价 → 明确答复 → 分块 → SHA256 校验，两段式确认制
  §14 Presence 逐台单播（"我对你"的熟悉度每人不同）
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes
import datetime
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import socket
import ssl
import struct
import sys
import tempfile
import threading
import time
import traceback
import uuid
import warnings

warnings.filterwarnings("ignore", category=DeprecationWarning)

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

DISCOVERY_PORT = 47000
DEFAULT_TCP_PORT = 47001
BEACON_INTERVAL = 2.0
NIC_RESCAN_INTERVAL = 15.0
HEARTBEAT_INTERVAL = 60.0
FRAME_MAX = 2 * 1024 * 1024
FILE_MAX = 2 * 1024 ** 3
FILE_CHUNK = 64 * 1024
OFFER_WAIT = 30.0
OFFER_PENDING_TTL = 90.0
ORPHAN_TTL = 60.0
CONNECT_TIMEOUT = 5.0
HANDSHAKE_TIMEOUT = 10.0
FAIL_BACKOFF = 30.0
MAX_HINTS = 128
CHAT_SEEN_MAX = 10000
PBKDF2_ITER = 120_000

P256_ORDER = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551

# 帧类型（与 demo 完全对齐，便于抓包对照）
F_HELLO, F_AUTH, F_PRESENCE, F_CHAT, F_FILE_OFFER, F_FILE_CHUNK = 1, 2, 3, 4, 5, 6
F_FILE_DONE, F_AUTH_RESULT, F_SOCIAL, F_SOCIAL_ACK = 7, 8, 9, 10
F_STICKER, F_HANDOFF, F_NOTE, F_PK, F_FILE_ACCEPT = 11, 12, 13, 14, 15

FRAME_NAMES = {
    F_HELLO: "Hello", F_AUTH: "Auth", F_PRESENCE: "Presence", F_CHAT: "Chat",
    F_FILE_OFFER: "FileOffer", F_FILE_CHUNK: "FileChunk", F_FILE_DONE: "FileDone",
    F_AUTH_RESULT: "AuthResult", F_SOCIAL: "Social", F_SOCIAL_ACK: "SocialAck",
    F_STICKER: "Sticker", F_HANDOFF: "Handoff", F_NOTE: "Note",
    F_PK: "Pk", F_FILE_ACCEPT: "FileAccept",
}

VIRTUAL_HINTS = (
    "vmware", "vmnet", "virtualbox", "vbox", "hyper-v", "vethernet", "default switch",
    "wsl", "docker", "loopback", "npcap", "winpcap", "tap-", "tap adapter",
    "tailscale", "zerotier", "wireguard", "openvpn", "anyconnect", "forticlient",
    "hamachi", "radmin", "ppp", "sangfor", "easyconnect", "clash", "bluetooth",
    "teredo", "isatap", "6to4", "pseudo", "virtual", "vpn",
)


def now() -> float:
    return time.time()


def new_id() -> str:
    return uuid.uuid4().hex


def safe_eq(a: str, b: str) -> bool:
    return hmac.compare_digest(str(a or ""), str(b or ""))


# ---------------------------------------------------------------------------
# §5 房间码
# ---------------------------------------------------------------------------

def derive_room_key(room_code: str) -> bytes:
    """房间码 → 32B 对称密钥。12 万次迭代让低熵口令的离线爆破变贵。"""
    return hashlib.pbkdf2_hmac("sha256", (room_code or "").strip().upper().encode("utf-8"),
                               b"grasscow-room-v1", PBKDF2_ITER, 32)


def beacon_tag(room_key: bytes) -> str:
    """没有房间码的设备连"这个房间存不存在"都探测不出来。"""
    return hmac.new(room_key, b"grasscow-beacon-v2", hashlib.sha256).hexdigest()[:16]


def auth_proof(room_key: bytes, my_dev: str, my_nonce: str,
               peer_dev: str, peer_nonce: str) -> str:
    parts = sorted([f"{my_dev}:{my_nonce}", f"{peer_dev}:{peer_nonce}"])
    data = "grasscow-auth|v1|" + "|".join(parts)
    return hmac.new(room_key, data.encode("utf-8"), hashlib.sha256).hexdigest()


# ---------------------------------------------------------------------------
# §4 身份：设备号 / CA / 设备证书 / DPAPI / 指纹库
# ---------------------------------------------------------------------------

class AuthError(Exception):
    pass


def _dpapi_protect(data: bytes, entropy: bytes) -> bytes | None:
    if sys.platform != "win32":
        return None
    try:
        class BLOB(ctypes.Structure):
            _fields_ = [("cbData", ctypes.wintypes.DWORD),
                        ("pbData", ctypes.POINTER(ctypes.c_ubyte))]
        src = ctypes.create_string_buffer(data, len(data))
        ent = ctypes.create_string_buffer(entropy, len(entropy))
        b_in = BLOB(len(data), ctypes.cast(src, ctypes.POINTER(ctypes.c_ubyte)))
        b_ent = BLOB(len(entropy), ctypes.cast(ent, ctypes.POINTER(ctypes.c_ubyte)))
        b_out = BLOB()
        fn = ctypes.windll.crypt32.CryptProtectData
        fn.argtypes = [ctypes.POINTER(BLOB), ctypes.c_wchar_p, ctypes.POINTER(BLOB),
                       ctypes.c_void_p, ctypes.c_void_p, ctypes.wintypes.DWORD,
                       ctypes.POINTER(BLOB)]
        fn.restype = ctypes.wintypes.BOOL
        if not fn(ctypes.byref(b_in), "GrassCowPet Identity", ctypes.byref(b_ent),
                  None, None, 0, ctypes.byref(b_out)):
            return None
        out = ctypes.string_at(b_out.pbData, b_out.cbData)
        ctypes.windll.kernel32.LocalFree(b_out.pbData)
        return out
    except Exception:
        return None


def _dpapi_unprotect(blob: bytes, entropy: bytes) -> bytes | None:
    if sys.platform != "win32":
        return None
    try:
        class BLOB(ctypes.Structure):
            _fields_ = [("cbData", ctypes.wintypes.DWORD),
                        ("pbData", ctypes.POINTER(ctypes.c_ubyte))]
        src = ctypes.create_string_buffer(blob, len(blob))
        ent = ctypes.create_string_buffer(entropy, len(entropy))
        b_in = BLOB(len(blob), ctypes.cast(src, ctypes.POINTER(ctypes.c_ubyte)))
        b_ent = BLOB(len(entropy), ctypes.cast(ent, ctypes.POINTER(ctypes.c_ubyte)))
        b_out = BLOB()
        fn = ctypes.windll.crypt32.CryptUnprotectData
        fn.argtypes = [ctypes.POINTER(BLOB), ctypes.POINTER(ctypes.c_wchar_p),
                       ctypes.POINTER(BLOB), ctypes.c_void_p, ctypes.c_void_p,
                       ctypes.wintypes.DWORD, ctypes.POINTER(BLOB)]
        fn.restype = ctypes.wintypes.BOOL
        if not fn(ctypes.byref(b_in), None, ctypes.byref(b_ent),
                  None, None, 0, ctypes.byref(b_out)):
            return None
        out = ctypes.string_at(b_out.pbData, b_out.cbData)
        ctypes.windll.kernel32.LocalFree(b_out.pbData)
        return out
    except Exception:
        return None


DPAPI_ENTROPY = b"GrassCowPet/identity/v1"
KEY_MAGIC_DPAPI = b"GCKY01"
KEY_MAGIC_PLAIN = b"GCFL01"


class Identity:
    """一台设备的长期身份。房间码变化时只重签证书，设备号与指纹不变。"""

    def __init__(self, data_dir: str, room_code: str, log=None, allow_pairing=True):
        self.dir = data_dir
        os.makedirs(self.dir, exist_ok=True)
        self.log = log or (lambda s: None)
        self.allow_pairing = allow_pairing
        self.id_path = os.path.join(self.dir, "identity.json")
        self.key_path = os.path.join(self.dir, "device.key")
        self.pin_path = os.path.join(self.dir, "pins.json")
        self.dev = self._load_dev()
        self.key = self._load_key()
        self.fingerprint = self.spki_fingerprint(
            self.key.public_key().public_bytes(serialization.Encoding.DER,
                                               serialization.PublicFormat.SubjectPublicKeyInfo))
        self.pins = self._load_pins()
        self.set_room(room_code)

    # ---- 设备号 ----
    def _load_dev(self) -> str:
        try:
            with open(self.id_path, "r", encoding="utf-8") as f:
                d = json.load(f)
            if d.get("dev") and len(d["dev"]) == 16:
                return d["dev"]
        except Exception:
            pass
        dev = secrets.token_hex(8)
        try:
            with open(self.id_path, "w", encoding="utf-8") as f:
                json.dump({"dev": dev, "created": int(now())}, f)
        except Exception:
            pass
        return dev

    # ---- 设备私钥（DPAPI） ----
    def _load_key(self):
        try:
            if os.path.exists(self.key_path):
                raw = open(self.key_path, "rb").read()
                if raw.startswith(KEY_MAGIC_DPAPI):
                    pem = _dpapi_unprotect(raw[len(KEY_MAGIC_DPAPI):], DPAPI_ENTROPY)
                    if pem:
                        return serialization.load_pem_private_key(pem, password=None)
                    raise ValueError("DPAPI 解不开：文件可能来自其它账户/机器")
                if raw.startswith(KEY_MAGIC_PLAIN):
                    return serialization.load_pem_private_key(
                        raw[len(KEY_MAGIC_PLAIN):], password=None)
        except Exception as e:
            self.log(f"身份文件不可读，将重新生成：{e}")
        key = ec.generate_private_key(ec.SECP256R1())
        pem = key.private_bytes(serialization.Encoding.PEM,
                                serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption())
        blob = _dpapi_protect(pem, DPAPI_ENTROPY)
        magic = KEY_MAGIC_DPAPI if blob else KEY_MAGIC_PLAIN
        payload = blob if blob else pem
        try:
            with open(self.key_path, "wb") as f:
                f.write(magic + payload)
            if not blob and sys.platform != "win32":
                os.chmod(self.key_path, 0o600)
        except Exception:
            pass
        return key

    # ---- 房间 CA：由房间码确定性派生，同房间所有机器得到同一张 CA ----
    def set_room(self, room_code: str):
        self.room_code = (room_code or "").strip().upper()
        self.room_key = derive_room_key(self.room_code)
        self.tag = beacon_tag(self.room_key)
        seed = hashlib.pbkdf2_hmac("sha256", self.room_key, b"grasscow-ca-v1", 1000, 32)
        n = int.from_bytes(seed, "big") % (P256_ORDER - 1) + 1
        self.ca_key = ec.derive_private_key(n, ec.SECP256R1())
        ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "GrassCow Room CA")])
        serial = int.from_bytes(hashlib.sha256(b"grasscow-ca|" + self.room_key).digest()[:16], "big") | 1
        self.ca_cert = (x509.CertificateBuilder()
                        .subject_name(ca_name).issuer_name(ca_name)
                        .public_key(self.ca_key.public_key())
                        .serial_number(serial)
                        .not_valid_before(datetime.datetime(2020, 1, 1))
                        .not_valid_after(datetime.datetime(2045, 1, 1))
                        .add_extension(x509.BasicConstraints(ca=True, path_length=None), True)
                        .add_extension(x509.KeyUsage(
                            digital_signature=True, content_commitment=False,
                            key_encipherment=False, data_encipherment=False,
                            key_agreement=False, key_cert_sign=True, crl_sign=True,
                            encipher_only=False, decipher_only=False), True)
                        .sign(self.ca_key, hashes.SHA256()))
        self.ca_pem = self.ca_cert.public_bytes(serialization.Encoding.PEM).decode()

        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"GrassCow-{self.dev}")])
        self.cert = (x509.CertificateBuilder()
                     .subject_name(subject).issuer_name(ca_name)
                     .public_key(self.key.public_key())
                     .serial_number(x509.random_serial_number())
                     .not_valid_before(datetime.datetime(2020, 1, 1))
                     .not_valid_after(datetime.datetime(2045, 1, 1))
                     .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
                     .add_extension(x509.SubjectAlternativeName([x509.DNSName(self.dev)]), False)
                     .add_extension(x509.ExtendedKeyUsage([
                         ExtendedKeyUsageOID.SERVER_AUTH, ExtendedKeyUsageOID.CLIENT_AUTH]), False)
                     .add_extension(x509.KeyUsage(
                         digital_signature=True, content_commitment=False,
                         key_encipherment=False, data_encipherment=False,
                         key_agreement=False, key_cert_sign=False, crl_sign=False,
                         encipher_only=False, decipher_only=False), True)
                     .sign(self.ca_key, hashes.SHA256()))
        self.cert_pem = self.cert.public_bytes(serialization.Encoding.PEM).decode()
        self.key_pem = self.key.private_bytes(serialization.Encoding.PEM,
                                              serialization.PrivateFormat.PKCS8,
                                              serialization.NoEncryption()).decode()
        self.cert_der = self.cert.public_bytes(serialization.Encoding.DER)

    @staticmethod
    def spki_fingerprint(spki: bytes) -> str:
        return hashlib.sha256(spki).hexdigest()

    @staticmethod
    def pretty_fingerprint(fp: str) -> str:
        return "-".join(fp[:16][i:i + 4].upper() for i in range(0, 16, 4))

    # ---- 指纹库 TOFU ----
    def _load_pins(self) -> dict:
        try:
            with open(self.pin_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def check_pin(self, dev: str, fp: str):
        pin = self.pins.get(dev)
        if pin and not safe_eq(pin, fp):
            return False, "对方证书指纹变了（可能重装了程序或存在中间人）"
        if not pin and not self.allow_pairing:
            return False, "对方关闭了新设备配对"
        return True, ""

    def commit_pin(self, dev: str, fp: str):
        """只有双方 AuthResult 都认可后才写，避免单边信任。"""
        if self.pins.get(dev) != fp:
            self.pins[dev] = fp
            try:
                with open(self.pin_path, "w", encoding="utf-8") as f:
                    json.dump(self.pins, f, indent=2)
            except Exception:
                pass

    def forget_pin(self, dev: str):
        self.pins.pop(dev, None)
        try:
            with open(self.pin_path, "w", encoding="utf-8") as f:
                json.dump(self.pins, f, indent=2)
        except Exception:
            pass

    # ---- TLS 上下文 ----
    def tls_context(self, server: bool) -> ssl.SSLContext:
        proto = ssl.PROTOCOL_TLS_SERVER if server else ssl.PROTOCOL_TLS_CLIENT
        ctx = ssl.SSLContext(proto)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        ctx.maximum_version = ssl.TLSVersion.TLSv1_3
        ctx.check_hostname = False          # 身份由应用层按设备号裁决
        ctx.verify_mode = ssl.CERT_REQUIRED
        ctx.load_verify_locations(cadata=self.ca_pem)
        cert_file = key_file = None
        try:
            fd, cert_file = tempfile.mkstemp(prefix="gccert", suffix=".pem")
            os.close(fd)
            with open(cert_file, "w", encoding="ascii") as f:
                f.write(self.cert_pem + "\n" + self.key_pem)
            ctx.load_cert_chain(certfile=cert_file)
        finally:
            if cert_file and os.path.exists(cert_file):
                try:
                    os.unlink(cert_file)
                except Exception:
                    pass
            if key_file and os.path.exists(key_file):
                try:
                    os.unlink(key_file)
                except Exception:
                    pass
        return ctx


# ---------------------------------------------------------------------------
# §8 帧协议
# ---------------------------------------------------------------------------

def encode_frame(ftype: int, header: dict, payload: bytes = b"") -> bytes:
    hb = json.dumps(header or {}, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    total = 1 + 4 + len(hb) + len(payload)
    return (struct.pack(">I", total) + bytes([ftype]) +
            struct.pack(">I", len(hb)) + hb + payload)


def recv_exact(sock, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(min(65536, n - len(buf)))
        if not chunk:
            return b""
        buf.extend(chunk)
    return bytes(buf)


def read_frame(sock):
    """返回 (type, header dict, payload bytes)；连接关闭返回 None。"""
    head = recv_exact(sock, 4)
    if len(head) < 4:
        return None
    total = struct.unpack(">I", head)[0]
    if total <= 0 or total > FRAME_MAX:
        raise ValueError(f"非法帧长度 {total}")
    body = recv_exact(sock, total)
    if len(body) < total:
        return None
    ftype = body[0]
    hdr_len = struct.unpack(">I", body[1:5])[0]
    if hdr_len > total - 5:
        raise ValueError("帧头长度越界")
    try:
        header = json.loads(body[5:5 + hdr_len].decode("utf-8")) if hdr_len else {}
    except Exception:
        header = {}
    return ftype, header, body[5 + hdr_len:]


# ---------------------------------------------------------------------------
# §6 网卡枚举（GetAdaptersInfo，纯标准库）
# ---------------------------------------------------------------------------

def _get_adapters_info():
    """返回 [(name, desc, type, [(ip, mask), ...])]。仅 Windows；其它平台返回 []。"""
    if sys.platform != "win32":
        return []
    try:
        class IP_ADDR_STRING(ctypes.Structure):
            pass
        IP_ADDR_STRING._fields_ = [
            ("Next", ctypes.POINTER(IP_ADDR_STRING)),
            ("IpAddress", ctypes.c_char * 16),
            ("IpMask", ctypes.c_char * 16),
            ("Context", ctypes.wintypes.DWORD),
        ]

        class IP_ADAPTER_INFO(ctypes.Structure):
            pass
        IP_ADAPTER_INFO._fields_ = [
            ("Next", ctypes.POINTER(IP_ADAPTER_INFO)),
            ("ComboIndex", ctypes.wintypes.DWORD),
            ("AdapterName", ctypes.c_char * 260),
            ("Description", ctypes.c_char * 132),
            ("AddressLength", ctypes.c_uint),
            ("Address", ctypes.c_ubyte * 8),
            ("Index", ctypes.wintypes.DWORD),
            ("Type", ctypes.c_uint),
            ("DhcpEnabled", ctypes.c_uint),
            ("CurrentIpAddress", ctypes.POINTER(IP_ADDR_STRING)),
            ("IpAddressList", IP_ADDR_STRING),
            ("GatewayList", IP_ADDR_STRING),
            ("DhcpServer", IP_ADDR_STRING),
            ("HaveWins", ctypes.wintypes.BOOL),
            ("PrimaryWinsServer", IP_ADDR_STRING),
            ("SecondaryWinsServer", IP_ADDR_STRING),
            ("LeaseObtained", ctypes.c_int64),
            ("LeaseExpires", ctypes.c_int64),
        ]
        iphlpapi = ctypes.windll.iphlpapi
        size = ctypes.wintypes.ULONG(0)
        iphlpapi.GetAdaptersInfo(None, ctypes.byref(size))
        if not size.value:
            return []
        buf = ctypes.create_string_buffer(size.value)
        rc = iphlpapi.GetAdaptersInfo(ctypes.cast(buf, ctypes.POINTER(IP_ADAPTER_INFO)),
                                      ctypes.byref(size))
        if rc != 0:
            return []
        out = []
        p = ctypes.cast(buf, ctypes.POINTER(IP_ADAPTER_INFO))
        seen = 0
        while p and seen < 128:
            a = p.contents
            name = a.AdapterName.decode("gbk", "ignore")
            desc = a.Description.decode("gbk", "ignore")
            ips = []
            q = ctypes.pointer(a.IpAddressList)
            k = 0
            while q and k < 32:
                ip = q.contents.IpAddress.decode("ascii", "ignore").strip("\x00")
                mask = q.contents.IpMask.decode("ascii", "ignore").strip("\x00")
                if ip and ip != "0.0.0.0":
                    ips.append((ip, mask))
                nxt = q.contents.Next
                if not nxt:
                    break
                q = nxt
                k += 1
            out.append((name, desc, a.Type, ips))
            p = a.Next
            seen += 1
        return out
    except Exception:
        return []


def is_virtual(name: str, desc: str, ntype: int = 0) -> bool:
    if ntype in (53, 24, 23, 0):     # Tunnel / Loopback / PPP / Unknown
        return True
    hay = f"{name} {desc}".lower()
    return any(h in hay for h in VIRTUAL_HINTS)


def is_link_local(ip: str) -> bool:
    return ip.startswith("169.254.")


def calc_broadcast(ip: str, mask: str) -> str | None:
    try:
        a = struct.unpack(">I", socket.inet_aton(ip))[0]
        m = struct.unpack(">I", socket.inet_aton(mask))[0]
        bits = bin(m).count("1")
        if bits < 1 or bits >= 31 or m == 0:
            return None
        bc = a | (~m & 0xFFFFFFFF)
        return socket.inet_ntoa(struct.pack(">I", bc))
    except Exception:
        return None


def host_targets() -> list[dict]:
    """逐网卡定向广播目标；没有真实网卡时退一步用所有非回环 IPv4。"""
    real, fallback = [], []
    for name, desc, ntype, ips in _get_adapters_info():
        for ip, mask in ips:
            if ip.startswith("127.") or is_link_local(ip):
                continue
            bc = calc_broadcast(ip, mask)
            if not bc:
                continue
            item = {"iface": desc or name, "ip": ip, "mask": mask,
                    "broadcast": bc, "virtual": is_virtual(name, desc, ntype)}
            fallback.append(item)
            if not item["virtual"]:
                real.append(item)
    return real if real else fallback


def describe_nics() -> list[dict]:
    out = []
    for name, desc, ntype, ips in _get_adapters_info():
        virt = is_virtual(name, desc, ntype)
        bcs = []
        for ip, mask in ips:
            bc = calc_broadcast(ip, mask)
            bcs.append(f"{ip}/{mask}" + (f" → {bc}" if bc else ""))
        usable = bool(bcs) and not virt and any(
            not ip.startswith("127.") and not is_link_local(ip) for ip, _ in ips)
        out.append({"name": desc or name, "type": str(ntype),
                    "addresses": "，".join(bcs) or "—", "used": usable,
                    "note": ("虚拟/隧道网卡，已跳过" if virt else
                             "没有可用 IPv4" if not bcs else
                             "只有链路本地地址，广播无效" if not usable else "参与广播")})
    return sorted(out, key=lambda x: (not x["used"], x["name"]))


def is_routable(addr: str) -> bool:
    """邻居介绍的地址白名单：私网 / 回环 / CGNAT / 链路本地。"""
    try:
        ip = ipaddress.IPv4Address(addr.split("%")[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local:
            return True
        return ipaddress.IPv4Network("100.64.0.0/10").supernet_of(
            ipaddress.IPv4Network(f"{ip}/32"))
    except Exception:
        return False


# ---------------------------------------------------------------------------
# §6 UDP 发现
# ---------------------------------------------------------------------------

class Discovery(threading.Thread):
    def __init__(self, dev: str, nick: str, tcp_port: int, room_key: bytes,
                 on_beacon, log=None, port: int = DISCOVERY_PORT,
                 extra_loopback_ports: list[int] | None = None):
        super().__init__(daemon=True, name="Discovery")
        self.dev, self.nick, self.tcp_port = dev, nick, tcp_port
        self.room_key = room_key
        self.on_beacon = on_beacon
        self.log = log or (lambda s: None)
        self.port = port
        self.extra_ports = [p for p in (extra_loopback_ports or []) if p != port]
        self.stop_evt = threading.Event()
        self.sock = None
        self.targets: list[dict] = []
        self._targets_at = 0.0
        self._failures: set[str] = set()

    def _bind(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            try:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            except Exception:
                pass
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        if sys.platform == "win32":
            try:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 0)
            except Exception:
                pass
        s.bind(("0.0.0.0", self.port))
        s.settimeout(0.5)
        return s

    def run(self):
        try:
            self.sock = self._bind()
        except Exception as e:
            self.log(f"UDP 发现端口 {self.port} 绑定失败：{e}")
            return
        self._refresh(True)
        t = threading.Thread(target=self._recv_loop, daemon=True, name="DiscoveryRecv")
        t.start()
        while not self.stop_evt.is_set():
            self._refresh(False)
            payload = json.dumps({
                "V": "2", "Dev": self.dev, "Nick": self.nick,
                "Port": self.tcp_port, "Tag": beacon_tag(self.room_key),
            }, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            if self.targets:
                for t2 in self.targets:
                    self._send(payload, t2["broadcast"], self.port, t2["iface"])
            else:
                self._send(payload, "255.255.255.255", self.port, "全网广播")
            # 回环永远发一份：同机多实例、以及 AP 隔离环境下也不至于失联
            for p in [self.port] + self.extra_ports:
                self._send(payload, "127.0.0.1", p, f"loopback:{p}")
            self.stop_evt.wait(BEACON_INTERVAL)

    def _refresh(self, force: bool):
        if not force and now() - self._targets_at < NIC_RESCAN_INTERVAL:
            return
        old = {t["broadcast"] for t in self.targets}
        self.targets = host_targets()
        self._targets_at = now()
        new = {t["broadcast"] for t in self.targets}
        if force or old != new:
            if not self.targets:
                self.log("没有找到可用物理网卡，退回 255.255.255.255")
            else:
                self.log("广播去向：" + "；".join(
                    f'{t["iface"]} {t["ip"]} → {t["broadcast"]}' for t in self.targets))

    def _send(self, payload: bytes, addr: str, port: int, tag: str):
        try:
            self.sock.sendto(payload, (addr, port))
            self._failures.discard(tag)
        except Exception as e:
            if tag not in self._failures:
                self._failures.add(tag)
                self.log(f"发往 {tag} 失败：{e}")

    def _recv_loop(self):
        while not self.stop_evt.is_set():
            try:
                data, ep = self.sock.recvfrom(65535)
            except socket.timeout:
                continue
            except Exception:
                break
            try:
                d = json.loads(data.decode("utf-8"))
                if d.get("V") != "2" or not d.get("Dev") or d["Dev"] == self.dev:
                    continue
                port = int(d.get("Port", 0))
                if not (0 < port < 65536):
                    continue
                if not safe_eq(d.get("Tag", ""), beacon_tag(self.room_key)):
                    continue          # 房间码不同：连"房间存在"都不暴露
                self.on_beacon({"dev": d["Dev"], "addr": ep[0],
                                "port": port, "nick": d.get("Nick", "")})
            except Exception:
                continue

    def stop(self):
        self.stop_evt.set()
        if self.sock:
            try:
                self.sock.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# 链路
# ---------------------------------------------------------------------------

class Link:
    def __init__(self, sock, dev, nick, port, manual, initiator, fp, addr):
        self.sock = sock
        self.dev = dev
        self.nick = nick
        self.port = port
        self.manual = manual
        self.initiator = initiator
        self.fingerprint = fp
        self.addr = addr
        self.presence: dict = {}
        self.last_seen = now()
        self.ready_at = now()
        self.lock = threading.Lock()
        self.alive = True

    def send(self, ftype: int, header: dict, payload: bytes = b"") -> bool:
        if not self.alive:
            return False
        try:
            frame = encode_frame(ftype, header, payload)
            with self.lock:
                self.sock.sendall(frame)
            return True
        except Exception:
            self.alive = False
            return False

    def close(self):
        self.alive = False
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except Exception:
            pass
        try:
            self.sock.close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# §7 四道关握手（双方对称）
# ---------------------------------------------------------------------------

def _cert_identity_ok(der: bytes, dev: str) -> bool:
    try:
        c = x509.load_der_x509_certificate(der)
        names = []
        try:
            names += c.extensions.get_extension_for_class(
                x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName)
        except Exception:
            pass
        names += [a.value for a in c.subject.get_attributes_for_oid(NameOID.COMMON_NAME)]
        return any(dev in (n or "") for n in names)
    except Exception:
        return False


def do_handshake(sock: ssl.SSLSocket, ident: Identity, nick: str, tcp_port: int,
                 manual: bool, initiator: bool, log) -> Link:
    """TLS 已在 wrap_socket 完成（第①关）；这里走 ②③④。全程 10 秒封顶。"""
    sock.settimeout(HANDSHAKE_TIMEOUT)
    my_nonce = secrets.token_hex(16)
    peer_addr = sock.getpeername()[0]
    send = lambda t, h: sock.sendall(encode_frame(t, h))

    # ② hello：证书 Subject/SAN 必须包含声明的设备号，防冒名
    send(F_HELLO, {"dev": ident.dev, "nick": nick, "nonce": my_nonce,
                   "port": tcp_port, "manual": manual, "v": "2"})
    f = read_frame(sock)
    if not f or f[0] != F_HELLO:
        raise AuthError("没有收到 hello 帧")
    h = f[1]
    peer_dev, peer_nonce = h.get("dev", ""), h.get("nonce", "")
    if not peer_dev or not peer_nonce or peer_dev == ident.dev:
        raise AuthError("对端设备号无效")
    der = sock.getpeercert(binary_form=True)
    if not der or not _cert_identity_ok(der, peer_dev):
        raise AuthError("证书身份与声明的设备号不一致")

    # ③ 房间码 HMAC 挑战：双方 nonce 都进签名，天然防重放
    proof = auth_proof(ident.room_key, ident.dev, my_nonce, peer_dev, peer_nonce)
    send(F_AUTH, {"proof": proof})
    f = read_frame(sock)
    if not f or f[0] != F_AUTH or not safe_eq(f[1].get("proof", ""), proof):
        raise AuthError("认证没通过：房间码不匹配（或对端是中间人）。"
                        "常见原因：① 两边房间码不一致 ② 对方关闭了新设备配对 ③ 对方重装过程序")

    # ④ 指纹固定 + 双向结论互报
    cert = x509.load_der_x509_certificate(der)
    spki = cert.public_key().public_bytes(serialization.Encoding.DER,
                                          serialization.PublicFormat.SubjectPublicKeyInfo)
    fp = Identity.spki_fingerprint(spki)
    ok, reason = ident.check_pin(peer_dev, fp)
    send(F_AUTH_RESULT, {"ok": ok, "reason": reason})
    f = read_frame(sock)
    if not f or f[0] != F_AUTH_RESULT or not f[1].get("ok") or not ok:
        raise AuthError(f"认证没通过：{reason or '对方拒绝了本次连接'}（房间码不匹配 / 关了配对 / 对方重装）")
    ident.commit_pin(peer_dev, fp)     # 双方都认可后才登记，避免单边信任

    sock.settimeout(None)
    link = Link(sock, peer_dev, h.get("nick", peer_dev[:6]),
                int(h.get("port", tcp_port)), bool(h.get("manual")) or manual,
                initiator, fp, peer_addr)
    log(f"链路就绪 {peer_dev[:6]}（{h.get('nick', '')}）指纹 {Identity.pretty_fingerprint(fp)}")
    return link


# ---------------------------------------------------------------------------
# §9~§14 网状节点
# ---------------------------------------------------------------------------

def safe_filename(name: str) -> str:
    name = os.path.basename(str(name or "").replace("\\", "/"))
    name = re.sub(r'[<>:"|?*\x00-\x1f]', "_", name).strip(" .")
    return (name or "received_file")[:120]


def unique_path(directory: str, name: str) -> str:
    base, ext = os.path.splitext(name)
    p, i = os.path.join(directory, name), 1
    while os.path.exists(p):
        p = os.path.join(directory, f"{base} ({i}){ext}")
        i += 1
    return p


class PetNetNode:
    """全网状对等节点。所有公开方法线程安全；handlers 里的回调在工作线程执行。"""

    def __init__(self, data_dir: str, room_code: str, nick: str,
                 tcp_port: int = DEFAULT_TCP_PORT, recv_dir: str | None = None,
                 discovery_port: int = DISCOVERY_PORT, extra_loopback_ports=None,
                 allow_pairing: bool = True, handlers: dict | None = None, log=None):
        self.data_dir = data_dir
        self.room_code = (room_code or "").strip().upper()
        self.nick = nick or socket.gethostname()
        self.tcp_port = int(tcp_port)
        self.discovery_port = int(discovery_port)
        self.extra_loopback_ports = extra_loopback_ports
        self.recv_dir = recv_dir or os.path.join(data_dir, "downloads")
        os.makedirs(self.recv_dir, exist_ok=True)
        self.handlers = handlers or {}
        self.log = log or (lambda s: None)
        self.identity = Identity(data_dir, self.room_code, log=self.log,
                                 allow_pairing=allow_pairing)
        self.dev = self.identity.dev

        self.lock = threading.RLock()
        self.links: dict[str, Link] = {}
        self._connecting: set[str] = set()
        self._failed_until: dict[str, float] = {}
        self._addr_cache: dict[str, tuple] = {}
        self._seen_chat: set[str] = set()
        self._out_offers: dict[str, dict] = {}
        self._in_offers: dict[str, dict] = {}
        self._in_files: dict[str, dict] = {}
        self._blocked: set[str] = set()
        self._manual_targets: list[tuple] = []
        self.stop_evt = threading.Event()
        self._listener: socket.socket | None = None
        self._threads: list[threading.Thread] = []
        self._presence_at = 0.0
        self.running = False

    # ---------------- 生命周期 ----------------
    def start(self) -> bool:
        with self.lock:
            if self.running:
                return True
            self.stop_evt.clear()
            try:
                self._listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                self._listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                self._listener.bind(("0.0.0.0", self.tcp_port))
                self._listener.listen(128)     # backlog：N 台同时上线不拒绝
                self._listener.settimeout(0.5)
            except Exception as e:
                self.log(f"TCP 监听 {self.tcp_port} 失败：{e}")
                return False
            self.running = True
        self._spawn(self._accept_loop, "NetAccept")
        self.discovery = Discovery(self.dev, self.nick, self.tcp_port,
                                   self.identity.room_key, self._on_beacon,
                                   self.log, self.discovery_port,
                                   self.extra_loopback_ports)
        self.discovery.start()
        self._spawn(self._housekeeping, "NetHousekeeping")
        self.log(f"节点已启动：设备 {self.dev[:6]}，房间 {self.room_code or '(空)'}，"
                 f"TCP {self.tcp_port}，UDP {self.discovery_port}")
        return True

    def stop(self):
        if not self.running:
            return
        self.running = False
        self.stop_evt.set()
        try:
            if self.discovery:
                self.discovery.stop()
        except Exception:
            pass
        if self._listener:
            try:
                self._listener.close()
            except Exception:
                pass
        with self.lock:
            links = list(self.links.values())
            self.links.clear()
        for l in links:
            l.close()
        for t in self._threads:
            if t.is_alive() and t is not threading.current_thread():
                t.join(timeout=1.2)
        self.log("节点已停止")

    def _spawn(self, fn, name, args=()):
        t = threading.Thread(target=fn, args=args, daemon=True, name=name)
        t.start()
        self._threads.append(t)
        return t

    def _cb(self, name, *args, **kw):
        fn = self.handlers.get(name)
        if fn:
            try:
                return fn(*args, **kw)
            except Exception as e:
                self.log(f"回调 {name} 异常：{e}\n{traceback.format_exc()}")
        return None

    # ---------------- 连接管理 ----------------
    def _accept_loop(self):
        while not self.stop_evt.is_set():
            try:
                raw, addr = self._listener.accept()
            except socket.timeout:
                continue
            except Exception:
                break
            self._spawn(self._inbound, "Inbound", (raw, addr))

    def _inbound(self, raw: socket.socket, addr):
        sock = None
        try:
            raw.settimeout(HANDSHAKE_TIMEOUT)
            ctx = self.identity.tls_context(server=True)
            sock = ctx.wrap_socket(raw, server_side=True)
            link = do_handshake(sock, self.identity, self.nick, self.tcp_port,
                                False, False, self.log)
            self._register(link)
            self._reader(link)
        except Exception as e:
            self.log(f"入站连接 {addr[0]} 失败：{e}")
            try:
                (sock or raw).close()
            except Exception:
                pass

    def _on_beacon(self, b: dict):
        dev, addr, port = b["dev"], b["addr"], b["port"]
        with self.lock:
            self._addr_cache[dev] = (addr, port, now(), b.get("nick", ""))
        if b.get("nick"):
            self._cb("on_seen", dev, b["nick"])
        self._maybe_connect(dev, addr, port, b.get("nick", ""))

    def _maybe_connect(self, dev: str, addr: str, port: int,
                       nick: str = "", manual: bool = False):
        if not dev or dev == self.dev or not self.running:
            return
        if not (0 < int(port) < 65536):
            return
        with self.lock:
            if dev in self.links or dev in self._connecting:
                return                                        # 闸门 2：原子闸门
            if not manual and self.dev >= dev:
                return                                        # 闸门 1：设备号小的一方发起
            if self._failed_until.get(dev, 0) > now():
                return                                        # 闸门 3：失败退避
            self._connecting.add(dev)
        self._spawn(self._connect_worker, "Connect", (dev, addr, int(port), nick, manual))

    def _connect_worker(self, dev, addr, port, nick, manual):
        raw = sock = None
        try:
            raw = socket.create_connection((addr, port), timeout=CONNECT_TIMEOUT)
            raw.settimeout(HANDSHAKE_TIMEOUT)
            ctx = self.identity.tls_context(server=False)
            sock = ctx.wrap_socket(raw)
            link = do_handshake(sock, self.identity, self.nick, self.tcp_port,
                                manual, True, self.log)
            link.manual = link.manual or manual
            self._register(link)
            self._reader(link)
        except Exception as e:
            with self.lock:
                self._failed_until[dev] = now() + FAIL_BACKOFF
            self.log(f"连接 {dev[:6]}@{addr}:{port} 失败：{e}")
            self._cb("on_connect_failed", dev, str(e))
            try:
                (sock or raw).close()
            except Exception:
                pass
        finally:
            with self.lock:
                self._connecting.discard(dev)

    def connect_manual(self, addr: str, port: int) -> bool:
        """用户手填 IP 直连：绕过设备号规则，且登记时手动链路优先。"""
        if not is_routable(addr):
            self.log(f"拒绝非私网地址 {addr}")
            return False
        with self.lock:
            self._manual_targets.append((addr, int(port)))
        self._spawn(self._manual_worker, "ManualConnect", (addr, int(port)))
        return True

    def _manual_worker(self, addr, port):
        raw = sock = None
        try:
            raw = socket.create_connection((addr, port), timeout=CONNECT_TIMEOUT)
            raw.settimeout(HANDSHAKE_TIMEOUT)
            sock = self.identity.tls_context(server=False).wrap_socket(raw)
            # 手动链路需要先知道对方设备号：用 hello 的精简探测在 do_handshake 内完成
            link = do_handshake(sock, self.identity, self.nick, self.tcp_port,
                                True, True, self.log)
            self._register(link)
            self._reader(link)
        except Exception as e:
            self.log(f"手动直连 {addr}:{port} 失败：{e}")
            self._cb("on_connect_failed", "", str(e))
            try:
                (sock or raw).close()
            except Exception:
                pass

    def _register(self, link: Link) -> bool:
        """重复链路收敛：手动 > 自动；同级按设备号规则保留一条。"""
        with self.lock:
            old = self.links.get(link.dev)
            if old:
                keep_new = False
                if link.manual and not old.manual:
                    keep_new = True
                elif old.manual and not link.manual:
                    keep_new = False
                else:
                    prefer_initiator = (self.dev < link.dev)
                    keep_new = (link.initiator == prefer_initiator and
                                old.initiator != prefer_initiator)
                if not keep_new:
                    self.log(f"重复链路已丢弃（{link.dev[:6]}）")
                    link.close()
                    return False
                old.close()
            self.links[link.dev] = link
            self._failed_until.pop(link.dev, None)
        self.log(f"邻居上线：{link.nick}（{link.dev[:6]}）")
        self._cb("on_peer_ready", link.dev, link.nick, self.peer_info(link.dev))
        # 上线即 +4 熟悉度，由业务层执行
        self._cb("on_link_established", link.dev)
        self.send_presence(to=link.dev)
        return True

    def _drop(self, link: Link):
        with self.lock:
            if self.links.get(link.dev) is link:
                del self.links[link.dev]
        link.close()
        self.log(f"邻居下线：{link.nick}（{link.dev[:6]}）")
        self._cb("on_peer_lost", link.dev, link.nick)

    def _reader(self, link: Link):
        try:
            while not self.stop_evt.is_set() and link.alive:
                f = read_frame(link.sock)
                if f is None:
                    break
                link.last_seen = now()
                self._dispatch(link, f[0], f[1], f[2])
        except Exception as e:
            if self.running:
                self.log(f"链路 {link.dev[:6]} 读取异常：{e}")
        finally:
            self._drop(link)

    def _housekeeping(self):
        while not self.stop_evt.wait(1.0):
            try:
                t = now()
                if t - self._presence_at >= HEARTBEAT_INTERVAL:
                    self._presence_at = t
                    self.send_presence()
                self._cleanup_files(t)
                self._cb("on_tick")
            except Exception as e:
                self.log(f"维护线程异常：{e}")

    # ---------------- 发送 ----------------
    def send(self, dev: str, ftype: int, header: dict, payload: bytes = b"") -> bool:
        with self.lock:
            l = self.links.get(dev)
        return bool(l and l.send(ftype, header, payload))

    def broadcast(self, ftype: int, header: dict, payload: bytes = b"") -> int:
        with self.lock:
            links = list(self.links.values())
        return sum(1 for l in links if l.send(ftype, header, payload))

    def links_snapshot(self) -> list[Link]:
        with self.lock:
            return list(self.links.values())

    def peers(self) -> list[dict]:
        out = []
        for l in self.links_snapshot():
            out.append(self.peer_info(l.dev))
        return out

    def peer_info(self, dev: str) -> dict:
        with self.lock:
            l = self.links.get(dev)
        if not l:
            return {"dev": dev, "nick": "", "online": False, "addr": "",
                    "level": 1, "title": "", "familiarity": 0, "stars": 0,
                    "manual": False, "blocked": dev in self._blocked}
        p = l.presence or {}
        fam = float(self._cb("familiarity_for", dev) or 0.0)
        from cowlevel import stars
        return {
            "dev": dev, "nick": l.nick or p.get("nick", ""), "online": True,
            "addr": l.addr, "port": l.port, "manual": l.manual,
            "level": int(p.get("level", 1)), "title": p.get("title", ""),
            "pet_name": p.get("pet_name", ""), "mood": p.get("mood", ""),
            "skin": p.get("skin", "cow"), "coat": p.get("coat", ""),
            "their_familiarity": float(p.get("familiarity", 0.0)),
            "familiarity": fam, "stars": stars(fam),
            "online_secs": int(now() - l.ready_at),
            "blocked": dev in self._blocked,
            "fingerprint": Identity.pretty_fingerprint(l.fingerprint),
        }

    def send_presence(self, to: str | None = None):
        """Presence 必须逐台单播：Familiarity 是"我对你"的值，每人不同。"""
        targets = [to] if to else [l.dev for l in self.links_snapshot()]
        with self.lock:
            known = [{"dev": l.dev, "addr": l.addr, "port": l.port}
                     for l in self.links.values()][:MAX_HINTS]
        for dev in targets:
            info = self._cb("presence_for", dev) or {}
            h = {"nick": self.nick, "pet_name": info.get("pet_name", "草地牛"),
                 "species": "GrassMoo", "level": int(info.get("level", 1)),
                 "title": info.get("title", ""),
                 "familiarity": float(info.get("familiarity", 0.0)),
                 "mood": info.get("mood", ""), "coat": info.get("coat", "草地奶牛"),
                 "skin": info.get("skin", "cow"),
                 "ear": "圆耳", "accessories": info.get("accessories", []),
                 "known": known, "ts": int(now()), "dev": self.dev}
            self.send(dev, F_PRESENCE, h)

    def send_chat(self, text: str, to: str = "") -> dict:
        h = {"id": new_id(), "from": self.dev, "to": to or "",
             "nick": self.nick, "text": str(text or "")[:2000], "ts": int(now())}
        if to:
            self.send(to, F_CHAT, h)
        else:
            self.broadcast(F_CHAT, h)
        return h

    def send_sticker(self, sticker: str, text: str = "", to: str = ""):
        h = {"id": new_id(), "from": self.dev, "nick": self.nick,
             "sticker": sticker, "text": text, "to": to, "ts": int(now())}
        (self.send(to, F_STICKER, h) if to else self.broadcast(F_STICKER, h))
        return h

    def send_note(self, text: str, to: str):
        h = {"id": new_id(), "from": self.dev, "from_nick": self.nick,
             "to": to, "text": str(text)[:1000], "ts": int(now())}
        self.send(to, F_NOTE, h)
        return h

    def send_social(self, action: str, to: str, food_id: str | None = None):
        h = {"id": new_id(), "from": self.dev, "from_nick": self.nick,
             "action": action, "food": food_id or "", "ts": int(now())}
        self.send(to, F_SOCIAL, h)
        return h

    def send_handoff(self, kind: str, to: str, epoch: int, snapshot: dict | None = None,
                     reason: str = "", stay_seconds: float = 0, pet_id: str = ""):
        h = {"kind": kind, "from": self.dev, "from_nick": self.nick,
             "epoch": int(epoch), "pet_id": pet_id or self.dev,
             "reason": reason, "stay": float(stay_seconds),
             "snapshot": snapshot or {}, "ts": int(now())}
        self.send(to, F_HANDOFF, h)
        return h

    def send_pk(self, phase: str, to: str, payload: dict):
        h = dict(payload)
        h.update({"phase": phase, "from": self.dev, "from_nick": self.nick,
                  "ts": int(now())})
        self.send(to, F_PK, h)
        return h

    def set_blocked(self, dev: str, blocked: bool):
        with self.lock:
            if blocked:
                self._blocked.add(dev)
            else:
                self._blocked.discard(dev)

    def is_blocked(self, dev: str) -> bool:
        with self.lock:
            return dev in self._blocked

    # ---------------- 帧分派 ----------------
    def _dispatch(self, link: Link, ftype: int, h: dict, payload: bytes):
        dev = link.dev
        if ftype == F_PRESENCE:
            link.presence = h
            if h.get("nick"):
                link.nick = h["nick"]
            for hint in (h.get("known") or [])[:MAX_HINTS]:
                a, p = hint.get("addr", ""), int(hint.get("port", 0))
                if (is_routable(a) and hint.get("dev") != self.dev and
                        0 < p < 65536):
                    self._maybe_connect(hint.get("dev", ""), a, p)
            self._cb("on_presence", dev, h)
            return

        if ftype == F_CHAT:
            to = h.get("to", "")
            if to and to != self.dev:
                return          # 收到"发给别人"的私聊一律丢弃，代码级保证私密
            mid = h.get("id", "")
            with self.lock:
                if mid in self._seen_chat:
                    return
                self._seen_chat.add(mid)
                if len(self._seen_chat) > CHAT_SEEN_MAX:
                    self._seen_chat.clear()
            self._cb("on_chat", dev, h)
            return

        if ftype == F_STICKER:
            self._cb("on_sticker", dev, h)
        elif ftype == F_NOTE:
            if h.get("to") and h["to"] != self.dev:
                return
            self._cb("on_note", dev, h)
        elif ftype == F_SOCIAL:
            # 权威端跑数值，A 只显示回执，绝不本地改数值
            ack = self._cb("on_social", dev, h) or {"ok": False, "message": "对方没有响应"}
            self.send(dev, F_SOCIAL_ACK, {"id": h.get("id", ""), **ack})
        elif ftype == F_SOCIAL_ACK:
            self._cb("on_social_ack", dev, h)
        elif ftype == F_HANDOFF:
            self._cb("on_handoff", dev, h)
        elif ftype == F_PK:
            self._cb("on_pk", dev, h)
        elif ftype == F_FILE_OFFER:
            self._on_file_offer(dev, h)
        elif ftype == F_FILE_ACCEPT:
            self._on_file_accept(dev, h)
        elif ftype == F_FILE_CHUNK:
            self._on_file_chunk(dev, h, payload)
        elif ftype == F_FILE_DONE:
            self._on_file_done(dev, h)
        elif ftype in (F_HELLO, F_AUTH, F_AUTH_RESULT):
            pass
        else:
            self.log(f"忽略未知帧类型 {ftype}（向前兼容）")

    # ---------------- §11 文件传输：两段式确认制 ----------------
    def send_file(self, path: str, to: str | None = None, progress=None):
        """异步发送。每个目标独立 tid，一台拒绝不牵连其它机器。"""
        if not os.path.isfile(path):
            self._cb("on_file_error", "", "文件不存在")
            return []
        size = os.path.getsize(path)
        if size <= 0 or size > FILE_MAX:
            self._cb("on_file_error", "", "文件大小不合法（上限 2GB）")
            return []
        digest = hashlib.sha256()
        with open(path, "rb") as f:
            while True:
                b = f.read(1024 * 1024)
                if not b:
                    break
                digest.update(b)
        sha = digest.hexdigest()
        targets = [to] if to else [l.dev for l in self.links_snapshot()]
        tids = []
        for dev in targets:
            tid = new_id()
            tids.append(tid)
            self._spawn(self._send_one_file, "FileSend",
                        (tid, dev, path, size, sha, progress))
        return tids

    def _send_one_file(self, tid, dev, path, size, sha, progress):
        ev = threading.Event()
        with self.lock:
            self._out_offers[tid] = {"ev": ev, "accept": False, "at": now(),
                                    "dev": dev, "path": path, "size": size}
        self.send(dev, F_FILE_OFFER, {
            "tid": tid, "name": os.path.basename(path), "size": size,
            "sha256": sha, "from": self.dev, "from_nick": self.nick,
        })
        ok = ev.wait(OFFER_WAIT)
        with self.lock:
            st = self._out_offers.pop(tid, {})
        if not ok or not st.get("accept"):
            # 明确作废：否则对方很久后才点"接收"，会建一个永远写不满的 .part
            self.send(dev, F_FILE_DONE, {"tid": tid, "ok": False,
                                         "error": "对方未确认接收（超时或拒绝）"})
            self._cb("on_file_error", dev, "对方未确认接收（超时或拒绝）")
            return
        sent = 0
        try:
            with open(path, "rb") as f:
                while sent < size:
                    b = f.read(FILE_CHUNK)
                    if not b:
                        break
                    if not self.send(dev, F_FILE_CHUNK, {"tid": tid, "off": sent}, b):
                        raise IOError("链路中断")
                    sent += len(b)
                    if progress:
                        progress(tid, sent, size, dev)
            self.send(dev, F_FILE_DONE, {"tid": tid, "ok": sent == size,
                                         "error": "" if sent == size else "发送中断"})
            self._cb("on_file_sent", dev, path, sent)
        except Exception as e:
            self.send(dev, F_FILE_DONE, {"tid": tid, "ok": False, "error": str(e)})
            self._cb("on_file_error", dev, str(e))

    def _on_file_offer(self, dev, h):
        size = int(h.get("size", 0))
        if size <= 0 or size > FILE_MAX:
            self.send(dev, F_FILE_ACCEPT, {"tid": h.get("tid", ""),
                                           "accept": False, "reason": "文件大小不合法"})
            return
        if self.is_blocked(dev):
            self.send(dev, F_FILE_ACCEPT, {"tid": h.get("tid", ""),
                                           "accept": False, "reason": "对方把你设成了不接客"})
            return
        tid = h.get("tid", "")
        policy = self._cb("file_policy", dev, h) or "ask"
        if policy == "reject":
            self.send(dev, F_FILE_ACCEPT, {"tid": tid, "accept": False, "reason": "用户拒绝接收"})
            return
        if policy == "accept":
            self._accept_offer(dev, h)
            return
        # Ask：没有 UI 订阅就直接拒 —— 比静默收下安全
        if "on_file_offer" not in self.handlers:
            self.send(dev, F_FILE_ACCEPT, {"tid": tid, "accept": False,
                                           "reason": "对方没有开启文件接收"})
            return
        with self.lock:
            self._in_offers[tid] = {"h": h, "dev": dev, "at": now()}
        self._cb("on_file_offer", dev, h)
        self._spawn(self._offer_expiry, "OfferExpiry", (tid,))

    def _offer_expiry(self, tid):
        time.sleep(OFFER_PENDING_TTL)
        with self.lock:
            st = self._in_offers.pop(tid, None)
        if st:
            self.send(st["dev"], F_FILE_ACCEPT, {
                "tid": tid, "accept": False, "reason": "报价已过期（90 秒未确认）"})
            self._cb("on_offer_expired", tid)

    def respond_file_offer(self, tid: str, accept: bool,
                           save_path: str | None = None) -> bool:
        """确认接收；save_path 由用户在「另存为」里挑，None 用默认接收目录。"""
        with self.lock:
            st = self._in_offers.pop(tid, None)
        if not st:
            return False
        if not accept:
            self.send(st["dev"], F_FILE_ACCEPT, {"tid": tid, "accept": False,
                                                 "reason": "用户拒绝接收"})
            return True
        return self._accept_offer(st["dev"], st["h"], save_path)

    def _accept_offer(self, dev, h, save_path: str | None = None) -> bool:
        tid = h.get("tid", "")
        name = safe_filename(h.get("name", ""))
        if save_path:
            try:
                path = os.path.abspath(save_path)
                folder = os.path.dirname(path)
                if folder:
                    os.makedirs(folder, exist_ok=True)
            except Exception as e:
                self.send(dev, F_FILE_ACCEPT, {"tid": tid, "accept": False,
                                               "reason": f"保存位置不可用：{e}"})
                return False
        else:
            path = unique_path(self.recv_dir, name)
        try:
            f = open(path + ".part", "wb")
        except Exception as e:
            self.send(dev, F_FILE_ACCEPT, {"tid": tid, "accept": False,
                                           "reason": f"无法写入：{e}"})
            return False
        with self.lock:
            self._in_files[tid] = {
                "path": path, "part": path + ".part", "f": f, "dev": dev,
                "size": int(h.get("size", 0)), "sha": h.get("sha256", ""),
                "received": 0, "hash": hashlib.sha256(), "at": now(),
                "name": name,
            }
        # 先回执再收数据
        self.send(dev, F_FILE_ACCEPT, {"tid": tid, "accept": True})
        self._cb("on_file_started", tid, name, int(h.get("size", 0)))
        return True

    def _on_file_accept(self, dev, h):
        with self.lock:
            st = self._out_offers.get(h.get("tid", ""))
        if st:
            st["accept"] = bool(h.get("accept"))
            st["ev"].set()

    def _on_file_chunk(self, dev, h, payload):
        with self.lock:
            st = self._in_files.get(h.get("tid", ""))
        if not st or st["dev"] != dev:
            return
        off = int(h.get("off", -1))
        if off != st["received"]:                 # 严格顺序，防乱序写坏文件
            self.send(dev, F_FILE_DONE, {"tid": h.get("tid", ""), "ok": False,
                                         "error": "文件块偏移不连续"})
            self._abort_incoming(h.get("tid", ""))
            return
        if st["received"] + len(payload) > st["size"]:
            self._abort_incoming(h.get("tid", ""))
            return
        try:
            st["f"].write(payload)
            st["hash"].update(payload)
            st["received"] += len(payload)
            st["at"] = now()
            done = st["received"], st["size"]
        except Exception:
            self._abort_incoming(h.get("tid", ""))
            return
        self._cb("on_file_progress", h.get("tid", ""), done[0], done[1])

    def _on_file_done(self, dev, h):
        tid = h.get("tid", "")
        with self.lock:
            st = self._in_files.pop(tid, None)
            pending = self._in_offers.pop(tid, None)
        if pending and not h.get("ok"):
            self._cb("on_offer_expired", tid)
        if not st:
            return
        ok = bool(h.get("ok"))
        try:
            st["f"].close()
        except Exception:
            ok = False
        if ok and st["received"] == st["size"] and safe_eq(
                st["hash"].hexdigest(), st["sha"]):
            try:
                os.replace(st["part"], st["path"])
                self._cb("on_file_received", dev, st["path"], st["name"], st["size"])
                return
            except Exception as e:
                self.log(f"文件落盘失败：{e}")
        else:
            self.log(f"文件校验失败：{st['name']}（{st['received']}/{st['size']}）")
            self._cb("on_file_error", dev, h.get("error") or "文件校验失败，已丢弃")
        try:
            if os.path.exists(st["part"]):
                os.remove(st["part"])
        except Exception:
            pass

    def _abort_incoming(self, tid):
        with self.lock:
            st = self._in_files.pop(tid, None)
        if not st:
            return
        try:
            st["f"].close()
            os.remove(st["part"])
        except Exception:
            pass
        self._cb("on_file_error", st["dev"], "文件传输中止")

    def _cleanup_files(self, t):
        dead = []
        with self.lock:
            for tid, st in self._in_files.items():
                if t - st["at"] > ORPHAN_TTL:
                    dead.append(tid)
        for tid in dead:
            self._abort_incoming(tid)

    def diagnostics(self) -> dict:
        nics = describe_nics()
        return {
            "dev": self.dev, "nick": self.nick,
            "fingerprint": Identity.pretty_fingerprint(self.identity.fingerprint),
            "room": self.room_code, "room_key": self.identity.room_key.hex()[:16],
            "tcp_port": self.tcp_port, "udp_port": self.discovery_port,
            "tls": getattr(self, "_tls_version", "TLS 1.3"),
            "peers": len(self.links), "targets": self.discovery.targets if self.discovery else [],
            "nics": nics, "pins": len(self.identity.pins),
            "recv_dir": self.recv_dir,
        }
