"""Run a Python script or module with every network connection refused.

    python -I tools/offline.py SCRIPT [ARGS...]
    python -I tools/offline.py -m MODULE [ARGS...]

verify_all.py runs its checks this way, after the downloads, so that its report can say they ran
offline: any attempt to resolve a name or open a connection raises OSError instead.
"""

import os
import runpy
import socket
import sys


def refuse(*args, **kwargs):
    raise OSError("network refused: this check runs offline (tools/offline.py)")


def main() -> None:
    for name in ("getaddrinfo", "gethostbyname", "gethostbyname_ex", "create_connection"):
        setattr(socket, name, refuse)
    socket.socket.connect = refuse
    socket.socket.connect_ex = refuse
    args = sys.argv[1:]
    if not args:
        raise SystemExit(__doc__)
    if args[0] == "-m":
        sys.argv = args[1:]
        runpy.run_module(args[1], run_name="__main__", alter_sys=True)
    else:
        sys.argv = args
        sys.path.insert(0, os.path.dirname(os.path.abspath(args[0])))
        runpy.run_path(args[0], run_name="__main__")


if __name__ == "__main__":
    main()
