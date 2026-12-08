"""Detecção da distribuição, dependências por família e diagnóstico do ambiente."""
from __future__ import annotations

import os
import platform
from typing import Optional

from scopekit.distro import (DISTRO, FAMILIES, FAMILY_NAME, PM, Check, agent_package, detect,  # noqa: F401
                             install_command, missing_packages, module_available, polkit_agent, summary)
from scopekit.distro import report as _report

_REEXPORTS = (PM, install_command, missing_packages, summary, detect)   # usados pela interface via S.*
from . import backend as B

# componente → (finalidade, ferramentas, nível, {família: pacote})
_ALL = lambda n: {f: n for f in FAMILIES}
COMPONENTS = [
    ("util-linux", "Base: listar discos, assinaturas, swap e montagens",
     ["lsblk", "wipefs", "partx", "mkswap", "swaplabel", "findmnt"], "required", _ALL("util-linux")),
    ("sfdisk", "Ler e editar tabelas de partição (sfdisk)", ["sfdisk"], "required",
     {"arch": "util-linux", "debian": "fdisk", "fedora": "util-linux", "suse": "util-linux"}),
    ("parted", "Criar e excluir partições, flags", ["parted", "partprobe"], "required", _ALL("parted")),
    ("e2fsprogs", "ext2/ext3/ext4: formatar, verificar e redimensionar",
     ["mkfs.ext4", "e2fsck", "resize2fs", "tune2fs", "e2label", "dumpe2fs"], "required", _ALL("e2fsprogs")),
    ("pkexec", "Pedir a senha de administrador", ["pkexec"], "required",
     {"arch": "polkit", "debian": "pkexec", "fedora": "polkit", "suse": "pkexec"}),
    ("udev", "Atualizar a lista de dispositivos após mudanças", ["udevadm"], "required",
     {"arch": "systemd", "debian": "udev", "fedora": "systemd-udev", "suse": "udev"}),
    ("dosfstools", "FAT32/FAT16 (partição EFI, pendrives)", ["mkfs.fat", "fsck.fat", "fatlabel"], "recommended",
     _ALL("dosfstools")),
    ("ntfs", "NTFS (partições do Windows)", ["mkfs.ntfs", "ntfsresize", "ntfslabel", "ntfsfix"], "recommended",
     {"arch": "ntfs-3g", "debian": "ntfs-3g", "fedora": "ntfsprogs", "suse": "ntfsprogs"}),
    ("exfatprogs", "exFAT (pendrives e cartões de memória)", ["mkfs.exfat", "fsck.exfat", "exfatlabel"],
     "recommended", _ALL("exfatprogs")),
    ("udisks2", "Montar volumes sem pedir senha", ["udisksctl"], "recommended", _ALL("udisks2")),
    ("psmisc", "Mostrar quais programas impedem desmontar um volume", ["fuser"], "recommended", _ALL("psmisc")),
    ("btrfs", "Btrfs", ["mkfs.btrfs", "btrfs", "btrfstune"], "optional",
     {"arch": "btrfs-progs", "debian": "btrfs-progs", "fedora": "btrfs-progs", "suse": "btrfsprogs"}),
    ("xfsprogs", "XFS", ["mkfs.xfs", "xfs_growfs", "xfs_admin", "xfs_repair"], "optional", _ALL("xfsprogs")),
    ("f2fs", "F2FS", ["mkfs.f2fs", "resize.f2fs", "fsck.f2fs"], "optional", _ALL("f2fs-tools")),
    ("cryptsetup", "Criptografia LUKS", ["cryptsetup"], "optional", _ALL("cryptsetup")),
    ("lvm2", "LVM (grupos e volumes lógicos)", ["lvm"], "optional", _ALL("lvm2")),
    ("smartmontools", "Saúde dos discos (SMART)", ["smartctl"], "optional", _ALL("smartmontools")),
    ("mdadm", "RAID por software", ["mdadm"], "optional", _ALL("mdadm")),
    ("rsync", "Clonagem para disco menor", ["rsync"], "recommended", _ALL("rsync")),
    ("sleuthkit", "Recuperar arquivos apagados (NTFS, FAT, exFAT, ext2/3)", ["fls", "icat"], "recommended",
     _ALL("sleuthkit")),
    ("testdisk", "Encontrar partições perdidas (TestDisk)", ["testdisk"], "recommended", _ALL("testdisk")),
    ("photorec", "Busca profunda por tipo de arquivo (PhotoRec)", ["photorec"], "recommended",
     {"arch": "testdisk", "debian": "testdisk", "fedora": "testdisk", "suse": "photorec"}),
    ("nvme-cli", "Apagamento seguro de SSDs NVMe", ["nvme"], "optional", _ALL("nvme-cli")),
    ("fstrim", "TRIM de SSDs", ["fstrim", "blkdiscard"], "recommended",
     {"arch": "util-linux", "debian": "util-linux", "fedora": "util-linux", "suse": "util-linux"}),
]

