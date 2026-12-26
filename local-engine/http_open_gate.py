"""Track sockets before HTTP headers and enforce an absolute opening deadline.

Socket timeouts alone permit an origin to drip response-header bytes forever.
Register the TCP socket immediately after connect (including proxy tunneling),
then the wrapped HTTPS socket, before requesting/reading response headers.
Never weaken urllib TLS verification or its proxy configuration. DNS and
system connect/TLS setup before a usable socket cannot be force-stopped.
"""
from __future__ import annotations

import http.client
import socket
import threading
from urllib.request import HTTPHandler, HTTPSHandler, build_opener

OPEN_RESPONSE_DEADLINE = 12.0


def _shutdown(sock) -> None:
    try:sock.shutdown(socket.SHUT_RDWR)
    except (OSError,AttributeError):pass


class OpeningSocketGate:
    """One request/redirect chain, with cancellable pre-header I/O."""
    def __init__(self, cancelled):
        self._cancelled=cancelled
        self._lock=threading.Lock()
        self._sockets=set()
        self._opening=False
        self._used=False
        self._aborted=False
        self._expired=False

    @property
    def expired(self)->bool:
        with self._lock:return self._expired

    @property
    def has_socket(self)->bool:
        with self._lock:return bool(self._sockets)

    def _track(self,sock):
        if sock is None:return
        with self._lock:
            stopped=self._aborted or self._cancelled()
            if not stopped:self._sockets.add(sock)
        if stopped:
            _shutdown(sock)
            try:sock.close()
            except OSError:pass
            raise OSError("HTTP opening cancelled or deadline expired")

    def abort(self)->None:
        with self._lock:
            self._aborted=True;sockets=tuple(self._sockets)
        for sock in sockets:_shutdown(sock)

    def _expire(self)->None:
        with self._lock:
            if not self._opening:return
            self._expired=True;self._aborted=True;sockets=tuple(self._sockets)
        for sock in sockets:_shutdown(sock)

    def _factory(self,connection_class):
        # Per-connection hooks, never monkeypatch global urllib/socket state.
        def create(host,**kwargs):
            conn=connection_class(host,**kwargs)
            create_socket=conn._create_connection
            connect=conn.connect
            def tracked_socket(*a,**kw):
                sock=create_socket(*a,**kw)
                self._track(sock)  # before HTTP request / proxy CONNECT
                return sock
            def tracked_connect():
                connect()
                self._track(conn.sock)  # HTTPS replaces the TCP socket
            conn._create_connection=tracked_socket
            conn.connect=tracked_connect
            return conn
        return create

    def open(self,request,redirect_handler,*,timeout:float,request_handlers=(),response_deadline=None):
        gate=self
        class TrackedHTTP(HTTPHandler):
            def http_open(self,req):
                return self.do_open(gate._factory(http.client.HTTPConnection),req)
        class TrackedHTTPS(HTTPSHandler):
            def https_open(self,req):
                kwargs={"context":self._context}
                if getattr(self,"_check_hostname",None) is not None:
                    kwargs["check_hostname"]=self._check_hostname
                return self.do_open(gate._factory(http.client.HTTPSConnection),req,**kwargs)
        with self._lock:
            if self._used or self._aborted or self._cancelled():
                raise OSError("HTTP opening stopped")
            self._used=True;self._opening=True
        timer=threading.Timer(OPEN_RESPONSE_DEADLINE if response_deadline is None else response_deadline,self._expire);timer.daemon=True;timer.start()
        response=None
        try:
            # The default handlers retain TLS hostname/CA checks and system
            # proxy rules. Only the connected-socket lifecycle is extended.
            opener=build_opener(TrackedHTTP(),TrackedHTTPS(),redirect_handler,*request_handlers)
            response=opener.open(request,timeout=timeout)
            self._track(getattr(getattr(getattr(response,"fp",None),"raw",None),"_sock",None))
            with self._lock:
                self._opening=False
                stopped=self._aborted or self._cancelled()
            if stopped:raise OSError("HTTP opening stopped before response")
            return response
        except BaseException:
            if response is not None:response.close()
            raise
        finally:
            with self._lock:self._opening=False
            timer.cancel();timer.join()

    def release(self)->None:
        # The response/context owns close(). Drop tracked references and
        # shutdown any lingering partially opened connection as a safeguard.
        self.abort()
        with self._lock:self._sockets.clear()
