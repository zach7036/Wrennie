"""The web server the app runs on, which stops when it is asked to.

A page that is open keeps an answer going for as long as it stays open: new detections as they come
(``/api/v2/stream``), and the microphone while someone listens. The server waits for the answers it is
giving before it stops, so with any page open it never did. A restart, and with it every update, took
a minute and a half: that is when systemd stops waiting and ends the whole program at once, the
listening with a bird half saved, and the background work with its lease still held. So the open
pages are let go as soon as the server is asked to stop. They ask again by themselves, and find
the station once it is back.
"""

from __future__ import annotations

import socket

import uvicorn

# How long whatever else is being answered (a backup being downloaded, say) may hold up a stop. Well
# within what systemd allows, so the listening still has the time to save what it is hearing.
LAST_ANSWERS_S = 20


class Server(uvicorn.Server):
    async def shutdown(self, sockets: list[socket.socket] | None = None) -> None:
        self.config.app.state.wrennie.stopping = True
        await super().shutdown(sockets)


def server(app, *, host: str, port: int) -> Server:
    # (No logging set-up of the server's own: what it has to say goes where everything else does.)
    config = uvicorn.Config(
        app,
        host=host,
        port=port,
        log_level="warning",
        log_config=None,
        timeout_graceful_shutdown=LAST_ANSWERS_S,
    )
    return Server(config)
