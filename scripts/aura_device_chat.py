"""Interactive Turkish client for AURA's opt-in Loopback conversation route."""
from __future__ import annotations

import argparse
from contextlib import closing
import getpass
import http.client
from ipaddress import IPv4Address, IPv4Network
import json
import re
import sys
import warnings

_ROUTE = "/api/device/conversation"
_KEY_HEADER = "X-AURA-Conversation-Token"
_SERVICE_KEY = re.compile(r"aura-chat-[A-Za-z0-9_-]{43}")
_MESSAGE_LIMIT = 4000
_REPLY_LIMIT = 8000
_RESPONSE_BYTES = 64 * 1024
_STATUS_MESSAGES = {
    401: "Sohbet anahtarı kabul edilmedi.",
    403: "Sohbet yalnızca yerel bağlantıda çalışır.",
    404: "Sohbet ucu açık değil. Core ayarlarını kontrol et.",
    413: "Mesaj çok uzun.",
    422: "Mesaj biçimi kabul edilmedi.",
    429: "AURA şu anda meşgul. Biraz sonra tekrar dene.",
    502: "Yanıt modelin çıktı sınırında kesildi.",
    503: "Yerel model kullanılamıyor. Core ve Ollama durumunu kontrol et.",
}


_PRIVATE_V4 = tuple(IPv4Network(value) for value in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def private_binding(address, subnet):
    """Fixed IPv4 peer policy; callers must opt in with both literal values."""
    if address is None and subnet is None:
        return "127.0.0.1", None
    if not isinstance(address, str) or not isinstance(subnet, str):
        raise ValueError("Özel IP ve alt ağ birlikte gerekli.")
    candidate, network = IPv4Address(address), IPv4Network(subnet)
    if (str(candidate) != address or str(network) != subnet or network.prefixlen < 24
            or candidate not in network or not any(network.subnet_of(block) for block in _PRIVATE_V4)
            or (network.prefixlen <= 30 and candidate in {network.network_address, network.broadcast_address})):
        raise ValueError("Tek RFC1918 IPv4 adresi ve /24 veya daha dar özel alt ağ gerekli.")
    return address, network


class ConversationError(RuntimeError):
    """Fixed, safe-to-display client error."""


class TurkishParser(argparse.ArgumentParser):
    def format_usage(self) -> str:
        return "Kullanım: python scripts/aura_device_chat.py [--port PORT]\n"

    def format_help(self) -> str:
        return (
            self.format_usage()
            + "AURA ile 127.0.0.1 üzerinden yalnızca metin sohbeti.\n\n"
              "Seçenekler:\n"
              "  -h, --help   Bu yardımı göster.\n"
              "  --port PORT  Yerel Core veya önceden açılmış özel tünel portu (varsayılan: 8000).\n"
        )

    def error(self, _message: str) -> None:
        # Never echo mistaken arguments: a secret pasted there could otherwise
        # be repeated in stderr, even though no credential flag exists.
        self.print_usage(sys.stderr)
        self.exit(2, "Geçersiz seçenek. Yardım için --help kullan.\n")


def _port(raw: str) -> int:
    if not raw.isascii() or not raw.isdecimal() or len(raw) > 5 or not 1 <= int(raw) <= 65535:
        raise argparse.ArgumentTypeError("Geçersiz yerel port.")
    return int(raw)


def _unique_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON field")
        result[key] = value
    return result


def display_text(text: str) -> str:
    """Single terminal output: retain printable Turkish text, never controls."""
    return "".join(char for char in text if char == "\n" or char.isprintable())


def ask(port: int, credential: str, message: str) -> str:
    if not 1 <= port <= 65535 or not _SERVICE_KEY.fullmatch(credential):
        raise ConversationError("Geçerli, ayrı bir aura-chat- sohbet anahtarı gerekli.")
    message = message.strip()
    if not 1 <= len(message) <= _MESSAGE_LIMIT:
        raise ConversationError("Mesaj 1–4000 karakter olmalı.")
    try:
        body = json.dumps({"message": message}, ensure_ascii=False).encode("utf-8")
    except UnicodeError:
        raise ConversationError("Mesaj UTF-8 olarak okunamadı.") from None

    # Numeric loopback, one exact route, no proxy, redirects, owner credential,
    # cookies, session history, transport hints, or arbitrary request fields.
    try:
        with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=38)) as connection:
            connection.request(
                "POST", _ROUTE, body=body,
                headers={
                    _KEY_HEADER: credential,
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "Accept-Encoding": "identity",
                },
            )
            with connection.getresponse() as response:
                if response.status != 200:
                    raise ConversationError(
                        _STATUS_MESSAGES.get(response.status, "AURA beklenmeyen bir HTTP yanıtı verdi.")
                    )
                content_type = response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
                encoding = response.getheader("Content-Encoding", "identity").strip().lower()
                if content_type != "application/json" or encoding != "identity":
                    raise ConversationError("Yanıt sıkıştırılmamış JSON değil.")
                raw = response.read(_RESPONSE_BYTES + 1)
    except (OSError, http.client.HTTPException):
        raise ConversationError("Yerel bağlantı kurulamadı veya zaman aşımına uğradı.") from None
    if len(raw) > _RESPONSE_BYTES:
        raise ConversationError("AURA yanıtı boyut sınırını aştı.")
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs)
    except (ValueError, RecursionError):
        raise ConversationError("AURA geçerli JSON döndürmedi.") from None
    if (not isinstance(value, dict) or set(value) != {"assistant_reply"}
            or not isinstance(value["assistant_reply"], str) or len(value["assistant_reply"]) > _REPLY_LIMIT):
        raise ConversationError("AURA geçerli bir sohbet yanıtı döndürmedi.")
    answer = display_text(value["assistant_reply"]).replace(credential, "[gizli anahtar]").strip()
    if not answer:
        raise ConversationError("AURA boş yanıt döndürdü.")
    return answer