KMODS = {"device-mapper": ["dm_mod", "dm_crypt"]}
FS_MODULES = [("ext4", "ext4"), ("vfat", "vfat"), ("ntfs3", "ntfs3"), ("exfat", "exfat"), ("btrfs", "btrfs"),
              ("xfs", "xfs"), ("f2fs", "f2fs")]


def _debian_pkexec() -> str:
    """Debian 12+/Ubuntu 23.04+ têm o pacote 'pkexec'; versões anteriores usam 'policykit-1'."""
    if B.which("apt-cache"):
        rc, out = B.run_user(["apt-cache", "show", "pkexec"], timeout=10)
        if rc != 0 or "Package: pkexec" not in out:
            return "policykit-1"
    return "pkexec"


def pkg_for(component: str, family: Optional[str] = None) -> Optional[str]:
    family = family or DISTRO.family
    for key, _, _, _, pkgs in COMPONENTS:
        if key == component:
            if not family:
                return None
            if key == "pkexec" and family == "debian" and family == DISTRO.family:
                return _debian_pkexec()
            return pkgs.get(family)
    return None


def pkg_for_tool(tool: str) -> str:
    for key, _, tools, _, pkgs in COMPONENTS:
        if tool in tools:
            return pkgs.get(DISTRO.family) or pkgs["arch"]
    return tool


# ================================================================ diagnóstico
def fs_supported(fs: str) -> bool:
    try:
        with open("/proc/filesystems") as f:
            if any(line.split()[-1] == fs for line in f if line.strip()):
                return True
    except OSError:
        pass
    return os.path.isdir(f"/sys/module/{fs}") or module_available(fs)


