"""Minimal Source RCON client: rcon.py <host> <port> <password> <command...>"""
import socket
import struct
import sys
import time


def packet(req_id, kind, body):
    payload = struct.pack("<ii", req_id, kind) + body.encode() + b"\x00\x00"
    return struct.pack("<i", len(payload)) + payload


def recv_exact(sock, n):
    data = b""
    while len(data) < n:
        chunk = sock.recv(n - len(data))
        if not chunk:
            raise ConnectionError("rcon closed")
        data += chunk
    return data


def recv_packet(sock):
    (length,) = struct.unpack("<i", recv_exact(sock, 4))
    data = recv_exact(sock, length)
    req_id, kind = struct.unpack("<ii", data[:8])
    return req_id, kind, data[8:-2].decode(errors="replace")


def main():
    host, port, password = sys.argv[1], int(sys.argv[2]), sys.argv[3]
    command = " ".join(sys.argv[4:])
    last = None
    for _ in range(60):
        try:
            sock = socket.create_connection((host, port), timeout=60)
            break
        except OSError as e:
            last = e
            time.sleep(1)
    else:
        raise SystemExit(f"rcon connect failed: {last}")
    sock.sendall(packet(1, 3, password))
    req_id, _, _ = recv_packet(sock)
    if req_id == -1:
        raise SystemExit("rcon auth failed")
    sock.sendall(packet(2, 2, command))
    _, _, body = recv_packet(sock)
    print(body)
    sock.close()


if __name__ == "__main__":
    main()
