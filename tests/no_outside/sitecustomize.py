"""No test may reach DeepSeek or any other service: only this computer can be connected to.

conftest.py loads this before anything else, for the whole test run. The folder
is also on PYTHONPATH, and Python loads a file with this name at every start, so
the programs that tests start are held to the same rule.
"""
import ipaddress
import socket
import sys

LOCAL_NAMES = ("", "localhost", "0.0.0.0", "::")


def is_here(host):
    host = host.decode() if isinstance(host, bytes) else host
    if host is None or host in LOCAL_NAMES:
        return True
    try:
        address = ipaddress.ip_address(str(host).split("%")[0])
    except ValueError:
        return False
    return (getattr(address, "ipv4_mapped", None) or address).is_loopback


def check(host):
    if not is_here(host):
        raise socket.gaierror(f"tests may not connect to {host}")


def _watch(event, args):
    if event in ("socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"):
        check(args[0])
    elif event == "socket.getnameinfo":
        check(args[0][0])
    elif event in ("socket.connect", "socket.sendto", "socket.sendmsg") and isinstance(args[1], tuple):
        check(args[1][0])


def install():
    if getattr(socket, "_only_here", False):
        return
    socket._only_here = True
    sys.addaudithook(_watch)
    if sys.platform == "win32":
        # asyncio connects and sends on Windows without the events the hook waits for.
        from asyncio import windows_events
        connect, sendto = windows_events.IocpProactor.connect, windows_events.IocpProactor.sendto

        def connect_here(self, conn, address):
            check(address[0])
            return connect(self, conn, address)

        def sendto_here(self, conn, buf, flags=0, addr=None):
            if addr:
                check(addr[0])
            return sendto(self, conn, buf, flags, addr)

        windows_events.IocpProactor.connect, windows_events.IocpProactor.sendto = connect_here, sendto_here


install()
