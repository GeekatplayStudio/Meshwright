"""
The address the window's page is served from (app.py `_page_port`).

pywebview always served ui/ on 127.0.0.1:42001 and, on Windows, shared that port with
a Meshwright already open there; the one already open then answered for both, so a
second window (another version, another folder) could get the first one's page. The
page's storage belongs to the address, so a normal restart must keep it.
"""
import os
import socket
import threading
import time

import pytest


def _free_ports(n):
    """n consecutive ports nothing listens on, high up where nothing else is."""
    from app import _page_port
    for start in range(47100, 49000, 20):
        ports = range(start, start + n)
        if all(_page_port([p]) == p for p in ports):
            return ports
    raise RuntimeError("no free ports for the test")


def test_the_first_free_port_is_used():
    from app import _page_port
    ports = _free_ports(3)
    assert _page_port(ports) == ports[0]


def test_a_port_another_window_listens_on_is_skipped_even_if_it_allowed_sharing():
    from app import _page_port
    ports = _free_ports(3)
    other = socket.socket()
    other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)   # as pywebview's server does
    other.bind(("127.0.0.1", ports[0]))
    other.listen()
    try:
        assert _page_port(ports) == ports[1]
    finally:
        other.close()


@pytest.mark.skipif(os.name != "nt", reason="Windows lets a port be bound while connections of an earlier run "
                    "sit in TIME_WAIT; macOS and Linux refuse a bind without SO_REUSEADDR, which the "
                    "page port deliberately does not set")
def test_connections_of_an_earlier_run_still_closing_do_not_move_the_page():
    """A quick restart (an update, closing and opening again) keeps the page's address."""
    from app import _page_port
    ports = _free_ports(2)
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", ports[0]))
    srv.listen()

    def serve():
        for _ in range(2):
            conn, _ = srv.accept()
            conn.recv(4)
            conn.close()                                         # server side closes: TIME_WAIT here
    t = threading.Thread(target=serve, daemon=True)
    t.start()
    for _ in range(2):
        c = socket.create_connection(("127.0.0.1", ports[0]))
        c.sendall(b"hi")
        time.sleep(0.05)
        c.close()
    t.join(5)
    srv.close()
    assert _page_port(ports) == ports[0]


def test_none_free_lets_pywebview_choose():
    from app import _page_port
    ports = _free_ports(1)
    other = socket.socket()
    other.bind(("127.0.0.1", ports[0]))
    other.listen()
    try:
        assert _page_port(ports) is None
    finally:
        other.close()
