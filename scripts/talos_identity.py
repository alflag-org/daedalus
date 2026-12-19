"""Read the running guest UUID with the deployed Talos environment and audit token."""

import sys

from talos.cli import CONFIG_PATH, authorization, credentials, token_names
from talos.cloud import allocations
from talos.config import load_config
from talos.guests import Guest, machine_id
from talos.http import client
from talos.proxmox import Proxmox


def running_uuid(name):
    provider = load_config(CONFIG_PATH).host_provider(name)
    vm = allocations(provider.cloud)[name]
    names = token_names(provider.alias, "api")
    with client(provider.proxmox_url, authorization(credentials(names), names)) as session:
        guest = Guest(Proxmox(session, provider.tls_server_name), provider.scope, vm)
        config, state = guest.observe()
        if state != "running":
            raise ValueError("guest is not running")
        return machine_id(config)


if __name__ == "__main__":
    print(running_uuid(sys.argv[1]))
