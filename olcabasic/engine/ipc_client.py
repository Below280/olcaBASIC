"""
openLCA's IPC client, quiet about lookups with nothing to look up.

olca-ipc's Client.get() logs 'ERROR:root:no ID or name given' and
returns None when it is asked for an entity with neither an id nor a
name, as for a reference openLCA left empty. olcaBASIC handles the None
already, so the log line was only noise: about 150 of them on stderr
for one SYSTEM on Commons Merged Hybrid (bug report, 25/11/2026).
"""

import logging

from olca_ipc import Client as _Client

log = logging.getLogger("olcabasic")


class Client(_Client):

    def get(self, model_type, uid=None, name=None):
        if not uid and not name:
            log.debug("get(%s) with no id or name", model_type.__name__)
            return None
        return super().get(model_type, uid, name)
