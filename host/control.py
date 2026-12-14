"""Narrow Supervisor RPC surface: no shell or Docker socket."""
from supervisor.rpcinterface import SupervisorNamespaceRPCInterface

PROGRAMS = frozenset({"jellyfin", "ntfy", "syncthing", "immich"})


def _program(name):
    if name not in PROGRAMS:
        raise ValueError("Unknown allowed program")
    return name


def make_interface(supervisord):
    privileged = SupervisorNamespaceRPCInterface(supervisord)

    class Media:
        def state(self, name):
            return privileged.getProcessInfo(_program(name))["statename"]

        def start(self, name):
            return privileged.startProcess(_program(name), False)

        def stop(self, name):
            return privileged.stopProcess(_program(name), True)

        def restart(self, name):
            if self.state(name) not in ("STOPPED", "EXITED", "FATAL", "UNKNOWN"):
                self.stop(name)
            return self.start(name)

    return Media()
