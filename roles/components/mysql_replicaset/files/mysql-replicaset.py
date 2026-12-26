"""Bind Daedalus inventory and convergence to the Themis MySQL Shell API."""

import json
import os
import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.path.insert(0, "/usr/local/lib/alflag")

from themis.mysql.replicaset import Member, ReplicaSet


def converge_replication_allowed_host(replicaset, desired, accounts, *, dry_run):
    options = replicaset.options()['replicaSet']['globalOptions']
    matches = [option['value'] for option in options if option['option'] == 'replicationAllowedHost']
    if len(matches) != 1:
        raise RuntimeError('ReplicaSet must report exactly one replicationAllowedHost option')
    current = matches[0]
    if not accounts:
        raise RuntimeError('ReplicaSet replication account metadata is missing')
    changed = current != desired
    for account in accounts:
        name, user, host, source_exists, target_exists = account
        if not user or not host or not source_exists or (host != desired and target_exists):
            raise RuntimeError(
                f'Replication account metadata disagrees with existing accounts for {name}; '
                'reconcile metadata before changing replicationAllowedHost'
            )
        changed = changed or host != desired
    if changed and not dry_run:
        # AdminAPI updates its metadata and all internally managed accounts together.
        replicaset.set_option('replicationAllowedHost', desired)
    return {'changed': changed, 'current': current, 'desired': desired}


