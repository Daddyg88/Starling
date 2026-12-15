"""How Starling and the listening worker talk (stt/whisper_worker.py): one message = a small JSON note plus optional raw bytes.

    [4 bytes: size of everything after these 4] [4 bytes: size of the JSON note] [the JSON note] [the raw bytes, e.g. sound]

Plain pipes (the worker's stdin and stdout), so no network port is opened and Windows' firewall never asks anything."""
import json
import struct

MAX_MESSAGE = 64 * 1024 * 1024          # anything bigger is a bug or garbage: refuse it


def encode(head, payload=b""):
    note = json.dumps(head, default=list).encode("utf-8")
    body = struct.pack(">I", len(note)) + note + bytes(payload)
    return struct.pack(">I", len(body)) + body


def _read_exactly(stream, count):
    data = b""
    while len(data) < count:
        chunk = stream.read(count - len(data))
        if not chunk:
            return None                  # the other end closed the pipe (it ended, or crashed)
        data += chunk
    return data


def read_message(stream):
    """(head dict, payload bytes), or None when the pipe is closed. Raises ValueError for garbage."""
    first = _read_exactly(stream, 4)
    if first is None:
        return None
    size = struct.unpack(">I", first)[0]
    if size < 4 or size > MAX_MESSAGE:
        raise ValueError("bad message size %d" % size)
    body = _read_exactly(stream, size)
    if body is None:
        return None
    note_size = struct.unpack(">I", body[:4])[0]
    if note_size > size - 4:
        raise ValueError("bad note size %d" % note_size)
    return json.loads(body[4:4 + note_size].decode("utf-8")), body[4 + note_size:]


def write_message(stream, head, payload=b""):
    stream.write(encode(head, payload))
    stream.flush()
