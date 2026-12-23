"""The rule that keeps the tests from reaching any other computer (tests/no_outside), and proof that it holds."""
import asyncio
import os
import re
import socket
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
import requests

TESTS = Path(__file__).parent
OUTSIDE = "192.0.2.1"  # reserved for examples: nobody has this address


def test_names_and_addresses_elsewhere_are_refused():
    with pytest.raises(socket.gaierror, match="tests may not"):
        socket.getaddrinfo("api.deepseek.com", 443)
    for connect in (lambda: socket.create_connection((OUTSIDE, 443), timeout=2),
                    lambda: socket.socket().connect((OUTSIDE, 443)),
                    lambda: socket.socket().connect_ex((OUTSIDE, 443)),
                    lambda: socket.socket(type=socket.SOCK_DGRAM).sendto(b"x", (OUTSIDE, 53))):
        with pytest.raises(socket.gaierror, match="tests may not"):
            connect()


@pytest.mark.parametrize("url", ["https://api.deepseek.com/models", f"http://{OUTSIDE}/"])
def test_the_libraries_the_app_uses_are_refused_too(url):
    with pytest.raises(requests.ConnectionError, match="tests may not"):
        requests.get(url, timeout=2)
    with pytest.raises(httpx.ConnectError, match="tests may not"):
        httpx.get(url, timeout=2)

    async def ask():
        async with httpx.AsyncClient(timeout=2) as client:
            await client.get(url)

    with pytest.raises(httpx.ConnectError):
        asyncio.run(ask())


def test_asyncio_is_refused_with_a_plain_address():
    with pytest.raises(socket.gaierror, match="tests may not"):
        asyncio.run(asyncio.open_connection(OUTSIDE, 443))


def test_other_ways_to_send_or_look_up_are_refused():
    async def send():
        loop = asyncio.get_running_loop()
        transport, _ = await loop.create_datagram_endpoint(asyncio.DatagramProtocol, local_addr=("127.0.0.1", 0))
        try:
            transport.sendto(b"x", (OUTSIDE, 53))
        finally:
            transport.close()

    async def send_from_a_socket():
        with socket.socket(type=socket.SOCK_DGRAM) as s:
            s.setblocking(False)
            s.bind(("127.0.0.1", 0))
            await asyncio.get_running_loop().sock_sendto(s, b"x", (OUTSIDE, 53))

    ways = [lambda: socket.gethostbyaddr(OUTSIDE), lambda: socket.getnameinfo((OUTSIDE, 53), 0)]
    if hasattr(asyncio.AbstractEventLoop, "sock_sendto"):  # new in Python 3.11
        ways.append(lambda: asyncio.run(send_from_a_socket()))
    for way in ways:
        with pytest.raises(socket.gaierror, match="tests may not"):
            way()
    try:
        asyncio.run(send())  # asyncio may report the refusal to the protocol instead
    except socket.gaierror as e:
        assert "tests may not" in str(e)


def test_this_computer_can_be_reached():
    with socket.create_server(("127.0.0.1", 0)) as server:
        socket.create_connection(server.getsockname(), timeout=2).close()


def test_programs_that_tests_start_are_refused_too():
    code = f"import socket; socket.create_connection(('{OUTSIDE}', 443), timeout=2)"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert "tests may not connect" in done.stderr
    # A test that gives a program its own PYTHONPATH has to keep this folder in it.
    for path in TESTS.glob("*.py"):
        for line in re.findall(r"PYTHONPATH=.*", path.read_text(encoding="utf-8")):
            assert path.name == "test_no_outside.py" or "NO_OUTSIDE" in line, path.name


def test_a_client_with_its_own_settings_cannot_reach_deepseek(real_model_fetch):
    from deepseek_wrapper.client import DeepSeekClient
    client = DeepSeekClient()
    with pytest.raises(Exception) as refused:
        client._fetch_models()
    assert "tests may not" in str(refused.value) or "tests may not" in str(refused.value.__cause__)
    assert str(TESTS / "no_outside") in os.environ["PYTHONPATH"]
