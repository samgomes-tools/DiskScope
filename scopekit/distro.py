"""scopekit.distro — detecção da distribuição e utilidades de diagnóstico comuns aos apps Scope."""
from __future__ import annotations

import os
import shlex
from dataclasses import dataclass, field
from typing import Optional

from .root import run_user, which

FAMILIES = ("arch", "debian", "fedora", "suse")
FAMILY_NAME = {"arch": "Arch Linux e derivados", "debian": "Debian/Ubuntu e derivados",
               "fedora": "Fedora/RHEL e derivados", "suse": "openSUSE/SUSE"}
PM = {"arch": "pacman", "debian": "apt", "fedora": "dnf", "suse": "zypper"}
INSTALL_CMD = {"arch": "sudo pacman -S --needed {p}", "debian": "sudo apt install {p}",
               "fedora": "sudo dnf install {p}", "suse": "sudo zypper install {p}"}

KDE_AGENT = {"arch": "polkit-kde-agent", "debian": "polkit-kde-agent-1", "fedora": "polkit-kde",
             "suse": "polkit-kde-agent-6"}
GTK_AGENT = {"arch": "polkit-gnome", "debian": "policykit-1-gnome", "fedora": "polkit-gnome", "suse": "polkit-gnome"}
AGENT_HINTS = ("polkit-kde-authentication-agent", "polkit-gnome-authentication-agent",
               "polkit-mate-authentication-agent", "lxpolkit", "lxqt-policykit-agent", "xfce-polkit",
               "hyprpolkitagent", "polkit-agent", "mate-polkit", "soteria", "pantheon-agent-polkit",
               "polkit-efl-authentication-agent", "ukui-polkit")
BUILTIN_AGENT = ("gnome-shell", "cinnamon", "budgie-polkit-dialog", "budgie-daemon", "cosmic-osd", "gala")


# ================================================================ distribuição
@dataclass
class Distro:
    id: str = ""
    name: str = "Linux"
    version: str = ""
    like: list = field(default_factory=list)
    family: Optional[str] = None
    immutable: bool = False

    @property
    def pm(self) -> Optional[str]:
        return PM.get(self.family or "")


def parse_os_release(text: str) -> dict:
    out = {}
    for line in text.splitlines():
        if "=" not in line or line.lstrip().startswith("#"):
            continue
        k, v = line.split("=", 1)
        try:
            v = shlex.split(v)[0] if v.strip() else ""
        except ValueError:
            v = v.strip().strip('"')
        out[k.strip()] = v
    return out


def family_of(os_id: str, like: list) -> Optional[str]:
    ids = [os_id.lower()] + [x.lower() for x in like]
    for i in ids:
        if i in ("arch", "archlinux", "manjaro", "endeavouros", "cachyos", "garuda", "artix", "arcolinux",
                 "biglinux", "parabola", "rebornos", "blendos"):
            return "arch"
        if i in ("debian", "ubuntu", "linuxmint", "pop", "elementary", "zorin", "kali", "raspbian", "deepin",
                 "neon", "mx", "pureos", "devuan", "lmde", "tuxedo", "parrot", "kubuntu", "xubuntu"):
            return "debian"
        if i in ("fedora", "rhel", "centos", "rocky", "almalinux", "nobara", "ultramarine", "ol", "bazzite",
                 "amzn", "fedora-asahi-remix"):
            return "fedora"
        if "suse" in i or i in ("opensuse", "sles", "sled"):
            return "suse"
    return None


def detect(os_release_path: str = "/etc/os-release") -> Distro:
    text = ""
    for p in (os_release_path, "/usr/lib/os-release"):
        try:
            with open(p) as f:
                text = f.read()
            break
        except OSError:
            continue
    d = parse_os_release(text)
    like = (d.get("ID_LIKE") or "").split()
    dist = Distro(id=d.get("ID", ""), name=d.get("PRETTY_NAME") or d.get("NAME") or "Linux",
                  version=d.get("VERSION_ID", ""), like=like, family=family_of(d.get("ID", ""), like))
    if dist.family is None:   # último recurso: pelo gerenciador de pacotes presente
        for fam, pm in (("arch", "pacman"), ("debian", "apt-get"), ("fedora", "dnf"), ("suse", "zypper")):
            if which(pm):
                dist.family = fam
                break
    dist.immutable = os.path.exists("/run/ostree-booted") or (
        dist.family == "suse" and "microos" in (d.get("VARIANT_ID", "") + d.get("ID", "")).lower())
    return dist




DISTRO = detect()


def install_command(pkgs: list, d: "Distro" = None) -> str:
    d = d or DISTRO
    if not d.family:
        return "Instale pelo gerenciador de pacotes da sua distribuição: " + " ".join(pkgs)
    if d.immutable and d.family == "fedora":
        return "sudo rpm-ostree install " + " ".join(pkgs) + "   (e reinicie)"
    if d.immutable and d.family == "suse":
        return "sudo transactional-update pkg install " + " ".join(pkgs) + "   (e reinicie)"
    return INSTALL_CMD[d.family].format(p=" ".join(pkgs))


@dataclass
class Check:
    cat: str
    name: str
    level: str            # ok | info | warn | error
    detail: str
    fix: Optional[tuple] = None     # ("install", [pkgs]) | ("modprobe", [mods]) | ("udisks",) | ("integrate",)
    fix_label: str = ""


def procs() -> list[str]:
    out = []
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                cmd = f.read().replace(b"\0", b" ").decode(errors="replace")
            with open(f"/proc/{pid}/comm") as f:
                comm = f.read().strip()
            out.append(comm + " " + cmd)
        except OSError:
            continue
    return out


def polkit_agent() -> Optional[str]:
    for p in procs():
        low = p.lower()
        for h in AGENT_HINTS:
            if h in low:
                return h
        if low.split(" ", 1)[0] in BUILTIN_AGENT:
            return low.split(" ", 1)[0] + " (embutido na área de trabalho)"
    return None


def agent_package(desktop: str, family: Optional[str]) -> Optional[str]:
    kde = "KDE" in desktop.upper() or "PLASMA" in desktop.upper()
    return (KDE_AGENT if kde else GTK_AGENT).get(family or "")


def module_available(mod: str) -> bool:
    if which("modinfo"):
        rc, _ = run_user(["modinfo", "-n", mod], timeout=5)
        return rc == 0
    return os.path.isdir(f"/sys/module/{mod}")


def report(checks: list[Check], app: str, version: str) -> str:
    sym = {"ok": "✓", "info": "·", "warn": "!", "error": "✗"}
    lines = [f"{app} {version} — relatório de diagnóstico", ""]
    cat = None
    for c in checks:
        if c.cat != cat:
            cat = c.cat
            lines += ["", f"[{cat}]"]
        lines.append(f" {sym[c.level]} {c.name}: {c.detail}")
    pk = missing_packages(checks, include_optional=True)
    if pk:
        lines += ["", "Comando para instalar o que falta:", "  " + install_command(pk)]
    return "\n".join(lines)


def missing_packages(checks: list[Check], include_optional: bool = False) -> list[str]:
    out = []
    for c in checks:
        if c.fix and c.fix[0] == "install" and (include_optional or c.level in ("error", "warn")):
            for p in c.fix[1]:
                if p not in out:
                    out.append(p)
    return out


def summary(checks: list[Check]) -> dict:
    s = {"ok": 0, "info": 0, "warn": 0, "error": 0}
    for c in checks:
        s[c.level] += 1
    return s
