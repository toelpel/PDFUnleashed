import struct

import pytest

from pdfunleashed.infrastructure.worker.protocol import ProtocolError, decode, encode


def test_round_trip_with_payload():
    header, payload = decode(encode({"id": 7, "op": "Grösse"}, b"\x00\x01"))
    assert (header["id"], header["op"], bytes(payload)) == (7, "Grösse", b"\x00\x01")


@pytest.mark.parametrize(
    "data",
    [b"", b"\x00", struct.pack("<I", 99) + b"{}", struct.pack("<I", 2) + b"[]",
     struct.pack("<I", 3) + b"nix", struct.pack("<I", 7) + b'{"v":9}'],
)  # fmt: skip
def test_malformed_messages_are_rejected(data):
    with pytest.raises(ProtocolError):
        decode(data)
