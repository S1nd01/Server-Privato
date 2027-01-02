#!/usr/bin/env python3
"""Inventario hardware locale in sola lettura, senza seriali, IP o segreti."""
import json
import os
import platform
import shutil
import subprocess
from pathlib import Path


def main():
    cpu = Path("/proc/cpuinfo").read_text()
    flags = {s for line in cpu.splitlines() if line.startswith("flags")
             for s in line.partition(":")[2].split()}
    mem = Path("/proc/meminfo").read_text()
    mib = int(next(l.split()[1] for l in mem.splitlines() if l.startswith("MemTotal:"))) // 1024
    disks = json.loads(subprocess.check_output(
        ["lsblk", "--json", "--bytes", "--nodeps", "--output", "NAME,TYPE,SIZE,ROTA,TRAN"],
        text=True, timeout=15))["blockdevices"]
    result = {"arch": platform.machine(), "logical_cpus": os.cpu_count(),
              "ram_mib": mib, "cpu_virtualization_flag": bool(flags & {"vmx", "svm"}),
              "kvm_device": Path("/dev/kvm").exists(),
              "iommu_groups": len(list(Path("/sys/kernel/iommu_groups").glob("*"))),
              "dri_render_nodes": len(list(Path("/dev/dri").glob("renderD*"))),
              "pve_installed": bool(shutil.which("pveversion")),
              "disks": [d for d in disks if d["type"] == "disk"]}
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
