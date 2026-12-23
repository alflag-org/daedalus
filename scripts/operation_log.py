"""Correlate an Atlas run with a verified target without recording CLI arguments."""

import json
import os
import syslog
from uuid import UUID


def record(command, action, target):
    run_id = os.environ.get("ATLAS_RUN_ID")
    try:
        event = {"command": command, "action": action, "target_host": target}
        if run_id:
            event["run_id"] = str(UUID(run_id))
        syslog.openlog("daedalus-operation")
        syslog.syslog(syslog.LOG_INFO, json.dumps(event))
    except (ValueError, OSError):
        # A missing run context or log socket must never block operations.
        pass
    finally:
        syslog.closelog()