def run_diagnostics() -> list[Check]:
    ch: list[Check] = []
    d = DISTRO
    # ---- sistema
    if d.family:
        ch.append(Check("Sistema", "Distribuição", "ok", f"{d.name} · família {FAMILY_NAME[d.family]} · "
                        f"pacotes via {d.pm}"))
    else:
        ch.append(Check("Sistema", "Distribuição", "warn", f"{d.name}: família não reconhecida. O DiskScope funciona, "
                        "mas não consegue instalar dependências sozinho."))
    if d.immutable:
        ch.append(Check("Sistema", "Sistema imutável", "warn", "Distribuição imutável (ostree/MicroOS): os pacotes "
                        "precisam ser instalados manualmente e exigem reiniciar. Use “Copiar comando”."))
    ch.append(Check("Sistema", "Kernel", "info", f"{platform.release()} · {platform.machine()}"))
    de = os.environ.get("XDG_CURRENT_DESKTOP") or os.environ.get("DESKTOP_SESSION") or "desconhecida"
    sess = os.environ.get("XDG_SESSION_TYPE", "?")
    ch.append(Check("Sistema", "Área de trabalho", "info", f"{de} · sessão {sess}"))
    if os.environ.get("APPIMAGE"):
        ch.append(Check("Sistema", "Execução", "ok", f"AppImage: {os.environ['APPIMAGE']}"))
    else:
        ch.append(Check("Sistema", "Execução", "info", "Executando fora de um AppImage (código-fonte ou extraído)."))

    # ---- pacotes
    for key, purpose, tools, level, pkgs in COMPONENTS:
        missing = [t for t in tools if not B.which(t)]
        pkg = pkg_for(key) if (missing and d.family) else (pkgs.get(d.family) if d.family else None)
        name = f"{purpose}"
        if not missing:
            ch.append(Check("Programas", name, "ok", f"{pkg or key} · {', '.join(tools)}"))
            continue
        lvl = {"required": "error", "recommended": "warn", "optional": "info"}[level]
        tag = {"required": "Necessário", "recommended": "Recomendado", "optional": "Opcional"}[level]
        det = f"{tag} — falta: {', '.join(missing)}" + (f" (pacote {pkg})" if pkg else "")
        ch.append(Check("Programas", name, lvl, det, ("install", [pkg]) if pkg else None, f"Instalar {pkg}"
                        if pkg else ""))

    # ---- privilégios
    agent = polkit_agent()
    if agent:
        ch.append(Check("Privilégios", "Agente de autenticação (janela de senha)", "ok", agent))
    else:
        pkg = agent_package(de, d.family)
        ch.append(Check("Privilégios", "Agente de autenticação (janela de senha)", "warn",
                        "Nenhum agente do polkit foi encontrado em execução. Sem ele, a janela de senha não aparece "
                        "ao autenticar." + (f" Instale {pkg} e reinicie a sessão." if pkg else ""),
                        ("install", [pkg]) if pkg else None, f"Instalar {pkg}" if pkg else ""))
    st = B.integration_state()
    ch.append(Check("Privilégios", "Integração com o polkit", {"ok": "ok", "old": "warn", "none": "info"}[st],
                    {"ok": "Instalada: a janela de senha mostra o nome do DiskScope.",
                     "old": "Instalada, mas desatualizada para esta versão.",
                     "none": "Opcional: faz a janela de senha mostrar “DiskScope” em vez de “bash”."}[st],
                    ("integrate",) if st != "ok" else None,
                    {"old": "Atualizar integração", "none": "Instalar integração"}.get(st, "")))
    ch.append(Check("Privilégios", "Sessão de administrador", "ok" if B.ROOT.alive else "info",
                    f"Ativa (ajudante {B.ROOT.mode})" if B.ROOT.alive else "Não autenticado (modo somente leitura)."))

    # ---- kernel
    if B.dm_available():
        ch.append(Check("Kernel", "device-mapper (LUKS e LVM)", "ok", "Disponível"))
    elif module_available("dm_mod"):
        ch.append(Check("Kernel", "device-mapper (LUKS e LVM)", "warn", "Módulo não carregado: não dá para abrir "
                        "volumes criptografados nem ativar volumes LVM.", ("modprobe", ["dm_mod", "dm_crypt"]),
                        "Carregar módulo"))
    else:
        ch.append(Check("Kernel", "device-mapper (LUKS e LVM)", "warn", "Não disponível neste kernel: LUKS e LVM "
                        "ficam limitados (criar funciona, abrir/ativar não)."))
    if B.which("mdadm"):
        md = B.md_available() or module_available("md_mod")
        ch.append(Check("Kernel", "RAID por software (md)", "ok" if md else "info",
                        "Disponível" if md else "Driver md não encontrado neste kernel: RAID indisponível."))
    for label, fs in FS_MODULES:
        ok = fs_supported(fs)
        if fs == "ntfs3" and not ok and B.which("mount.ntfs-3g"):
            ch.append(Check("Kernel", "Montar NTFS", "ok", "via ntfs-3g (FUSE)"))
            continue
        ch.append(Check("Kernel", f"Montar {label}", "ok" if ok else "info",
                        "Suportado" if ok else "Sem suporte no kernel: dá para formatar, mas não montar."))

    # ---- SSD
    try:
        ssds = [d for d in B.scan() if not d.rota and B.trim_supported(d) and not d.name.startswith("loop")]
    except Exception:
        ssds = []
    if ssds:
        en, act = B.trim_timer_state()
        names = ", ".join(d.name for d in ssds)
        if en is None:
            ch.append(Check("SSD", "TRIM semanal", "info", f"SSD(s): {names}. Sem systemd/fstrim.timer — use o TRIM "
                            "manual no painel do disco."))
        elif en:
            ch.append(Check("SSD", "TRIM semanal", "ok", f"Ativado (fstrim.timer) · SSD(s): {names}"))
        else:
            ch.append(Check("SSD", "TRIM semanal", "warn", f"Desativado. SSD(s): {names}. Ativar mantém o desempenho "
                            "e a vida útil.", ("trimtimer",), "Ativar TRIM semanal"))

    # ---- serviços
    if B.which("udisksctl"):
        rc, out = B.run_user(["udisksctl", "status"], timeout=8)
        if rc == 0:
            ch.append(Check("Serviços", "udisks2", "ok", "Em execução"))
        else:
            ch.append(Check("Serviços", "udisks2", "warn", "Serviço parado: montar vai pedir senha de "
                            "administrador.", ("udisks",), "Iniciar serviço"))
    return ch




def report(checks: list, version: str) -> str:
    return _report(checks, "DiskScope", version)
