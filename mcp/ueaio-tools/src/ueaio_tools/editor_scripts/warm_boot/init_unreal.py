"""Start-up hook for the UEAIO warm editor.

ueaio-tools puts this folder on UE_PYTHONPATH only for the warm editor process. The Python plugin runs
every init_unreal.py it finds on its paths at editor start-up; this one starts warm_server.py when
UEAIO_WARM_CONFIG is set, and does nothing otherwise. (-ExecutePythonScript can't be used: the editor
quits after the script.)
"""

import os
import runpy
import sys

_config = os.environ.get("UEAIO_WARM_CONFIG")
if _config:
    _server = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "warm_server.py")
    _argv = sys.argv
    sys.argv = [_server, _config]
    try:
        # Keep the server's globals alive: its tick callback and socket live in this namespace.
        UEAIO_WARM_SERVER = runpy.run_path(_server, run_name="ueaio_warm_server")
    finally:
        sys.argv = _argv