def _credential() -> str:
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise ConversationError("Anahtarı gizlemek için etkileşimli bir terminal gerekli.")
    with warnings.catch_warnings():
        # getpass warns before its input-echo fallback; reject that fallback.
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            token = getpass.getpass("AURA sohbet anahtarı (gizli): ")
        except getpass.GetPassWarning:
            raise ConversationError("Terminalde gizli giriş kullanılamıyor.") from None
    if not _SERVICE_KEY.fullmatch(token):
        raise ConversationError("Geçerli, ayrı bir aura-chat- sohbet anahtarı gerekli.")
    return token


def main() -> int:
    parser = TurkishParser(
        description="AURA ile 127.0.0.1 üzerinden yalnızca metin sohbeti.",
        add_help=False,
    )
    parser.add_argument("-h", "--help", action="help", help="bu yardımı göster")
    parser.add_argument("--port", type=_port, default=8000, help="yerel Core veya önceden açılmış özel tünel portu")
    args = parser.parse_args()
    try:
        credential = _credential()
        print("AURA metin sohbeti hazır. Geçmiş tutulmaz. Çıkmak için /çık. Yanıt beklerken Ctrl+C ile beklemeyi bırakabilirsin.", flush=True)
        while True:
            print("Sen: ", end="", flush=True)
            line = sys.stdin.readline(_MESSAGE_LIMIT + 2)
            if not line:
                print()
                return 0
            if len(line) > _MESSAGE_LIMIT and not line.endswith("\n"):
                while tail := sys.stdin.readline(_MESSAGE_LIMIT + 2):
                    if tail.endswith("\n"):
                        break
                print("Mesaj çok uzun.", file=sys.stderr)
                continue
            message = line.strip()
            if message.casefold() in {"/çık", "/cik", "/exit", "/quit"}:
                return 0
            if not message:
                continue
            try:
                reply = ask(args.port, credential, message)
            except KeyboardInterrupt:
                print("Yanıtı bekleme iptal edildi. Aynı mesaj yeniden gönderilmedi.", file=sys.stderr, flush=True)
                continue
            except ConversationError as error:
                print(f"Hata: {error}", file=sys.stderr, flush=True)
            else:
                print("AURA: " + reply.replace("\n", "\n      "), flush=True)
    except (EOFError, KeyboardInterrupt):
        print()
        return 0
    except ConversationError as error:
        print(f"Hata: {error}", file=sys.stderr, flush=True)
        return 2


if __name__ == "__main__":
    sys.exit(main())
