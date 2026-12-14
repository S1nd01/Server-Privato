"""Supervisor RPC surface: no shell, arbitrary process names or Docker socket."""
from supervisor.rpcinterface import SupervisorNamespaceRPCInterface


def make_interface(supervisord):
    privileged = SupervisorNamespaceRPCInterface(supervisord)

    class Media:
        def state(self):
            return privileged.getProcessInfo("jellyfin")["statename"]

        def start(self):
            return privileged.startProcess("jellyfin", False)

        def stop(self):
            return privileged.stopProcess("jellyfin", True)

        def restart(self):
            if self.state() not in ("STOPPED", "EXITED", "FATAL", "UNKNOWN"):
                self.stop()
            return self.start()

    return Media()