class ReplicaSetManager:
    def __init__(self, shell, dba, mysql, environment):
        self.shell, self.dba, self.mysql = shell, dba, mysql
        self.shell.options.useWizards = False
        self.name = environment["MYSQL_REPLICASET_NAME"]
        members = [Member(**row) for row in json.loads(environment["MYSQL_REPLICASET_INSTANCES"])]
        self.instances = {item.name: item for item in members}
        if len(members) != 2 or len(self.instances) != 2:
            raise ValueError("Expected two distinct database members")
        self.user = environment["MYSQL_REPLICASET_ADMIN_USER"]
        self.password = environment["MYSQL_REPLICASET_ADMIN_PASSWORD"]
        self.allowed_host = environment["MYSQL_REPLICASET_ALLOWED_HOST"]
        self.env = environment

    def connection_options(self, instance):
        return {"scheme": "mysql", "user": self.user, "password": self.password,
                "host": instance.host, "port": instance.port, "ssl-mode": "REQUIRED"}

    def connect(self, instance):
        return self.mysql.get_session(self.connection_options(instance))

    def replica_set(self, rs):
        return ReplicaSet(self.name, self.instances.values(), admin=rs, connect=self.connect)

    def replication_accounts(self, primary):
        session = self.connect(self.instances[primary])
        try:
            return session.run_sql(
                "SELECT i.instance_name, "
                "JSON_UNQUOTE(JSON_EXTRACT(i.attributes, '$.replicationAccountUser')), "
                "JSON_UNQUOTE(JSON_EXTRACT(i.attributes, '$.replicationAccountHost')), "
                "EXISTS(SELECT 1 FROM mysql.user u WHERE "
                "u.User = JSON_UNQUOTE(JSON_EXTRACT(i.attributes, '$.replicationAccountUser')) "
                "AND u.Host = JSON_UNQUOTE(JSON_EXTRACT(i.attributes, '$.replicationAccountHost'))), "
                "EXISTS(SELECT 1 FROM mysql.user u WHERE "
                "u.User = JSON_UNQUOTE(JSON_EXTRACT(i.attributes, '$.replicationAccountUser')) "
                "AND u.Host = ?) "
                "FROM mysql_innodb_cluster_metadata.instances i "
                "JOIN mysql_innodb_cluster_metadata.clusters c ON c.cluster_id = i.cluster_id "
                "WHERE c.cluster_name = ?",
                [self.allowed_host, self.name],
            ).fetch_all()
        finally:
            session.close()

    def metadata_schema_exists(self, instance):
        session = self.connect(instance)
        try:
            row = session.run_sql(
                "SELECT COUNT(*) FROM information_schema.schemata "
                "WHERE schema_name = 'mysql_innodb_cluster_metadata'"
            ).fetch_one()
            return int(row[0]) == 1
        finally:
            session.close()

    def converge(self, seed, dry_run):
        # Bootstrap, rejoining and replication account management belong solely to convergence.
        for member in self.instances.values():
            if not member.inspect(self.connect)["reachable"]:
                raise RuntimeError(f"{member.name} is unreachable")
        changed = False
        if self.metadata_schema_exists(seed):
            rs = self.dba.get_replica_set()
        else:
            if any(self.metadata_schema_exists(m) for m in self.instances.values() if m != seed):
                raise RuntimeError("A peer has ReplicaSet metadata while the bootstrap seed does not")
            if dry_run:
                return {"exists": False, "changed": True, "healthy": False,
                        "members": [], "primary": "", "secondary": ""}
            rs = self.dba.create_replica_set(self.name, {
                "instanceLabel": seed.name, "replicationAllowedHost": self.allowed_host,
                "replicationSslMode": "REQUIRED",
            })
            changed = True

        group = self.replica_set(rs)
        if not dry_run:
            for member in self.instances.values():
                metadata = group.topology().get(member.name)
                if metadata is None:
                    if self.metadata_schema_exists(member):
                        raise RuntimeError("Unregistered member has existing ReplicaSet metadata")
                    rs.add_instance(member.address, {"label": member.name, "recoveryMethod": "clone"})
                    changed = True
                elif metadata["status"] == "OFFLINE" and metadata["instanceRole"] == "SECONDARY":
                    rs.rejoin_instance(member.address, {"recoveryMethod": "incremental"})
                    changed = True
                elif metadata["status"] != "ONLINE":
                    raise RuntimeError(f"Cannot automatically rejoin {member.name}")

        state = group.status()
        if not state["healthy"]:
            raise RuntimeError("ReplicaSet convergence requires a healthy pair")
        access = converge_replication_allowed_host(
            rs, self.allowed_host, self.replication_accounts(state["primary"]), dry_run=dry_run,
        )
        return {"changed": changed or access["changed"], "replicationAllowedHost": access, **state}

    def run(self):
        action = self.env["MYSQL_REPLICASET_ACTION"]
        dry_run = {"true": True, "false": False}[self.env["MYSQL_REPLICASET_DRY_RUN_ONLY"]]
        host = self.instances[self.env["MYSQL_REPLICASET_OPERATION_HOST"]]
        self.shell.connect(self.connection_options(host))
        if action == "converge":
            result = self.converge(host, dry_run)
        else:
            group = self.replica_set(self.dba.get_replica_set())
            if action == "status":
                result = group.status()
            elif action == "switchover":
                result = group.switchover(
                    self.env["MYSQL_REPLICASET_TARGET"], dry_run=dry_run,
                    timeout=int(self.env["MYSQL_REPLICASET_TIMEOUT"]),
                )
            elif action == "failover":
                if self.env["MYSQL_REPLICASET_CONFIRMATION"] != f"force:{host.name}":
                    raise ValueError("Emergency promotion requires confirmation for this operation host")
                result = group.failover(
                    self.env["MYSQL_REPLICASET_TARGET"], dry_run=dry_run,
                    authorized_target=host.name, fenced_primary=self.env["MYSQL_REPLICASET_FENCED_PRIMARY"],
                    timeout=int(self.env["MYSQL_REPLICASET_TIMEOUT"]),
                )
            else:
                raise ValueError("Unknown ReplicaSet operation")
        return {"action": action, "name": self.name, "changed": False, "exists": True,
                "dryRunOnly": dry_run, **result}


def main():
    from mysqlsh import globals as shell_globals
    from mysqlsh import mysql

    manager = ReplicaSetManager(shell_globals.shell, shell_globals.dba, mysql, os.environ)
    result = manager.run()
    print("PROVISIONING_RESULT=" + json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    main()
