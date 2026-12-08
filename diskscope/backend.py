"""DiskScope backend: leitura de discos, operações de particionamento e recursos extras.

Toda operação privilegiada passa pelo ajudante root (helper_script.HELPER), aberto uma
vez por sessão via pkexec. Nada é executado através de um shell: cada comando é uma lista
de argumentos e o ajudante só aceita programas da lista permitida.
"""
from __future__ import annotations

import base64
import copy
import glob
import json
import os
import re
import secrets
import shlex
from dataclasses import dataclass, field
from typing import Callable, Optional

from scopekit.root import (  # noqa: F401  (reexportados para o resto do app)
    AuthError, C, Cmd, RootHelper, Step, StepContext, clean_env, run_steps, run_user, set_default_root, which,
    SYS_PATH)

_REEXPORTS = (AuthError, clean_env, SYS_PATH)
from .helper_script import HELPER, POLICY, INSTALLED_HELPER, POLICY_PATH

KiB = 1024
MiB = 1024 * 1024
GiB = 1024 ** 3
q = shlex.quote



def human(n: Optional[int], dec: int = 1) -> str:
    if n is None:
        return "—"
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB", "PB"):
        if abs(n) < 1024 or unit == "PB":
            if unit == "B":
                return f"{int(n)} B"
            return f"{n:.{dec}f} {unit}".replace(".", ",")
        n /= 1024
    return str(n)


def align_up(v: int, a: int) -> int:
    return ((v + a - 1) // a) * a


def align_down(v: int, a: int) -> int:
    return (v // a) * a


def mem_available() -> int:
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) * 1024
    except OSError:
        pass
    return 0


# ------------------------------------------------------------------ ajudante root (scopekit)
class DiskRoot(RootHelper):
    def write_fstab(self, content: str, new_dirs: list, on_line=None) -> tuple[int, str]:
        b64 = base64.b64encode(content.encode()).decode()
        return self.op("FSTAB", [b64, len(new_dirs), *new_dirs], on_line)


ROOT = DiskRoot("diskscope", HELPER, POLICY, INSTALLED_HELPER, POLICY_PATH)
set_default_root(ROOT)


def integration_state() -> str:
    return ROOT.integration()


# -------------------------------------------------------------- sistemas de arq.
@dataclass
class FSInfo:
    key: str
    name: str
    mkfs: Optional[list]          # argv com {dev} {label}
    label_opt: str = ""
    label_max: int = 16
    mbr_type: str = "83"
    gpt_type: str = "0FC63DAF-8483-4772-8E79-3D69D8477DE4"
    tools: tuple = ()
    grow: bool = False
    shrink: bool = False
    color: str = "#6b7785"


GPT_LINUX = "0FC63DAF-8483-4772-8E79-3D69D8477DE4"
GPT_MSDATA = "EBD0A0A2-B9E5-4433-87C0-68B6B72699C7"
GPT_SWAP = "0657FD6D-A4AB-43C4-84E5-0933C84B4F4F"
GPT_ESP = "C12A7328-F81F-11D2-BA4B-00A0C93EC93B"
GPT_LVM = "E6D6D379-F507-44C2-A23C-238F2A3DF928"
GPT_LUKS = "CA7D7CCB-63ED-4C53-861C-1742536059CC"

FILESYSTEMS: dict[str, FSInfo] = {
    "ext4": FSInfo("ext4", "ext4", ["mkfs.ext4", "-F"], "-L", 16, tools=("mkfs.ext4",),
                   grow=True, shrink=True, color="#3d8fd6"),
    "ext3": FSInfo("ext3", "ext3", ["mkfs.ext3", "-F"], "-L", 16, tools=("mkfs.ext3",),
                   grow=True, shrink=True, color="#3277b8"),
    "ext2": FSInfo("ext2", "ext2", ["mkfs.ext2", "-F"], "-L", 16, tools=("mkfs.ext2",),
                   grow=True, shrink=True, color="#2a6399"),
    "btrfs": FSInfo("btrfs", "Btrfs", ["mkfs.btrfs", "-f"], "-L", 255, tools=("mkfs.btrfs",),
                    grow=True, shrink=True, color="#e0883a"),
    "xfs": FSInfo("xfs", "XFS", ["mkfs.xfs", "-f"], "-L", 12, tools=("mkfs.xfs",),
                  grow=True, shrink=False, color="#b65bd6"),
    "f2fs": FSInfo("f2fs", "F2FS", ["mkfs.f2fs", "-f"], "-l", 512, tools=("mkfs.f2fs",),
                   grow=True, shrink=False, color="#d6c23d"),
    "ntfs": FSInfo("ntfs", "NTFS", ["mkfs.ntfs", "-f", "-F"], "-L", 32, mbr_type="7",
                   gpt_type=GPT_MSDATA, tools=("mkfs.ntfs",), grow=True, shrink=True, color="#2fb3a8"),
    "vfat": FSInfo("vfat", "FAT32", ["mkfs.fat", "-F", "32"], "-n", 11, mbr_type="c",
                   gpt_type=GPT_MSDATA, tools=("mkfs.fat",), grow=True, shrink=True, color="#5fbf3f"),
    "fat16": FSInfo("fat16", "FAT16", ["mkfs.fat", "-F", "16"], "-n", 11, mbr_type="e",
                    gpt_type=GPT_MSDATA, tools=("mkfs.fat",), grow=False, shrink=False, color="#4a9a30"),
    "exfat": FSInfo("exfat", "exFAT", ["mkfs.exfat"], "-L", 15, mbr_type="7",
                    gpt_type=GPT_MSDATA, tools=("mkfs.exfat",), color="#8bd65b"),
    "swap": FSInfo("swap", "Linux swap", ["mkswap"], "-L", 15, mbr_type="82",
                   gpt_type=GPT_SWAP, tools=("mkswap",), grow=True, shrink=True, color="#d64b4b"),
    "none": FSInfo("none", "Não formatado", None, color="#4a5563", grow=True, shrink=True),
}
FS_ALIASES = {"fat32": "vfat", "msdos": "vfat"}
OTHER_COLORS = {"crypto_LUKS": "#8a8fa0", "LVM2_member": "#c98a5b", "linux_raid_member": "#a06bc9",
                "zfs_member": "#5b8ac9", "iso9660": "#c9c95b", "squashfs": "#7a7a7a",
                "BitLocker": "#5b6bc9", "hfsplus": "#c95b8a", "apfs": "#c95b8a"}

def fs_key(fstype: Optional[str]) -> Optional[str]:
    if not fstype:
        return None
    return FS_ALIASES.get(fstype, fstype)


def fs_color(fstype: Optional[str]) -> str:
    k = fs_key(fstype)
    if k in FILESYSTEMS:
        return FILESYSTEMS[k].color
    return OTHER_COLORS.get(fstype or "", "#6b7785")


def fs_display(fstype: Optional[str]) -> str:
    k = fs_key(fstype)
    if not k:
        return "Não formatado"
    if k in FILESYSTEMS:
        return FILESYSTEMS[k].name
    return {"crypto_LUKS": "LUKS (criptografado)", "LVM2_member": "LVM (PV)", "BitLocker": "BitLocker (Windows)",
            "linux_raid_member": "RAID (md)"}.get(fstype, fstype)


def can_grow(fstype) -> bool:
    k = fs_key(fstype) or "none"
    if k == "vfat":
        return bool(which("mkfs.fat"))
    if k == "crypto_LUKS":
        return bool(which("cryptsetup"))
    return k in FILESYSTEMS and FILESYSTEMS[k].grow


def can_shrink(fstype) -> bool:
    k = fs_key(fstype) or "none"
    if k == "vfat":
        return bool(which("mkfs.fat"))
    return k in FILESYSTEMS and FILESYSTEMS[k].shrink


# ------------------------------------------------------------------ modelo
@dataclass
class Partition:
    disk: "Disk"
    path: str
    name: str
    number: int
    start: int            # bytes
    size: int             # bytes
    kind: str = "primary"  # primary | extended | logical
    fstype: Optional[str] = None
    fsver: Optional[str] = None
    label: Optional[str] = None
    uuid: Optional[str] = None
    partlabel: Optional[str] = None
    partuuid: Optional[str] = None
    parttype: Optional[str] = None
    parttypename: Optional[str] = None
    mountpoints: list = field(default_factory=list)
    fsused: Optional[int] = None
    fsavail: Optional[int] = None
    fssize: Optional[int] = None
    ro: bool = False
    swap_active: bool = False
    holders: list = field(default_factory=list)   # filhos (LUKS aberto, LVM...)
    raw: dict = field(default_factory=dict)
    pending: str = ""          # "" | "new" | "changed" (fila de operações)

    @property
    def end(self) -> int:
        return self.start + self.size

    @property
    def mounted(self) -> bool:
        return bool(self.mountpoints)

    @property
    def in_use(self) -> bool:
        return self.mounted or self.swap_active or bool(self.holders)

    @property
    def is_system(self) -> bool:
        crit = {"/", "/usr", "/var", "/boot", "/boot/efi", "/efi", "/home"}
        mps = set(self.mountpoints)
        for h in self.holders:
            mps.update(h.get("mountpoints") or [])
        return bool(mps & crit)

    @property
    def is_esp(self) -> bool:
        return (self.parttype or "").upper() == GPT_ESP or (self.parttype or "").lower() in ("0xef", "ef")

    @property
    def is_boot(self) -> bool:
        mps = set(self.mountpoints)
        return self.is_esp or bool(mps & {"/boot", "/boot/efi", "/efi"})

    @property
    def is_luks(self) -> bool:
        return self.fstype == "crypto_LUKS"

    @property
    def is_crypt(self) -> bool:
        """Volume criptografado que pode ser desbloqueado (LUKS ou BitLocker)."""
        return self.fstype in ("crypto_LUKS", "BitLocker")

    @property
    def luks_open(self) -> Optional[dict]:
        for h in self.holders:
            if h.get("type") == "crypt":
                return h
        return None

    @property
    def is_pv(self) -> bool:
        return self.fstype == "LVM2_member"

    def flags_text(self) -> str:
        bits = []
        if self.is_esp:
            bits.append("Partição de Sistema EFI")
        if self.swap_active:
            bits.append("Swap ativa")
        if "/" in self.mountpoints:
            bits.append("Sistema")
        if "/boot" in self.mountpoints or "/boot/efi" in self.mountpoints or "/efi" in self.mountpoints:
            bits.append("Inicialização")
        if self.kind == "extended":
            bits.append("Partição estendida")
        if self.kind == "logical":
            bits.append("Unidade lógica")
        if self.holders:
            bits.append("Em uso por " + ", ".join(h.get("name", "?") for h in self.holders))
        return ", ".join(bits)


@dataclass
class Free:
    disk: "Disk"
    start: int
    size: int
    in_extended: bool = False
    kind: str = "free"

    @property
    def end(self) -> int:
        return self.start + self.size


@dataclass
class Disk:
    index: int
    path: str
    name: str
    size: int
    model: str = ""
    serial: str = ""
    vendor: str = ""
    tran: str = ""
    rota: bool = False
    removable: bool = False
    ro: bool = False
    pttype: Optional[str] = None   # gpt | dos | None
    ptuuid: Optional[str] = None
    ss: int = 512                 # setor lógico
    pss: int = 512
    first_usable: int = MiB
    last_usable_end: int = 0
    parts: list = field(default_factory=list)
    segments: list = field(default_factory=list)   # nível superior (Partition/Free)
    whole_fs: Optional[str] = None                 # sistema de arquivos sem tabela
    whole_mounts: list = field(default_factory=list)
    exact: bool = True
    raw: dict = field(default_factory=dict)
    pending: bool = False

    @property
    def extended(self) -> Optional[Partition]:
        for p in self.parts:
            if p.kind == "extended":
                return p
        return None

    def logicals(self):
        return sorted([p for p in self.parts if p.kind == "logical"], key=lambda p: p.start)

    def primaries_count(self) -> int:
        return len([p for p in self.parts if p.kind in ("primary", "extended")])

    @property
    def in_use(self) -> bool:
        return any(p.in_use for p in self.parts) or bool(self.whole_mounts)

    @property
    def kind_text(self) -> str:
        if self.tran == "usb" or self.removable:
            return "Removível"
        if self.tran == "nvme" or self.name.startswith("nvme"):
            return "NVMe SSD"
        if self.name.startswith("loop"):
            return "Loop"
        return "HDD" if self.rota else "SSD"

    @property
    def table_text(self) -> str:
        return {"gpt": "GPT", "dos": "MBR (msdos)"}.get(self.pttype or "", "Sem tabela")

    def container_of(self, seg) -> list:
        if getattr(seg, "kind", "") == "logical" or getattr(seg, "in_extended", False):
            return self.inner_segments(self.extended)
        return self.segments

    def neighbors(self, p: Partition) -> tuple:
        """(Free antes ou None, Free depois ou None) no mesmo nível."""
        cont = self.container_of(p)
        for i, s in enumerate(cont):
            if s is p or (isinstance(s, Partition) and s.start == p.start and s.kind == p.kind):
                before = cont[i - 1] if i > 0 and isinstance(cont[i - 1], Free) else None
                after = cont[i + 1] if i + 1 < len(cont) and isinstance(cont[i + 1], Free) else None
                return before, after
        return None, None

    def free_after(self, p: Partition) -> int:
        return (self.neighbors(p)[1] or Free(self, 0, 0)).size

    def free_before(self, p: Partition) -> int:
        return (self.neighbors(p)[0] or Free(self, 0, 0)).size

    def inner_segments(self, ext: Optional[Partition]) -> list:
        return getattr(ext, "_inner", []) if ext else []


# ------------------------------------------------------------------- leitura
def _read_int(path: str) -> Optional[int]:
    try:
        with open(path) as f:
            return int(f.read().strip())
    except Exception:
        return None


def _active_swaps() -> set:
    out = set()
    try:
        with open("/proc/swaps") as f:
            for line in f.readlines()[1:]:
                dev = line.split()[0]
                out.add(os.path.realpath(dev))
    except Exception:
        pass
    return out


def _mps(node: dict) -> list:
    mps = node.get("mountpoints")
    if mps is None:
        mp = node.get("mountpoint")
        mps = [mp] if mp else []
    return [m for m in mps if m]


def _int(v) -> Optional[int]:
    try:
        return int(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _bool(v) -> bool:
    return v in (True, 1, "1", "true")


def scan(show_loop: bool = False) -> list[Disk]:
    rc, out = run_user(["lsblk", "-J", "-b", "-O"])
    if rc != 0:
        rc, out = run_user(["lsblk", "-J", "-b", "-o",
                            "NAME,KNAME,PATH,TYPE,SIZE,FSTYPE,LABEL,UUID,PARTLABEL,PARTUUID,PARTTYPE,"
                            "MOUNTPOINT,FSUSED,FSAVAIL,FSSIZE,MODEL,SERIAL,TRAN,ROTA,RM,RO,PTTYPE,PTUUID,"
                            "LOG-SEC,PHY-SEC,VENDOR"])
    try:
        data = json.loads(out).get("blockdevices", [])
    except Exception:
        data = []
    swaps = _active_swaps()
    disks: list[Disk] = []
    idx = 0
    for node in data:
        t = node.get("type")
        name = node.get("name") or node.get("kname")
        if t not in ("disk", "loop"):
            continue
        if name.startswith(("zram", "ram", "sr", "fd")):
            continue
        size = _int(node.get("size")) or 0
        if size == 0:
            continue
        if t == "loop" and not show_loop:
            continue
        if t == "loop" and node.get("fstype") == "squashfs":
            continue
        path = node.get("path") or "/dev/" + name
        d = Disk(index=idx, path=path, name=name, size=size,
                 model=(node.get("model") or "").strip(), serial=(node.get("serial") or "").strip(),
                 vendor=(node.get("vendor") or "").strip(), tran=node.get("tran") or "",
                 rota=_bool(node.get("rota")), removable=_bool(node.get("rm")) or _bool(node.get("hotplug")),
                 ro=_bool(node.get("ro")), pttype=node.get("pttype"), ptuuid=node.get("ptuuid"),
                 ss=_int(node.get("log-sec")) or 512, pss=_int(node.get("phy-sec")) or 512, raw=node)
        idx += 1
        children = [c for c in node.get("children", []) if c.get("type") == "part"]
        if not d.pttype and not children and node.get("fstype"):
            d.whole_fs = node.get("fstype")
            d.whole_mounts = _mps(node)
        _load_layout(d, children, swaps)
        disks.append(d)
    return disks


def _load_layout(d: Disk, children: list, swaps: set):
    sf = None
    if ROOT.alive:
        rc, out = ROOT.run(["sfdisk", "-J", d.path])
        if rc == 0:
            try:
                sf = json.loads(out)["partitiontable"]
            except Exception:
                sf = None
    bynode = {c.get("path") or "/dev/" + c.get("name"): c for c in children}
    entries = []
    if sf:
        d.exact = True
        d.pttype = d.pttype or sf.get("label")
        d.ptuuid = d.ptuuid or sf.get("id")
        ss = sf.get("sectorsize", d.ss)
        d.ss = ss
        for e in sf.get("partitions", []):
            node = e["node"]
            m = re.search(r"(\d+)$", node)
            num = int(m.group(1)) if m else 0
            entries.append((node, num, e["start"] * ss, e["size"] * ss, str(e.get("type", "")),
                            e.get("name"), e.get("uuid")))
        if d.pttype == "gpt":
            d.first_usable = max(sf.get("firstlba", 34) * ss, MiB)
            d.last_usable_end = (sf.get("lastlba", d.size // ss - 34) + 1) * ss
        else:
            d.first_usable = MiB if d.size > 2 * MiB else 512
            d.last_usable_end = d.size
    else:
        d.exact = not bool(children)
        for c in children:
            kn = c.get("kname") or c.get("name")
            base = f"/sys/class/block/{kn}"
            st = _read_int(base + "/start") or 0
            sz = _read_int(base + "/size") or 0
            num = _read_int(base + "/partition") or 0
            entries.append((c.get("path") or "/dev/" + c.get("name"), num, st * 512, sz * 512,
                            str(c.get("parttype") or ""), None, None))
        d.first_usable = MiB
        d.last_usable_end = d.size - (33 * d.ss if d.pttype == "gpt" else 0)

    for node, num, start, size, ptype, sf_name, sf_uuid in entries:
        c = bynode.get(node, {})
        kind = "primary"
        if d.pttype == "dos":
            if ptype.lower().lstrip("0x") in ("5", "f", "85") or ptype.lower() in ("5", "f", "85", "0x5", "0xf"):
                kind = "extended"
            elif num >= 5:
                kind = "logical"
        p = Partition(disk=d, path=node, name=os.path.basename(node), number=num, start=start, size=size,
                      kind=kind, fstype=c.get("fstype"), fsver=c.get("fsver"), label=c.get("label"),
                      uuid=c.get("uuid"), partlabel=sf_name if sf is not None else c.get("partlabel"),
                      partuuid=(sf_uuid or c.get("partuuid") or "").lower() or None,
                      parttype=ptype if (sf is not None and ptype) else (c.get("parttype") or ptype), parttypename=c.get("parttypename"),
                      mountpoints=_mps(c), fsused=_int(c.get("fsused")), fsavail=_int(c.get("fsavail")),
                      fssize=_int(c.get("fssize")), ro=_bool(c.get("ro")),
                      swap_active=os.path.realpath(node) in swaps, raw=c)
        if kind == "extended":
            p.fstype = None
        p.holders = [_holder(h) for h in c.get("children", [])]
        d.parts.append(p)

    _probe_missing(d)
    # extended aproximada sem root: abrange as lógicas
    ext = d.extended
    if ext and not sf:
        lg = d.logicals()
        if lg:
            ext.size = max(ext.size, lg[-1].end - ext.start)
    _compute_segments(d)


def _probe_missing(d: Disk):
    """Sem banco do udev (ou recém-criado), consulta blkid diretamente."""
    miss = [p for p in d.parts if p.kind != "extended" and not p.fstype and not p.raw.get("fstype")]
    if not miss or not ROOT.alive:
        return
    rc, out = ROOT.run(["blkid", "-p", "-o", "export"] + [p.path for p in miss])
    cur: dict = {}
    blocks = []
    for line in out.splitlines() + [""]:
        if not line.strip():
            if cur:
                blocks.append(cur)
            cur = {}
            continue
        if "=" in line:
            k, v = line.split("=", 1)
            cur[k] = v
    byname = {b.get("DEVNAME"): b for b in blocks}
    for p in miss:
        b = byname.get(p.path)
        if not b:
            continue
        if b.get("USAGE") in ("filesystem", "other", "crypto", "raid"):
            p.fstype = b.get("TYPE")
        p.label = p.label or b.get("LABEL")
        p.uuid = p.uuid or b.get("UUID")
        p.fsver = p.fsver or b.get("VERSION")
        p.partlabel = p.partlabel or b.get("PART_ENTRY_NAME")
        p.partuuid = p.partuuid or b.get("PART_ENTRY_UUID")
        p.parttype = p.parttype or b.get("PART_ENTRY_TYPE")


def _holder(h: dict) -> dict:
    """Dispositivo que depende da partição (LUKS aberto, LV do LVM, RAID...)."""
    kids = [_holder(k) for k in h.get("children", [])]
    mps = _mps(h)
    for k in kids:
        mps += k["mountpoints"]
    return {"name": h.get("name"), "type": h.get("type"), "fstype": h.get("fstype"),
            "path": h.get("path") or "/dev/mapper/" + (h.get("name") or ""), "label": h.get("label"),
            "uuid": h.get("uuid"), "size": _int(h.get("size")), "fsused": _int(h.get("fsused")),
            "fssize": _int(h.get("fssize")), "fsavail": _int(h.get("fsavail")),
            "own_mounts": _mps(h), "mountpoints": mps, "children": kids}


def _compute_segments(d: Disk):
    d.segments = []
    if not d.pttype:
        return
    top = sorted([p for p in d.parts if p.kind != "logical"], key=lambda p: p.start)
    cur = d.first_usable
    for p in top:
        if p.start - cur >= MiB:
            d.segments.append(Free(d, cur, p.start - cur))
        d.segments.append(p)
        if p.kind == "extended":
            inner = []
            icur = p.start
            for lg in d.logicals():
                if lg.start - icur >= 2 * MiB:
                    inner.append(Free(d, icur, lg.start - icur, in_extended=True))
                inner.append(lg)
                icur = lg.end
            if p.end - icur >= 2 * MiB:
                inner.append(Free(d, icur, p.end - icur, in_extended=True))
            p._inner = inner
        cur = max(cur, p.end)
    if d.last_usable_end - cur >= MiB:
        d.segments.append(Free(d, cur, d.last_usable_end - cur))


# ============================================================ blocos comuns
def reread(disk: str) -> list:
    return [C("partprobe", disk, soft=True), C("partx", "-u", disk, soft=True),
            C("partx", "-a", disk, soft=True), C("udevadm", "settle", soft=True)]


def kernel_resize(p: Partition, new_start: int, new_size: int) -> list:
    d = p.disk.path
    return [C("partx", "-u", "--nr", p.number, d, soft=True)] + reread(d)


def sfdisk_set(p: Partition, start: Optional[int], size: int, move: bool = False) -> Cmd:
    ss = p.disk.ss
    spec = f"{start // ss if start is not None else ''},{size // ss}\n"
    argv = ["sfdisk", "--no-reread", "--no-tell-kernel", "--force", "-N", str(p.number)]
    if move:
        argv += [f"--move-data=/var/tmp/diskscope-move-{p.name}.log"]
    return Cmd(argv + [p.disk.path], input=spec.encode())


def release_cmds(p: Partition) -> list:
    """Desativa swap, desmonta e fecha o LUKS da partição (na ordem certa)."""
    cmds = []
    if p.swap_active:
        cmds.append(C("swapoff", p.path))
    for h in p.holders:
        if h.get("type") == "crypt":
            for k in h.get("children", []):
                for mp in sorted(k.get("own_mounts") or [], key=len, reverse=True):
                    cmds.append(C("umount", mp))
            for mp in sorted(h.get("own_mounts") or [], key=len, reverse=True):
                cmds.append(C("umount", mp))
            cmds.append(C("cryptsetup", "close", h["name"]))
    for mp in sorted(p.mountpoints, key=len, reverse=True):
        cmds.append(C("umount", mp))
    return cmds


def release_steps(p: Partition) -> list:
    cmds = release_cmds(p)
    return [Step("Liberar volume (desmontar/fechar)", cmds)] if cmds else []


def check_holders(p: Partition):
    for h in p.holders:
        if h.get("type") != "crypt":
            raise ValueError(f"A partição está em uso por {h.get('name')} ({h.get('type')}). "
                             "Desative-o antes (página LVM ou RAID).")
        for k in h.get("children", []):
            if k.get("type") not in (None, "crypt") and k.get("type") != "part":
                raise ValueError(f"O volume criptografado contém {k.get('type')} ativo ({k.get('name')}). "
                                 "Desative-o antes.")


def mkfs_argv(fs: str, dev: str, label: str = "") -> Optional[list]:
    info = FILESYSTEMS[fs]
    if not info.mkfs:
        return None
    argv = list(info.mkfs)
    if label:
        if fs in ("vfat", "fat16"):
            label = label.upper()
        argv += [info.label_opt, label[:info.label_max]]
    return argv + [dev]


def with_tmpmount(ctx: StepContext, dev: str, fn: Callable[[str], int], ro: bool = False) -> int:
    rc, out = ctx.run(C("mktemp", "-d", "/tmp/diskscope.XXXXXX"))
    if rc != 0:
        return rc
    m = out.strip().splitlines()[-1]
    rc, _ = ctx.run(C("mount", *(["-o", "ro"] if ro else []), dev, m))
    if rc != 0:
        ctx.run(C("rmdir", m, soft=True))
        return rc
    try:
        rc = fn(m)
    finally:
        ctx.run(C("umount", m))
        ctx.run(C("rmdir", m))
    return rc


def fs_grow(ctx: StepContext, dev: str, k: str, mp: Optional[str] = None, uuid=None, label=None) -> int:
    """Estende o sistema de arquivos `k` em `dev` até ocupar o dispositivo inteiro."""
    if k in ("ext2", "ext3", "ext4"):
        if not mp:
            rc, _ = ctx.run(C("e2fsck", "-f", "-y", dev, ok=(0, 1, 2, 3)))
            if rc not in (0, 1, 2, 3):
                return rc
        return ctx.run(C("resize2fs", dev))[0]
    if k == "btrfs":
        if mp:
            return ctx.run(C("btrfs", "filesystem", "resize", "max", mp))[0]
        return with_tmpmount(ctx, dev, lambda m: ctx.run(C("btrfs", "filesystem", "resize", "max", m))[0])
    if k == "xfs":
        if mp:
            return ctx.run(C("xfs_growfs", mp))[0]
        return with_tmpmount(ctx, dev, lambda m: ctx.run(C("xfs_growfs", m))[0])
    if k == "ntfs":
        return ctx.run(C("ntfsresize", "-f", dev, input=b"y\n"))[0]
    if k == "f2fs":
        return ctx.run(C("resize.f2fs", dev))[0]
    if k == "swap":
        argv = ["mkswap"] + (["-U", uuid] if uuid else []) + (["-L", label] if label else []) + [dev]
        return ctx.run(Cmd(argv))[0]
    return 0


def new_uuid_cmds(k: str, dev: str) -> list:
    import uuid as _u
    return {
        "ext2": [C("e2fsck", "-f", "-y", dev, ok=(0, 1, 2, 3)), C("tune2fs", "-U", "random", dev)],
        "ext3": [C("e2fsck", "-f", "-y", dev, ok=(0, 1, 2, 3)), C("tune2fs", "-U", "random", dev)],
        "ext4": [C("e2fsck", "-f", "-y", dev, ok=(0, 1, 2, 3)), C("tune2fs", "-U", "random", dev)],
        "xfs": [C("xfs_admin", "-U", "generate", dev)],
        "btrfs": [C("btrfstune", "-f", "-u", dev, input=b"y\n")],
        "ntfs": [C("ntfslabel", "--new-serial", dev)],
        "swap": [C("swaplabel", "-U", str(_u.uuid4()), dev)],
    }.get(k)


# ============================================================ criar
def create_range(disk: Disk, seg: Free, size: int, offset: int, kind: str) -> tuple[int, int]:
    ss = disk.ss
    if kind == "logical":
        start = align_up(seg.start + offset + ss, MiB)
    else:
        start = align_up(seg.start + offset, MiB)
    limit = seg.end
    if kind == "logical" and disk.extended:
        limit = min(limit, disk.extended.end)
    end = min(start + size, align_down(limit, ss))
    if end - start < MiB:
        raise ValueError("Espaço insuficiente para a partição.")
    return start, end


def find_free(disk: Disk, start: int, end: int, logical: bool) -> Optional[Free]:
    pool = disk.inner_segments(disk.extended) if logical else disk.segments
    for s in pool:
        if isinstance(s, Free) and s.start - MiB <= start and end <= s.end + 1:
            return s
    return None


def _new_part_node(disk: Disk, start_sector: int) -> Optional[str]:
    rc, out = ROOT.run(["sfdisk", "-J", disk.path])
    if rc != 0:
        return None
    try:
        parts = json.loads(out)["partitiontable"].get("partitions", [])
    except Exception:
        return None
    align = MiB // disk.ss
    for e in parts:
        if start_sector <= e["start"] < start_sector + align * 2:
            return e["node"]
    return None


def plan_create(disk: Disk, start: int, end: int, kind: str, fs: str, label: str = "", name: str = "",
                luks_pass: Optional[str] = None, gpt_type: Optional[str] = None,
                after: Optional[Callable] = None, check_free: bool = True) -> list:
    """Cria a partição [start, end). `after(ctx, node)` roda depois (cópia, etc.)."""
    if check_free and not find_free(disk, start, end, kind == "logical"):
        raise ValueError("O espaço planejado para a nova partição não está livre.")
    ss = disk.ss
    s_sec, e_sec = start // ss, end // ss - 1
    steps = []
    if disk.pttype == "gpt":
        gtype = gpt_type or (GPT_LUKS if luks_pass else
                             (FILESYSTEMS[fs].gpt_type if fs in FILESYSTEMS and fs != "none" else GPT_LINUX))
        nm = (name or "").replace('"', "").replace("\n", "")
        spec = f"start={s_sec}, size={e_sec - s_sec + 1}, type={gtype}" + (f', name="{nm}"' if nm else "") + "\n"
        steps.append(Step(f"Criar partição GPT ({human(end - start)})",
                          [Cmd(["sfdisk", "--append", "--no-reread", "--no-tell-kernel", "--force", disk.path],
                               input=spec.encode())]))
    else:
        steps.append(Step(f"Criar partição {kind} ({human(end - start)})",
                          [C("parted", "-s", "-a", "none", disk.path, "unit", "s", "mkpart", kind,
                             f"{s_sec}s", f"{e_sec}s")]))
    steps.append(Step("Atualizar tabela no kernel", reread(disk.path)))
    if kind == "extended":
        return steps

    def finish(ctx: StepContext):
        node = _new_part_node(disk, s_sec)
        if not node:
            ctx.log("Não foi possível localizar a nova partição.")
            return 1
        ctx.log(f"Nova partição: {node}")
        num = re.search(r"(\d+)$", node).group(1)
        if disk.pttype == "dos" and (fs != "none" or luks_pass):
            t = "83" if luks_pass else FILESYSTEMS[fs].mbr_type
            ctx.run(C("sfdisk", "--no-tell-kernel", "--part-type", disk.path, num, t, soft=True))
        ctx.run_all(reread(disk.path))
        ctx.run(C("wipefs", "-a", node, soft=True))
        if after:
            return after(ctx, node)
        target = node
        if luks_pass:
            rc, _ = ctx.run(Cmd(["cryptsetup", "luksFormat", "--type", "luks2", "--batch-mode", "--key-file=-",
                                 node], input=luks_pass.encode(), secret=True))
            if rc:
                return rc
            if fs == "none":
                return 0
            mapper = "luks-" + secrets.token_hex(4)
            rc, _ = ctx.run(Cmd(["cryptsetup", "open", "--key-file=-", node, mapper],
                                input=luks_pass.encode(), secret=True))
            if rc:
                ctx.log("Volume criptografado criado, mas não foi possível abri-lo para formatar.")
                return rc
            target = f"/dev/mapper/{mapper}"
        argv = mkfs_argv(fs, target, label)
        rc = ctx.run(Cmd(argv))[0] if argv else 0
        ctx.run(C("udevadm", "settle", soft=True))
        return rc

    desc = "Formatar" if fs != "none" else "Limpar assinaturas"
    if luks_pass:
        desc = "Criptografar (LUKS2)" + (f" e formatar como {FILESYSTEMS[fs].name}" if fs != "none" else "")
    elif fs != "none":
        desc = f"Formatar como {FILESYSTEMS[fs].name}"
    if after:
        desc = "Preparar e copiar dados"
    steps.append(Step(desc, finish))
    return steps


# ============================================================ excluir/formatar
def plan_delete(p: Partition) -> list:
    if p.kind == "extended" and p.disk.logicals():
        raise ValueError("Exclua primeiro as unidades lógicas dentro da partição estendida.")
    if p.is_system:
        raise ValueError("Esta partição está em uso pelo sistema em execução e não pode ser excluída.")
    check_holders(p)
    st = release_steps(p)
    st.append(Step(f"Excluir partição {p.number}", [C("parted", "-s", p.disk.path, "rm", p.number)]))
    st.append(Step("Atualizar tabela no kernel", reread(p.disk.path)))
    return st


def plan_format(p: Partition, fs: str, label: str, set_type: bool = True, luks_pass: Optional[str] = None) -> list:
    if p.is_system:
        raise ValueError("Não é possível formatar uma partição do sistema em uso.")
    check_holders(p)
    st = release_steps(p)
    st.append(Step("Limpar assinaturas antigas", [C("wipefs", "-a", p.path)]))
    if luks_pass:
        def enc(ctx):
            rc, _ = ctx.run(Cmd(["cryptsetup", "luksFormat", "--type", "luks2", "--batch-mode", "--key-file=-",
                                 p.path], input=luks_pass.encode(), secret=True))
            if rc or fs == "none":
                return rc
            mapper = "luks-" + secrets.token_hex(4)
            rc, _ = ctx.run(Cmd(["cryptsetup", "open", "--key-file=-", p.path, mapper],
                                input=luks_pass.encode(), secret=True))
            if rc:
                return rc
            return ctx.run(Cmd(mkfs_argv(fs, f"/dev/mapper/{mapper}", label)))[0]
        st.append(Step("Criptografar (LUKS2)" + (f" e formatar como {FILESYSTEMS[fs].name}" if fs != "none" else ""),
                       enc))
        t = GPT_LUKS if p.disk.pttype == "gpt" else "83"
    else:
        argv = mkfs_argv(fs, p.path, label)
        if argv:
            st.append(Step(f"Formatar como {FILESYSTEMS[fs].name}", [Cmd(argv)]))
        t = (FILESYSTEMS[fs].gpt_type if p.disk.pttype == "gpt" else FILESYSTEMS[fs].mbr_type) if fs != "none" else None
    if set_type and t and not p.is_esp:
        st.append(Step("Ajustar tipo da partição",
                       [C("sfdisk", "--no-tell-kernel", "--part-type", p.disk.path, p.number, t)], allow_fail=True))
    st.append(Step("Atualizar kernel", reread(p.disk.path)))
    return st


# ============================================================ tamanho mínimo
def min_size(p: Partition) -> tuple[int, str]:
    """Retorna (tamanho mínimo em bytes, observação)."""
    k = fs_key(p.fstype) or "none"
    margin = lambda used: align_up(int(used * 1.05) + 64 * MiB, MiB)
    if p.pending in ("new", "fmt"):
        return 64 * MiB, "Volume ainda não criado/formatado"
    if k == "none":
        return MiB, "Sem sistema de arquivos"
    if k == "swap":
        return 64 * MiB, "A swap será recriada (mesmo UUID e rótulo)"
    if not can_shrink(p.fstype):
        return p.size, f"{fs_display(p.fstype)} não suporta redução"
    if ROOT.alive:
        if k in ("ext2", "ext3", "ext4"):
            out = ROOT.out(["resize2fs", "-P", p.path])
            hdr = ROOT.out(["dumpe2fs", "-h", p.path])
            m = re.search(r"minimum size of the filesystem:\s*(\d+)", out)
            b = re.search(r"^Block size:\s*(\d+)", hdr, re.M)
            if m and b:
                return margin(int(m.group(1)) * int(b.group(1))), "Calculado por resize2fs"
        if k == "ntfs":
            out = ROOT.out(["ntfsresize", "-f", "-i", p.path])
            m = re.search(r"You might resize at (\d+) bytes", out)
            if m:
                return margin(int(m.group(1))), "Calculado por ntfsresize"
        if k == "vfat":
            out = ROOT.out(["fsck.fat", "-n", "-v", p.path])
            bpc = re.search(r"(\d+) bytes per cluster", out)
            cl = re.search(r"(\d+)/(\d+) clusters", out)
            if bpc and cl:
                return max(margin(int(cl.group(1)) * int(bpc.group(1))), 36 * MiB), "Calculado por fsck.fat"
    if p.fsused is not None:
        return margin(p.fsused), "Baseado no espaço usado"
    return align_up(p.size // 2, MiB), "Estimativa (monte a partição para um valor preciso)"


def can_move(p: Partition) -> tuple[bool, str]:
    if p.kind != "primary":
        return False, "Partições estendidas e lógicas não podem ser movidas."
    if p.is_system:
        return False, "Partições do sistema em uso não podem ser movidas."
    try:
        check_holders(p)
    except ValueError as e:
        return False, str(e)
    if p.pending == "new":
        return False, "Aplique a criação antes de mover."
    return True, ""


# ============================================================ redimensionar/mover
def _resize_in_place(p: Partition, new_size: int, auto_unmount: bool, luks_pass: Optional[str] = None) -> list:
    k = fs_key(p.fstype) or "none"
    grow = new_size > p.size
    part = Step(f"{'Estender' if grow else 'Reduzir'} partição para {human(new_size)}",
                [sfdisk_set(p, None, new_size)] + kernel_resize(p, p.start, new_size))
    mp = p.mountpoints[0] if p.mountpoints else None
    st = []
    if p.kind == "extended":
        return [Step("Redimensionar partição estendida", part.cmds)]
    if k == "crypto_LUKS":
        h = p.luks_open
        if not grow:
            raise ValueError("Reduzir volumes criptografados não é suportado.")
        if not h:
            st.append(part)
            return st
        ifs = fs_key(h.get("fstype"))
        imp = (h.get("own_mounts") or [None])[0]
        if ifs in ("ntfs", "f2fs") and imp:
            st.append(Step("Desmontar conteúdo", [C("umount", m) for m in h["own_mounts"]]))
            imp = None
        st.append(part)
        st.append(Step("Estender o volume criptografado",
                       [Cmd(["cryptsetup", "resize", "--key-file=-", h["name"]],
                            input=(luks_pass or "").encode(), secret=True)]))
        if ifs in FILESYSTEMS and ifs != "none":
            st.append(Step(f"Estender {fs_display(ifs)} dentro do volume",
                           lambda ctx, dev=h["path"], ifs=ifs, imp=imp: fs_grow(ctx, dev, ifs, imp)))
        return st
    if grow:
        if (k in ("ntfs", "f2fs") and p.mounted) or k == "swap":
            if p.is_system and k != "swap":
                raise ValueError("Desmonte a partição antes de estender.")
            if not auto_unmount and p.mounted:
                raise ValueError("Desmonte a partição antes de estender.")
            st += release_steps(p)
            mp = None
        st.append(part)
        if k in FILESYSTEMS and k != "none":
            uuid, label, was = p.uuid, p.label, p.swap_active
            st.append(Step(f"Estender sistema de arquivos ({fs_display(p.fstype)})",
                           lambda ctx: fs_grow(ctx, p.path, k, mp, uuid, label)))
            if k == "swap" and was:
                st.append(Step("Reativar swap", [C("swapon", p.path)]))
        return st
    # reduzir
    if p.is_system and k != "btrfs":
        raise ValueError("Não é possível reduzir uma partição do sistema em uso (exceto Btrfs).")
    if k == "btrfs":
        if mp:
            st.append(Step(f"Reduzir Btrfs para {human(new_size)}",
                           [C("btrfs", "filesystem", "resize", new_size, mp)]))
        else:
            st.append(Step(f"Reduzir Btrfs para {human(new_size)}",
                           lambda ctx: with_tmpmount(ctx, p.path, lambda m: ctx.run(
                               C("btrfs", "filesystem", "resize", new_size, m))[0])))
    else:
        if p.mounted or p.swap_active:
            if not auto_unmount:
                raise ValueError("Desmonte a partição antes de reduzir.")
            st += release_steps(p)
        if k in ("ext2", "ext3", "ext4"):
            st.append(Step("Verificar sistema de arquivos", [C("e2fsck", "-f", "-y", p.path, ok=(0, 1, 2, 3))]))
            st.append(Step(f"Reduzir sistema de arquivos para {human(new_size)}",
                           [C("resize2fs", p.path, f"{new_size // 1024}K")]))
        elif k == "ntfs":
            st.append(Step("Simular redução NTFS", [C("ntfsresize", "-f", "-n", "-s", new_size, p.path)]))
            st.append(Step(f"Reduzir NTFS para {human(new_size)}",
                           [C("ntfsresize", "-f", "-s", new_size, p.path, input=b"y\n")]))
    st.append(part)
    if k == "swap":
        uuid, label, was = p.uuid, p.label, p.swap_active
        st.append(Step("Recriar swap no novo tamanho", lambda ctx: fs_grow(ctx, p.path, "swap", None, uuid, label)))
        if was:
            st.append(Step("Reativar swap", [C("swapon", p.path)]))
    return st


def _fat_rebuild(p: Partition, new_start: int, new_size: int) -> list:
    """Redimensiona/move FAT sem ferramentas extras: guarda os arquivos (na RAM, se couber),
    ajusta a partição, recria a FAT com o mesmo ID e rótulo e restaura conferindo tudo."""
    check_holders(p)
    ver = (p.fsver or "").upper()
    fat = "16" if ver in ("FAT16", "FAT12") and new_size <= 2 * GiB else "32"
    if fat == "32" and new_size < 36 * MiB:
        raise ValueError("FAT32 exige pelo menos 36 MiB.")
    vid = (p.uuid or "").replace("-", "")
    argv = ["mkfs.fat", "-F", fat]
    if re.fullmatch(r"[0-9A-Fa-f]{8}", vid):
        argv += ["-i", vid]
    if p.label:
        argv += ["-n", p.label.upper()[:11]]
    argv.append(p.path)
    mps = list(p.mountpoints)
    state = {}

    def backup(ctx):
        def inner(m):
            used = int((ROOT.out(["du", "-sb", m]).split() or ["0"])[0])
            base = "/dev/shm" if used + 64 * MiB < mem_available() * 0.4 else "/var/tmp"
            avail = ROOT.out(["df", "-B1", "--output=avail", base]).split()[-1]
            if int(avail) < used + 64 * MiB:
                ctx.log(f"Espaço insuficiente em {base} (precisa de {human(used)})")
                return 1
            bk = f"{base}/diskscope-fat-{p.name}"
            state["bk"] = bk
            ctx.log(f"Backup em {bk} ({'memória RAM' if base == '/dev/shm' else 'disco'}, {human(used)})")
            ctx.run(C("rm", "-rf", bk, soft=True))
            rc, _ = ctx.run(C("mkdir", "-p", bk + "/data"))
            return rc or ctx.run(C("cp", "-a", m + "/.", bk + "/data/"))[0]
        return with_tmpmount(ctx, p.path, inner, ro=True)

    def restore(ctx):
        bk = state.get("bk")

        def inner(m):
            rc, _ = ctx.run(C("cp", "-r", "--preserve=timestamps", bk + "/data/.", m + "/"))
            if rc == 0:
                rc, _ = ctx.run(C("diff", "-rq", bk + "/data", m))
            ctx.run(C("sync", soft=True))
            return rc
        rc = with_tmpmount(ctx, p.path, inner)
        if rc == 0:
            ctx.run(C("rm", "-rf", bk))
            ctx.log("Arquivos restaurados e conferidos.")
        else:
            ctx.log(f"ATENÇÃO: falha na restauração. Backup mantido em {bk}/data")
        return rc

    st = release_steps(p)
    st.append(Step("Guardar arquivos da FAT em backup temporário", backup))
    verb = "Mover/redimensionar" if new_start != p.start else ("Estender" if new_size > p.size else "Reduzir")
    st.append(Step(f"{verb} partição ({human(new_size)})",
                   [sfdisk_set(p, new_start, new_size)] + reread(p.disk.path)))
    st.append(Step(f"Recriar FAT{fat} (mesmo ID e rótulo)", [C("wipefs", "-a", p.path), Cmd(argv)]))
    st.append(Step("Restaurar arquivos e conferir", restore))
    for mp in sorted(mps, key=len):
        st.append(Step(f"Remontar em {mp}", [C("mount", p.path, mp)], allow_fail=True))
    return st


def plan_resize(p: Partition, new_size: int, auto_unmount: bool = True, luks_pass: Optional[str] = None) -> list:
    return plan_resize_move(p, p.start, new_size, auto_unmount, luks_pass)


def plan_resize_move(p: Partition, new_start: int, new_size: int, auto_unmount: bool = True,
                     luks_pass: Optional[str] = None) -> list:
    d = p.disk
    ss = d.ss
    new_start = align_up(new_start, MiB) if new_start != p.start else p.start
    end = align_down(new_start + new_size, MiB) if (new_start + new_size) != p.end else p.end
    end = min(end, align_down(new_start + new_size, ss))
    new_size = align_down(end - new_start, ss)
    if new_size == p.size and new_start == p.start:
        raise ValueError("O tamanho e a posição não mudaram.")
    if new_size < MiB:
        raise ValueError("Tamanho inválido.")
    k = fs_key(p.fstype) or "none"
    if k == "vfat":
        return _fat_rebuild(p, new_start, new_size)
    if new_start == p.start:
        return _resize_in_place(p, new_size, auto_unmount, luks_pass)

    ok, why = can_move(p)
    if not ok:
        raise ValueError(why)
    if (p.mounted or p.swap_active) and not auto_unmount:
        raise ValueError("Desmonte a partição antes de mover.")
    st = []
    if k in ("swap", "none"):
        st += release_steps(p)
        st.append(Step(f"Mover partição para {new_start // MiB} MiB ({human(new_size)})",
                       [sfdisk_set(p, new_start, new_size)] + reread(d.path)))
        if k == "swap":
            uuid, label, was = p.uuid, p.label, p.swap_active
            st.append(Step("Recriar swap", lambda ctx: fs_grow(ctx, p.path, "swap", None, uuid, label)))
            if was:
                st.append(Step("Reativar swap", [C("swapon", p.path)]))
        return st

    cur = p
    if new_size < p.size:
        st += _resize_in_place(p, new_size, auto_unmount)
        cur = copy.copy(p)
        cur.size = new_size
        cur.mountpoints, cur.swap_active, cur.holders = [], False, []
    else:
        st += release_steps(p)
        cur = copy.copy(p)
        cur.mountpoints, cur.swap_active, cur.holders = [], False, []
    st.append(Step(f"Mover dados para {new_start // MiB} MiB (pode demorar)",
                   [sfdisk_set(cur, new_start, cur.size, move=True), C("sync")] + reread(d.path)))
    moved = copy.copy(cur)
    moved.start = new_start
    if k in ("ext2", "ext3", "ext4"):
        st.append(Step("Verificar sistema de arquivos após mover",
                       [C("e2fsck", "-f", "-y", p.path, ok=(0, 1, 2, 3))]))
    elif k == "ntfs":
        st.append(Step("Ajustar NTFS após mover", [C("ntfsfix", "-d", p.path, soft=True)]))
    if new_size > p.size:
        st += _resize_in_place(moved, new_size, auto_unmount, luks_pass)
    return st


# ============================================================ rótulo/uuid/verificar
def plan_label(p: Partition, label: str) -> list:
    k = fs_key(p.fstype)
    dev = p.path
    mp = p.mountpoints[0] if p.mountpoints else None
    cmds = {
        "ext2": ["e2label", dev, label], "ext3": ["e2label", dev, label], "ext4": ["e2label", dev, label],
        "btrfs": ["btrfs", "filesystem", "label", mp or dev, label],
        "xfs": ["xfs_admin", "-L", label or "--", dev],
        "f2fs": ["f2fslabel", dev, label],
        "ntfs": ["ntfslabel", "-f", dev, label],
        "vfat": ["fatlabel", dev, label.upper()] if label else ["fatlabel", "-r", dev],
        "exfat": ["exfatlabel", dev, label],
        "swap": ["swaplabel", "-L", label, dev],
    }
    if k == "crypto_LUKS":
        return [Step(f"Definir rótulo LUKS '{label}'", [C("cryptsetup", "config", dev, "--label", label)])]
    if k not in cmds:
        raise ValueError("Sistema de arquivos sem suporte para rótulo.")
    st = []
    if k in ("xfs", "ntfs", "vfat", "exfat", "f2fs") and p.mounted:
        if p.is_system:
            raise ValueError("Desmonte a partição antes de alterar o rótulo.")
        st += release_steps(p)
    st.append(Step(f"Definir rótulo '{label}'", [Cmd(cmds[k])]))
    st.append(Step("Sincronizar", [C("udevadm", "trigger", "--name-match=" + dev, soft=True),
                                   C("udevadm", "settle", soft=True)]))
    return st


def plan_uuid(p: Partition) -> list:
    k = fs_key(p.fstype)
    if k == "crypto_LUKS":
        import uuid as _u
        cmds = [C("cryptsetup", "luksUUID", "--uuid", str(_u.uuid4()), "--batch-mode", p.path)]
    else:
        cmds = new_uuid_cmds(k, p.path)
    if not cmds:
        raise ValueError("Sistema de arquivos sem suporte para novo UUID.")
    if p.is_system:
        raise ValueError("Não é possível alterar o UUID de uma partição do sistema em uso.")
    st = release_steps(p) if k != "crypto_LUKS" else []
    st.append(Step("Gerar novo UUID", cmds))
    st.append(Step("Sincronizar", [C("udevadm", "trigger", soft=True), C("udevadm", "settle", soft=True)]))
    return st


def plan_check(p: Partition, repair: bool = True) -> list:
    k = fs_key(p.fstype)
    dev = p.path
    if p.mounted and k != "btrfs":
        raise ValueError("Desmonte a partição antes de verificar.")
    ext = C("e2fsck", "-f", "-y" if repair else "-n", "-v", dev, ok=(0, 1, 2, 3) if repair else (0,))
    cmds = {
        "ext2": ext, "ext3": ext, "ext4": ext,
        "btrfs": (C("btrfs", "scrub", "start", "-B", p.mountpoints[0]) if p.mounted
                  else C("btrfs", "check", *(["--repair", "--force"] if repair else ["--readonly"]), dev)),
        "xfs": C("xfs_repair", *([] if repair else ["-n"]), dev),
        "f2fs": C("fsck.f2fs", "-f", *(["-a"] if repair else []), dev),
        "ntfs": C("ntfsfix", "-d" if repair else "-n", dev),
        "vfat": C("fsck.fat", "-a" if repair else "-n", "-w", "-v", dev, ok=(0, 1) if repair else (0,)),
        "exfat": C("fsck.exfat", "-y" if repair else "-n", dev),
    }
    if k not in cmds:
        raise ValueError("Sistema de arquivos sem ferramenta de verificação.")
    return [Step("Verificar e reparar sistema de arquivos" if repair else "Verificar (somente leitura)", [cmds[k]])]


# ============================================================ tabela/disco
def plan_table(d: Disk, label: str) -> list:
    if d.in_use:
        raise ValueError("Há partições montadas ou em uso neste disco. Desmonte tudo antes.")
    return [Step("Limpar assinaturas do disco", [C("wipefs", "-a", d.path)]),
            Step(f"Criar tabela {label.upper()}", [C("parted", "-s", d.path, "mklabel", label)]),
            Step("Atualizar kernel", reread(d.path))]


def plan_wipe(d: Disk) -> list:
    if d.in_use:
        raise ValueError("Há partições montadas ou em uso neste disco. Desmonte tudo antes.")
    st = [Step(f"Limpar assinatura de {p.path}", [C("wipefs", "-a", p.path)], allow_fail=True) for p in d.parts]
    st += [Step("Apagar tabela de partições e assinaturas", [C("wipefs", "-a", "-f", d.path)]),
           Step("Zerar primeiros 1 MiB", [C("dd", "if=/dev/zero", f"of={d.path}", "bs=1M", "count=1",
                                           "conv=fsync", "status=none")]),
           Step("Atualizar kernel", reread(d.path))]
    return st


GPT_FLAGS = ["boot", "esp", "bios_grub", "legacy_boot", "msftdata", "msftres", "hidden",
             "lvm", "raid", "swap", "diag", "irst", "linux-home", "no_automount"]
DOS_FLAGS = ["boot", "esp", "lba", "hidden", "lvm", "raid", "swap", "diag", "prep", "palo"]


def read_flags(p: Partition) -> set:
    out = ROOT.out(["parted", "-m", "-s", p.disk.path, "unit", "B", "print"])
    for line in out.splitlines():
        cols = line.rstrip(";").split(":")
        if cols and cols[0] == str(p.number) and len(cols) >= 7:
            return {f.strip() for f in cols[6].split(",") if f.strip()}
    return set()


def plan_flags(p: Partition, old: set, new: set) -> list:
    cmds = [C("parted", "-s", p.disk.path, "set", p.number, f, "off") for f in sorted(old - new)]
    cmds += [C("parted", "-s", p.disk.path, "set", p.number, f, "on") for f in sorted(new - old)]
    if not cmds:
        return []
    return [Step("Alterar flags: " + ", ".join(
        [f"−{f}" for f in sorted(old - new)] + [f"+{f}" for f in sorted(new - old)]), cmds),
        Step("Atualizar kernel", reread(p.disk.path), allow_fail=True)]


PART_TYPES_GPT = [
    ("Linux filesystem", GPT_LINUX), ("EFI System", GPT_ESP), ("Linux swap", GPT_SWAP),
    ("Microsoft basic data", GPT_MSDATA), ("BIOS boot", "21686148-6449-6E6F-744E-656564454649"),
    ("Linux root (x86-64)", "4F68BCE3-E8CD-4DB1-96E7-FBCAF984B709"),
    ("Linux home", "933AC7E1-2EB4-4F13-B844-0E14E2AEF915"),
    ("Linux LVM", GPT_LVM), ("Linux RAID", "A19D880F-05FC-4D3B-A006-743F0F84911E"),
    ("Linux LUKS", GPT_LUKS),
    ("Linux extended boot (XBOOTLDR)", "BC13C2FF-59E6-4262-A352-B275FD6F7172"),
    ("Microsoft reserved", "E3C9E316-0B5C-4DB8-817D-F92DF00215AE"),
    ("Windows recovery", "DE94BBA4-06D1-4D40-A16A-BFD50179D6AC"),
]
PART_TYPES_DOS = [("Linux", "83"), ("Linux swap", "82"), ("HPFS/NTFS/exFAT", "7"), ("W95 FAT32 (LBA)", "c"),
                  ("FAT16", "e"), ("EFI (FAT)", "ef"), ("Linux LVM", "8e"), ("Linux RAID", "fd"),
                  ("Linux extended boot", "ea"), ("Oculta NTFS", "17")]


def plan_type(p: Partition, code: str) -> list:
    return [Step("Alterar tipo da partição", [C("sfdisk", "--no-tell-kernel", "--part-type", p.disk.path,
                                                p.number, code)]),
            Step("Atualizar kernel", reread(p.disk.path), allow_fail=True)]


def plan_partname(p: Partition, name: str) -> list:
    return [Step("Alterar nome da partição (GPT)", [C("sfdisk", "--no-tell-kernel", "--part-label", p.disk.path,
                                                      p.number, name)]),
            Step("Atualizar kernel", reread(p.disk.path), allow_fail=True)]


# ============================================================ copiar/clonar/ISO
def plan_paste(disk: Disk, start: int, end: int, src: Partition, new_uuid: bool = True) -> list:
    if src.mounted:
        raise ValueError("Desmonte a partição de origem antes de copiar.")
    if end - start < src.size:
        raise ValueError("O espaço de destino é menor que a partição de origem.")
    k = fs_key(src.fstype) or "none"
    gtype = src.parttype if (disk.pttype == "gpt" and src.disk.pttype == "gpt" and src.parttype) else None
    if not gtype and disk.pttype == "gpt":
        gtype = FILESYSTEMS[k].gpt_type if k in FILESYSTEMS and k != "none" else (
            GPT_LUKS if k == "crypto_LUKS" else GPT_LINUX)

    def copy_data(ctx: StepContext, node: str) -> int:
        if disk.pttype == "dos" and k in FILESYSTEMS and k != "none":
            ctx.run(C("sfdisk", "--no-tell-kernel", "--part-type", disk.path,
                      re.search(r"(\d+)$", node).group(1), FILESYSTEMS[k].mbr_type, soft=True))
        rc, _ = ctx.run(C("dd", f"if={src.path}", f"of={node}", "bs=4M", "conv=fsync", "status=progress",
                          f"count={src.size}", "iflag=count_bytes", total=src.size))
        if rc:
            return rc
        if new_uuid:
            for c in new_uuid_cmds(k, node) or []:
                rc, _ = ctx.run(c)
                if rc not in c.ok and not c.soft:
                    return rc
        if end - start > src.size and k in FILESYSTEMS and k not in ("none", "vfat", "fat16", "exfat"):
            ctx.log("Estendendo a cópia para ocupar o espaço de destino…")
            return fs_grow(ctx, node, k, None, None, src.label)
        return 0

    kind = "logical" if find_free(disk, start, end, True) and disk.pttype == "dos" and \
        not find_free(disk, start, end, False) else "primary"
    return plan_create(disk, start, end, kind, "none", gpt_type=gtype, after=copy_data)


def plan_clone_disk(src: Disk, dst: Disk, new_ids: bool = True) -> list:
    if dst.path == src.path:
        raise ValueError("Escolha um disco de destino diferente.")
    if dst.size < src.size:
        raise ValueError(f"O destino ({human(dst.size)}) é menor que a origem ({human(src.size)}).")
    if dst.in_use:
        raise ValueError("O disco de destino tem volumes montados ou em uso.")
    if any(p.mounted or p.swap_active for p in src.parts):
        raise ValueError("Desmonte todas as partições do disco de origem antes de clonar.")
    st = [Step("Limpar assinaturas do destino", [C("wipefs", "-a", "-f", dst.path)], allow_fail=True),
          Step(f"Copiar {human(src.size)} de {src.path} para {dst.path}",
               [C("dd", f"if={src.path}", f"of={dst.path}", "bs=4M", "conv=fsync", "status=progress",
                  total=src.size)])]
    if src.pttype == "gpt":
        cmds = []
        if dst.size > src.size:
            cmds.append(C("sfdisk", "--no-reread", "--no-tell-kernel", "--relocate", "gpt-bak-std", dst.path))
        if new_ids:
            import uuid as _u
            cmds.append(C("sfdisk", "--no-reread", "--no-tell-kernel", "--disk-id", dst.path,
                          str(_u.uuid4()).upper()))
            for p in src.parts:
                cmds.append(C("sfdisk", "--no-reread", "--no-tell-kernel", "--part-uuid", dst.path, p.number,
                              str(_u.uuid4()).upper()))
        if cmds:
            st.append(Step("Ajustar tabela GPT do destino" + (" (novos IDs)" if new_ids else ""), cmds))
    st.append(Step("Atualizar kernel", reread(dst.path)))
    return st


def iso_info(path: str) -> dict:
    info = {"size": os.path.getsize(path), "label": "", "windows": False, "hybrid": False}
    try:
        with open(path, "rb") as f:
            head = f.read(512)
            info["hybrid"] = head[510:512] == b"\x55\xaa"
            f.seek(32768 + 40)
            info["label"] = f.read(32).decode(errors="replace").strip()
    except OSError:
        pass
    lab = info["label"].upper()
    info["windows"] = lab.startswith(("CCCOMA", "CCSA", "CENA", "CPBA", "WIN", "ESD-ISO", "J_CCSA", "SSS_X64"))
    return info


def plan_iso(iso: str, d: Disk, verify: bool = True) -> list:
    if d.in_use:
        raise ValueError("O pendrive tem volumes montados. Desmonte-os antes.")
    size = os.path.getsize(iso)
    if size > d.size:
        raise ValueError(f"A imagem ({human(size)}) é maior que o dispositivo ({human(d.size)}).")
    st = [Step("Limpar assinaturas do dispositivo", [C("wipefs", "-a", "-f", d.path)], allow_fail=True),
          Step(f"Gravar {os.path.basename(iso)} ({human(size)})",
               [C("dd", f"if={iso}", f"of={d.path}", "bs=4M", "conv=fsync", "oflag=direct", "status=progress",
                  total=size), C("sync")])]
    if verify:
        st.append(Step("Conferir gravação (byte a byte)", [C("cmp", "-n", size, iso, d.path)]))
    st.append(Step("Atualizar kernel", reread(d.path)))
    return st


# ============================================================ LUKS
def dm_available() -> bool:
    """device-mapper (necessário para abrir LUKS e ativar volumes LVM)."""
    return os.path.exists("/sys/class/misc/device-mapper")


def luks_unlock(p: Partition, password: str, name: Optional[str] = None) -> tuple[int, str]:
    return crypt_unlock(p, password, name)


def luks_lock(p: Partition) -> tuple[int, str]:
    h = p.luks_open
    if not h:
        return 0, "Já está bloqueado."
    if p.is_system:
        return 1, "Este volume é usado pelo sistema em execução."
    for c in release_cmds(p):
        rc, out = ROOT.run(c.argv)
        if rc:
            if "busy" in out.lower():
                raise BusyError(" ".join(c.argv[1:]))
            return rc, out
    return 0, "Volume bloqueado."


# ============================================================ LVM
@dataclass
class LV:
    name: str
    vg: str
    size: int
    path: str
    active: bool
    fstype: Optional[str] = None
    label: Optional[str] = None
    mountpoints: list = field(default_factory=list)
    fsused: Optional[int] = None
    fssize: Optional[int] = None


@dataclass
class VG:
    name: str
    size: int
    free: int
    pvs: list = field(default_factory=list)   # (pv_name, size, free)
    lvs: list = field(default_factory=list)


def _lvm_json(cmd: list, key: str) -> list:
    rc, out = ROOT.run(cmd + ["--reportformat", "json", "--units", "b", "--nosuffix"])
    if rc != 0:
        return []
    try:
        start = out.index("{")
        return json.loads(out[start:])["report"][0][key]
    except Exception:
        return []


def lvm_scan() -> list[VG]:
    if not ROOT.alive or not which("lvm"):
        return []
    vgs = {v["vg_name"]: VG(v["vg_name"], _int(v["vg_size"]) or 0, _int(v["vg_free"]) or 0)
           for v in _lvm_json(["vgs", "-o", "vg_name,vg_size,vg_free"], "vg")}
    for p in _lvm_json(["pvs", "-o", "pv_name,vg_name,pv_size,pv_free"], "pv"):
        if p.get("vg_name") in vgs:
            vgs[p["vg_name"]].pvs.append((p["pv_name"], _int(p["pv_size"]) or 0, _int(p["pv_free"]) or 0))
    lvs = _lvm_json(["lvs", "-o", "lv_name,vg_name,lv_size,lv_path,lv_attr,lv_dm_path"], "lv")
    paths = [l.get("lv_dm_path") for l in lvs if l.get("lv_dm_path")]
    info = {}
    if paths:
        rc, out = run_user(["lsblk", "-J", "-b", "-o", "PATH,FSTYPE,LABEL,MOUNTPOINTS,FSUSED,FSSIZE", *paths])
        try:
            for b in json.loads(out).get("blockdevices", []):
                info[b["path"]] = b
        except Exception:
            pass
    for l in lvs:
        if l.get("vg_name") not in vgs:
            continue
        attr = l.get("lv_attr") or ""
        b = info.get(l.get("lv_dm_path") or "", {})
        vgs[l["vg_name"]].lvs.append(LV(l["lv_name"], l["vg_name"], _int(l["lv_size"]) or 0,
                                        l.get("lv_path") or f"/dev/{l['vg_name']}/{l['lv_name']}",
                                        len(attr) > 4 and attr[4] == "a", b.get("fstype"), b.get("label"),
                                        _mps(b), _int(b.get("fsused")), _int(b.get("fssize"))))
    return sorted(vgs.values(), key=lambda v: v.name)


def free_pvs() -> list[str]:
    """PVs que não pertencem a nenhum VG."""
    return [p["pv_name"] for p in _lvm_json(["pvs", "-o", "pv_name,vg_name"], "pv") if not p.get("vg_name")]


def plan_pvcreate(p: Partition) -> list:
    if p.in_use:
        raise ValueError("Desmonte a partição antes.")
    t = GPT_LVM if p.disk.pttype == "gpt" else "8e"
    return [Step("Preparar partição para LVM (PV)", [C("wipefs", "-a", p.path), C("pvcreate", "-y", p.path)]),
            Step("Ajustar tipo da partição", [C("sfdisk", "--no-tell-kernel", "--part-type", p.disk.path,
                                                p.number, t)], allow_fail=True)] + \
        [Step("Atualizar kernel", reread(p.disk.path), allow_fail=True)]


def valid_lvm_name(n: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9+_.][A-Za-z0-9+_.-]{0,126}", n or "")) and n not in (".", "..")


def plan_vgcreate(name: str, pvs: list) -> list:
    if not valid_lvm_name(name):
        raise ValueError("Nome de grupo inválido (use letras, números, _ . + -).")
    return [Step(f"Criar grupo de volumes {name}", [C("vgcreate", name, *pvs)])]


def plan_vgextend(vg: str, pv: str) -> list:
    return [Step(f"Adicionar {pv} ao grupo {vg}", [C("vgextend", vg, pv)])]


def plan_vgremove(vg: VG) -> list:
    if any(lv.mountpoints for lv in vg.lvs):
        raise ValueError("Há volumes lógicos montados neste grupo.")
    return [Step(f"Desativar grupo {vg.name}", [C("vgchange", "-an", vg.name)], allow_fail=True),
            Step(f"Remover grupo {vg.name}", [C("vgremove", "-f", vg.name)])]


def plan_lvcreate(vg: str, name: str, size: int, fs: str, label: str) -> list:
    if not valid_lvm_name(name):
        raise ValueError("Nome de volume inválido (use letras, números, _ . + -).")
    st = [Step(f"Criar volume lógico {vg}/{name} ({human(size)})",
               [C("lvcreate", "-y", "-L", f"{size // MiB}m", "-n", name, vg)])]
    argv = mkfs_argv(fs, f"/dev/{vg}/{name}", label)
    if argv:
        st.append(Step(f"Formatar como {FILESYSTEMS[fs].name}", [C("udevadm", "settle", soft=True), Cmd(argv)]))
    return st


def plan_lvextend(lv: LV, new_size: int) -> list:
    k = fs_key(lv.fstype)
    resize_fs = k in ("ext2", "ext3", "ext4", "btrfs", "xfs", "f2fs", "ntfs") and not (k in ("ntfs", "f2fs") and lv.mountpoints)
    argv = ["lvextend", "-L", f"{new_size // MiB}m"] + (["-r"] if resize_fs else []) + [lv.path]
    st = [Step(f"Estender {lv.vg}/{lv.name} para {human(new_size)}" +
               (" e o sistema de arquivos" if resize_fs else ""), [Cmd(argv)])]
    return st


def plan_lvremove(lv: LV) -> list:
    if lv.mountpoints:
        raise ValueError("Desmonte o volume lógico antes de removê-lo.")
    return [Step(f"Remover volume lógico {lv.vg}/{lv.name}", [C("lvremove", "-y", lv.path)])]


def plan_lvactivate(lv: LV, on: bool) -> list:
    return [Step(("Ativar " if on else "Desativar ") + f"{lv.vg}/{lv.name}",
                 [C("lvchange", "-ay" if on else "-an", lv.path)])]


# ============================================================ SMART
def smart_info(d: Disk) -> Optional[dict]:
    if not which("smartctl"):
        return {"error": "smartmontools não instalado"}
    if ROOT.alive:
        rc, out = ROOT.run(["smartctl", "-j", "-a", d.path])
    else:
        rc, out = run_user(["smartctl", "-j", "-a", d.path])
    try:
        j = json.loads(out[out.index("{"):])
    except Exception:
        return {"error": "Sem dados SMART (autentique-se ou o dispositivo não suporta)"}
    res = {"passed": (j.get("smart_status") or {}).get("passed"),
           "temp": (j.get("temperature") or {}).get("current"),
           "hours": (j.get("power_on_time") or {}).get("hours"),
           "cycles": j.get("power_cycle_count"),
           "model": j.get("model_name"), "firmware": j.get("firmware_version"),
           "attrs": [], "error": None}
    msgs = (j.get("smartctl") or {}).get("messages") or []
    if res["passed"] is None and msgs:
        res["error"] = msgs[0].get("string")
    for a in ((j.get("ata_smart_attributes") or {}).get("table") or []):
        res["attrs"].append((a.get("id"), a.get("name"), (a.get("raw") or {}).get("value"),
                             a.get("value"), a.get("thresh"), (a.get("when_failed") or "")))
    nv = j.get("nvme_smart_health_information_log")
    if nv:
        for k, lbl in (("percentage_used", "Desgaste (%)"), ("available_spare", "Reserva disponível (%)"),
                       ("media_errors", "Erros de mídia"), ("unsafe_shutdowns", "Desligamentos inseguros"),
                       ("data_units_written", "Unidades escritas"), ("critical_warning", "Aviso crítico")):
            if k in nv:
                res["attrs"].append(("", lbl, nv[k], "", "", ""))
    res["warn"] = [f"{n}: {v}" for (i, n, v, *_ ) in res["attrs"] if i in (5, 187, 197, 198) and (v or 0) > 0]
    return res


def find_hwscope() -> Optional[str]:
    pats = ["~/Applications/HWScope*.AppImage", "~/Aplicativos/HWScope*.AppImage", "~/Downloads/HWScope*.AppImage",
            "~/HWScope*.AppImage", "~/.local/bin/HWScope*.AppImage", "~/Desktop/HWScope*.AppImage",
            "~/Área de trabalho/HWScope*.AppImage", "/opt/HWScope*.AppImage"]
    for pat in pats:
        hits = sorted(glob.glob(os.path.expanduser(pat)))
        if hits:
            return hits[-1]
    return which("hwscope")


# ============================================================ fstab e referências
@dataclass
class FstabEntry:
    spec: str
    file: str
    vfstype: str
    mntops: str = "defaults"
    freq: str = "0"
    passno: str = "0"
    line: int = -1      # índice da linha original (-1 = nova)


def read_text(path: str) -> Optional[str]:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except PermissionError:
        if ROOT.alive:
            rc, out = ROOT.run(["cat", path])
            return out if rc == 0 else None
    except OSError:
        pass
    return None


def parse_fstab(text: str) -> list[FstabEntry]:
    out = []
    for i, line in enumerate(text.splitlines()):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        f = s.split()
        if len(f) < 3:
            continue
        unesc = lambda x: x.replace("\\040", " ").replace("\\011", "\t")
        out.append(FstabEntry(unesc(f[0]), unesc(f[1]), f[2], f[3] if len(f) > 3 else "defaults",
                              f[4] if len(f) > 4 else "0", f[5] if len(f) > 5 else "0", i))
    return out


def fstab_line(e: FstabEntry) -> str:
    esc = lambda x: x.replace(" ", "\\040").replace("\t", "\\011")
    return f"{esc(e.spec):<44} {esc(e.file):<20} {e.vfstype:<7} {e.mntops:<24} {e.freq} {e.passno}"


def build_fstab(text: str, entries: list[FstabEntry], removed: set) -> str:
    lines = text.splitlines()
    out = []
    by_line = {e.line: e for e in entries if e.line >= 0}
    for i, line in enumerate(lines):
        if i in removed:
            out.append("# removido pelo DiskScope: " + line)
        elif i in by_line:
            out.append(fstab_line(by_line[i]))
        else:
            out.append(line)
    new = [e for e in entries if e.line < 0]
    if new:
        out.append("")
        out.append("# Adicionado pelo DiskScope")
        out += [fstab_line(e) for e in new]
    return "\n".join(out) + "\n"


def fstab_defaults(fstype: Optional[str]) -> tuple[str, str, str]:
    """(tipo, opções, passno) recomendados."""
    k = fs_key(fstype)
    if k == "swap":
        return "swap", "defaults", "0"
    if k == "ntfs":
        return "ntfs3", "defaults,nofail,uid=1000,gid=1000,windows_names", "0"
    if k in ("vfat", "fat16"):
        return "vfat", "defaults,nofail,uid=1000,gid=1000,umask=022", "0"
    if k == "exfat":
        return "exfat", "defaults,nofail,uid=1000,gid=1000,umask=022", "0"
    if k == "btrfs":
        return "btrfs", "defaults,nofail,noatime,compress=zstd", "0"
    if k in ("ext2", "ext3", "ext4", "xfs", "f2fs"):
        return k, "defaults,nofail,noatime", "2"
    return k or "auto", "defaults,nofail", "0"


def spec_table(disks: list) -> dict:
    """Mapa UUID=/LABEL=/PARTUUID=/PARTLABEL= → dispositivo, a partir da leitura dos discos."""
    t = {}
    for d in disks:
        for p in d.parts:
            for key, val in (("UUID", p.uuid), ("LABEL", p.label), ("PARTUUID", p.partuuid),
                             ("PARTLABEL", p.partlabel)):
                if val:
                    t[f"{key}={val}".lower()] = p.path
            for h in p.holders:
                if h.get("uuid"):
                    t[f"UUID={h['uuid']}".lower()] = h["path"]
    return t


def resolve_spec(spec: str, table: Optional[dict] = None) -> Optional[str]:
    if table and spec.replace('"', "").lower() in table:
        return table[spec.replace('"', "").lower()]
    m = re.match(r"(UUID|LABEL|PARTUUID|PARTLABEL)=(.+)", spec)
    if m:
        p = f"/dev/disk/by-{m.group(1).lower()}/{m.group(2).strip(chr(34))}"
        return os.path.realpath(p) if os.path.exists(p) else None
    if spec.startswith("/dev/"):
        return os.path.realpath(spec) if os.path.exists(spec) else None
    return None


BOOT_FILES = ["/etc/fstab", "/etc/crypttab", "/etc/kernel/cmdline", "/boot/grub/grub.cfg",
              "/boot/refind_linux.conf"]


def find_refs(p: Partition) -> list[tuple[str, int, str]]:
    """Linhas de arquivos de montagem/boot que citam a partição (UUID, PARTUUID, rótulo ou caminho)."""
    keys = []
    if p.uuid:
        keys += [p.uuid]
    if p.partuuid:
        keys += [p.partuuid]
    if p.label:
        keys += [f"LABEL={p.label}", f"LABEL=\"{p.label}\""]
    if p.partlabel:
        keys += [f"PARTLABEL={p.partlabel}"]
    keys += [p.path + " ", p.path + "\t", p.path + "\n"]
    files = BOOT_FILES + sorted(glob.glob("/boot/loader/entries/*.conf") + glob.glob("/efi/loader/entries/*.conf") +
                                glob.glob("/boot/efi/loader/entries/*.conf"))
    out = []
    for f in files:
        txt = read_text(f)
        if not txt:
            continue
        for i, line in enumerate(txt.splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue
            l2 = line + "\n"
            if any(k and k.lower() in l2.lower() for k in keys):
                out.append((f, i, line.strip()[:160]))
    return out


# ============================================================ montagem
def current_mounts(dev: str) -> list[str]:
    real = os.path.realpath(dev)
    out = []
    try:
        with open("/proc/self/mountinfo") as f:
            for line in f:
                left, _, right = line.partition(" - ")
                parts = right.split()
                src = parts[1] if len(parts) > 1 else ""
                if src and os.path.realpath(src) == real:
                    out.append(left.split()[4].replace("\\040", " ").replace("\\011", "\t"))
    except OSError:
        pass
    return out


class BusyError(RuntimeError):
    """Desmontagem recusada porque há processos usando o volume."""


def mount(p, path: Optional[str] = None) -> tuple[int, str]:
    dev = path or p.path
    name = os.path.basename(dev)
    if current_mounts(dev):
        return 0, f"{dev} já está montado em {current_mounts(dev)[0]}"
    msgs = []
    if which("udisksctl"):
        rc, out = run_user(["udisksctl", "mount", "--no-user-interaction", "-b", dev], timeout=60)
        if rc == 0:
            return 0, out.strip()
        msgs.append(out.strip())
    if not ROOT.alive:
        return 1, (msgs[0] + "\n\n" if msgs else "") + \
            "Não foi possível montar sem privilégios. Autentique-se como administrador e tente de novo."
    mp = f"/mnt/diskscope/{name}"
    rc, out = ROOT.run(["mkdir", "-p", mp])
    if rc == 0:
        rc, out = ROOT.run(["mount", dev, mp])
    if rc == 0:
        return 0, f"Montado em {mp}"
    return rc, out.strip() or "Falha ao montar."


def busy_processes(mp: str) -> str:
    if not ROOT.alive:
        return ""
    rc, out = ROOT.run(["fuser", "-vm", mp])
    return "\n".join(out.strip().splitlines()[:16])


def unmount(p, lazy: bool = False, path: Optional[str] = None) -> tuple[int, str]:
    dev = path or p.path
    mps = sorted(current_mounts(dev), key=len, reverse=True)
    if not mps:
        return 0, f"{dev} não está montado."
    if not lazy and which("udisksctl"):
        rc, out = run_user(["udisksctl", "unmount", "--no-user-interaction", "-b", dev], timeout=60)
        if rc == 0 and not current_mounts(dev):
            return 0, f"{dev} desmontado."
        if "busy" in out.lower():
            raise BusyError(mps[0])
    if not ROOT.alive:
        return 1, "Não foi possível desmontar sem privilégios. Autentique-se como administrador."
    for mp in mps:
        rc, out = ROOT.run(["umount", *(["-l"] if lazy else []), mp])
        if rc != 0:
            if "busy" in out.lower():
                raise BusyError(mp)
            return rc, out.strip() or f"Falha ao desmontar {mp}."
        if mp.startswith("/mnt/diskscope/"):
            ROOT.run(["rmdir", mp])
    left = current_mounts(dev)
    if left and not lazy:
        return 1, "Ainda montado em: " + ", ".join(left)
    return 0, f"{dev} desmontado."


def power_off(d: Disk) -> tuple[int, str]:
    if which("udisksctl"):
        return run_user(["udisksctl", "power-off", "-b", d.path], timeout=60)
    return 1, "udisksctl não encontrado"


# ============================================================ fila de operações
@dataclass
class QOp:
    """Operação pendente. O alvo é identificado pela posição (início em bytes) que a
    partição terá no momento em que esta operação for executada."""
    kind: str                # create | delete | resize | format | paste
    disk: str
    desc: str
    target: Optional[int] = None
    args: dict = field(default_factory=dict)


QUEUEABLE = {"create", "delete", "resize", "format", "paste"}


def _find_at(d: Disk, start: int) -> Optional[Partition]:
    for p in d.parts:
        if abs(p.start - start) < MiB // 2:
            return p
    return None


def simulate(disks: list[Disk], ops: list[QOp]) -> list[Disk]:
    """Aplica as operações num modelo copiado e devolve o layout previsto."""
    sim = copy.deepcopy(disks)
    byp = {d.path: d for d in sim}
    for n, op in enumerate(ops, 1):
        d = byp.get(op.disk)
        if not d:
            continue
        d.pending = True
        a = op.args
        if op.kind in ("create", "paste"):
            fs = a.get("fs", "none")
            src = a.get("src")
            np = Partition(disk=d, path=f"{d.name}·nova{n}", name=f"nova {n}", number=0, start=a["start"],
                           size=a["end"] - a["start"], kind=a.get("kind", "primary"),
                           fstype=("crypto_LUKS" if a.get("luks") else (None if fs == "none" else fs))
                           if not src else src.get("fstype"),
                           label=a.get("label") or (src or {}).get("label") or None,
                           partlabel=a.get("name") or None, pending="new")
            if np.fstype == "vfat":
                np.fsver = "FAT32"
            d.parts.append(np)
        else:
            p = _find_at(d, op.target)
            if not p:
                continue
            if op.kind == "delete":
                d.parts.remove(p)
            elif op.kind == "resize":
                p.start, p.size = a["start"], a["size"]
                if p.fssize:
                    p.fssize = a["size"]
                    p.fsavail = max(0, a["size"] - (p.fsused or 0))
                p.pending = p.pending or "changed"
            elif op.kind == "format":
                fs = a["fs"]
                p.fstype = "crypto_LUKS" if a.get("luks") else (None if fs == "none" else fs)
                p.label = a.get("label") or None
                p.uuid = None
                p.fsused = p.fssize = p.fsavail = None
                p.mountpoints, p.holders, p.swap_active = [], [], False
                if p.pending != "new":
                    p.pending = "fmt"
    for d in sim:
        _compute_segments(d)
    return sim


def plan_op(disks: list[Disk], op: QOp, auto_unmount: bool = True) -> list:
    """Gera as etapas reais de uma operação a partir do estado atual dos discos."""
    d = next((x for x in disks if x.path == op.disk), None)
    if not d:
        raise ValueError(f"Disco {op.disk} não encontrado.")
    a = op.args
    if op.kind == "create":
        return plan_create(d, a["start"], a["end"], a.get("kind", "primary"), a.get("fs", "none"),
                           a.get("label", ""), a.get("name", ""), a.get("luks"))
    if op.kind == "paste":
        src = None
        for x in disks:
            for p in x.parts:
                if p.path == a["src"]["path"]:
                    src = p
        if not src:
            raise ValueError("A partição de origem não existe mais.")
        return plan_paste(d, a["start"], a["end"], src, a.get("new_uuid", True))
    p = _find_at(d, op.target)
    if not p:
        raise ValueError(f"A partição alvo de '{op.desc}' não foi encontrada na posição esperada.")
    if op.kind == "delete":
        return plan_delete(p)
    if op.kind == "resize":
        return plan_resize_move(p, a["start"], a["size"], auto_unmount, a.get("luks"))
    if op.kind == "format":
        return plan_format(p, a["fs"], a.get("label", ""), True, a.get("luks"))
    raise ValueError("Operação desconhecida.")


def run_queue(ops: list[QOp], log, on_op=None, on_step=None, progress=None, show_loop=True) -> tuple[bool, str]:
    """Executa a fila: cada operação é planejada sobre o estado real logo antes de rodar."""
    for i, op in enumerate(ops):
        if on_op:
            on_op(i, "run")
        log(f"\n══════ {i + 1}/{len(ops)}: {op.desc} ══════")
        try:
            disks = scan(show_loop=show_loop)
            steps = plan_op(disks, op)
        except ValueError as e:
            if on_op:
                on_op(i, "fail")
            return False, f"Operação {i + 1} ({op.desc}): {e}"
        ok, msg = run_steps(steps, log, on_step, progress)
        if not ok:
            if on_op:
                on_op(i, "fail")
            return False, f"Operação {i + 1} ({op.desc}): {msg}"
        if on_op:
            on_op(i, "ok")
    return True, f"{len(ops)} operação(ões) aplicada(s) com sucesso."


# ============================================================ SSD: TRIM
def trim_supported(d: Disk) -> bool:
    try:
        return int(d.raw.get("disc-max") or 0) > 0 and int(d.raw.get("disc-gran") or 0) > 0
    except (TypeError, ValueError):
        return False


def trim_timer_state() -> tuple[Optional[bool], Optional[bool]]:
    """(ativado, em execução) do fstrim.timer; None se systemd não estiver disponível."""
    if not which("systemctl"):
        return None, None
    rc1, out1 = run_user(["systemctl", "is-enabled", "fstrim.timer"], timeout=5)
    rc2, out2 = run_user(["systemctl", "is-active", "fstrim.timer"], timeout=5)
    if "No such file" in out1 or "not-found" in out1:
        return None, None
    return out1.strip() == "enabled", out2.strip() == "active"


def disk_mountpoints(d: Disk) -> list:
    mps = []
    for p in d.parts:
        mps += [m for m in p.mountpoints if m not in mps]
        for h in p.holders:
            mps += [m for m in h.get("mountpoints") or [] if m not in mps]
    return mps


def plan_trim(d: Disk) -> list:
    mps = disk_mountpoints(d)
    if not mps:
        raise ValueError("Nenhum volume deste disco está montado. O TRIM é feito sobre volumes montados.")
    return [Step(f"TRIM em {mp}", [C("fstrim", "-v", mp)], allow_fail=True) for mp in mps]


def plan_trim_timer(on: bool) -> list:
    return [Step(("Ativar" if on else "Desativar") + " o TRIM semanal automático (fstrim.timer)",
                 [C("systemctl", "enable" if on else "disable", "--now", "fstrim.timer")])]


# ============================================================ apagar com segurança
def erase_methods(d: Disk) -> list[tuple[str, str, str, bool]]:
    """(chave, título, descrição, disponível)."""
    nvme = d.name.startswith("nvme")
    out = [("discard", "Descarte total (TRIM do disco inteiro)",
            "Rápido (segundos). Em SSDs, os dados descartados deixam de ser legíveis. Recomendado para SSD.",
            trim_supported(d) and bool(which("blkdiscard"))),
           ("nvme", "Formatação segura NVMe (apagamento pelo firmware)",
            "O próprio SSD apaga todas as células. Requer nvme-cli.", nvme and bool(which("nvme"))),
           ("zeros", "Sobrescrever com zeros",
            "Grava zeros no disco inteiro. Lento (depende do tamanho). Indicado para HDs.", True)]
    return out


def plan_erase(d: Disk, method: str) -> list:
    if d.in_use:
        raise ValueError("Há volumes montados ou em uso neste disco. Desmonte tudo antes.")
    if any(p.is_system for p in d.parts):
        raise ValueError("Este disco contém o sistema em execução e não pode ser apagado.")
    st = [Step("Remover assinaturas e tabela de partições", [C("wipefs", "-a", "-f", d.path)], allow_fail=True)]
    if method == "discard":
        st.append(Step("Descartar todos os blocos (blkdiscard)", [C("blkdiscard", "-f", "-v", d.path)]))
    elif method == "nvme":
        st.append(Step("Formatação segura NVMe (apagamento de dados do usuário)",
                       [C("nvme", "format", d.path, "--ses=1", "--force")]))
    elif method == "zeros":
        st.append(Step(f"Sobrescrever {human(d.size)} com zeros",
                       [C("dd", "if=/dev/zero", f"of={d.path}", "bs=4M", "conv=fsync", "status=progress",
                          "iflag=count_bytes", f"count={d.size}", total=d.size)]))
    else:
        raise ValueError("Método desconhecido.")
    st.append(Step("Atualizar kernel", reread(d.path)))
    return st


# ============================================================ BitLocker
def crypt_unlock(p: Partition, password: str, name: Optional[str] = None) -> tuple[int, str]:
    """Desbloqueia LUKS ou BitLocker (senha ou chave de recuperação)."""
    if p.fstype == "BitLocker":
        name = name or ("bitlk-" + secrets.token_hex(3))
        argv = ["cryptsetup", "open", "--type", "bitlk", "--key-file=-", p.path, name]
    else:
        name = name or ("luks-" + (p.uuid or secrets.token_hex(4)))
        argv = ["cryptsetup", "open", "--key-file=-", p.path, name]
    rc, out = ROOT.run(argv, password.encode())
    ROOT.run(["udevadm", "settle"])
    if rc == 2:
        return rc, "Senha ou chave de recuperação incorreta."
    return rc, out.strip() or f"Desbloqueado como /dev/mapper/{name}"


# ============================================================ Btrfs: subvolumes e snapshots
@dataclass
class BtrfsSub:
    id: int
    path: str
    parent: int
    gen: int = 0
    readonly: bool = False
    snapshot: bool = False
    default: bool = False
    mounts: list = field(default_factory=list)


def btrfs_root_dir(p: Partition) -> str:
    return f"/mnt/diskscope/btrfs-{p.name}"


def btrfs_open(p: Partition) -> tuple[int, str]:
    """Monta o topo do Btrfs (subvolid=5) numa pasta do DiskScope para administrar subvolumes."""
    root = btrfs_root_dir(p)
    if root in current_mounts(p.path):
        return 0, root
    rc, out = ROOT.run(["mkdir", "-p", root])
    if rc == 0:
        rc, out = ROOT.run(["mount", "-o", "subvolid=5", p.path, root])
    return rc, root if rc == 0 else out.strip()


def btrfs_close(p: Partition) -> tuple[int, str]:
    root = btrfs_root_dir(p)
    if root not in current_mounts(p.path):
        return 0, ""
    rc, out = ROOT.run(["umount", root])
    if rc == 0:
        ROOT.run(["rmdir", root])
    return rc, out


def _subvol_mounts(dev: str) -> dict:
    """Caminho do subvolume (sem / inicial) → pontos de montagem, a partir do mountinfo."""
    real = os.path.realpath(dev)
    out: dict = {}
    try:
        with open("/proc/self/mountinfo") as f:
            for line in f:
                left, _, right = line.partition(" - ")
                r = right.split()
                if len(r) > 1 and os.path.realpath(r[1]) == real:
                    fields = left.split()
                    sub = fields[3].strip("/")
                    out.setdefault(sub, []).append(fields[4].replace("\\040", " "))
    except OSError:
        pass
    return out


def btrfs_list(p: Partition, root: str) -> list[BtrfsSub]:
    rc, out = ROOT.run(["btrfs", "subvolume", "list", "-p", root])
    subs = []
    for line in out.splitlines():
        m = re.match(r"ID (\d+) gen (\d+) parent (\d+) top level \d+ path (.+)$", line.strip())
        if m:
            subs.append(BtrfsSub(int(m.group(1)), m.group(4), int(m.group(3)), int(m.group(2))))
    snaps = set()
    rc, out = ROOT.run(["btrfs", "subvolume", "list", "-s", root])
    for line in out.splitlines():
        m = re.match(r"ID (\d+)", line.strip())
        if m:
            snaps.add(int(m.group(1)))
    rc, out = ROOT.run(["btrfs", "subvolume", "get-default", root])
    m = re.match(r"ID (\d+)", out.strip())
    default = int(m.group(1)) if m else 5
    mounts = _subvol_mounts(p.path)
    for s in subs:
        s.snapshot = s.id in snaps
        s.default = s.id == default
        s.mounts = [mp for mp in mounts.get(s.path, []) if mp != root]
        rc, out = ROOT.run(["btrfs", "property", "get", "-ts", f"{root}/{s.path}", "ro"])
        s.readonly = "ro=true" in out
    return subs


def btrfs_usage(root: str) -> dict:
    rc, out = ROOT.run(["btrfs", "filesystem", "usage", "-b", root])
    res = {}
    for key, rx in (("size", r"Device size:\s+(\d+)"), ("used", r"^\s*Used:\s+(\d+)"),
                    ("free", r"Free \(estimated\):\s+(\d+)")):
        m = re.search(rx, out, re.M)
        if m:
            res[key] = int(m.group(1))
    return res


def valid_subvol_name(n: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9_.@+-][A-Za-z0-9_.@+/-]{0,200}", n or "")) and ".." not in n.split("/") \
        and not n.endswith("/")


def plan_subvol_create(root: str, name: str) -> list:
    if not valid_subvol_name(name):
        raise ValueError("Nome inválido (use letras, números, @ _ . - e / para pastas).")
    return [Step(f"Criar subvolume {name}", [C("btrfs", "subvolume", "create", f"{root}/{name}")])]


def plan_snapshot(root: str, src: BtrfsSub, dest: str, readonly: bool = True) -> list:
    if not valid_subvol_name(dest):
        raise ValueError("Nome de destino inválido.")
    argv = ["btrfs", "subvolume", "snapshot"] + (["-r"] if readonly else []) + [f"{root}/{src.path}", f"{root}/{dest}"]
    st = []
    parent = dest.rsplit("/", 1)[0] if "/" in dest else ""
    if parent:
        st.append(Step(f"Criar pasta {parent}", [C("mkdir", "-p", f"{root}/{parent}")]))
    st.append(Step(f"Snapshot {'somente leitura ' if readonly else ''}de {src.path} → {dest}", [Cmd(argv)]))
    return st


def plan_subvol_delete(root: str, s: BtrfsSub) -> list:
    if s.mounts:
        raise ValueError(f"O subvolume {s.path} está montado em {', '.join(s.mounts)}. Desmonte antes.")
    if s.default:
        raise ValueError("Este é o subvolume padrão do sistema de arquivos; defina outro como padrão antes.")
    return [Step(f"Apagar subvolume {s.path}", [C("btrfs", "subvolume", "delete", f"{root}/{s.path}")])]


def plan_subvol_default(root: str, s: BtrfsSub) -> list:
    return [Step(f"Definir {s.path} como subvolume padrão", [C("btrfs", "subvolume", "set-default", s.id, root)])]


def plan_subvol_ro(root: str, s: BtrfsSub, ro: bool) -> list:
    return [Step(("Tornar somente leitura: " if ro else "Tornar gravável: ") + s.path,
                 [C("btrfs", "property", "set", "-ts", f"{root}/{s.path}", "ro", "true" if ro else "false")])]


# ============================================================ RAID por software (mdadm)
GPT_RAID = "A19D880F-05FC-4D3B-A006-743F0F84911E"
RAID_LEVELS = {"raid0": ("RAID 0 (faixas — velocidade, sem redundância)", 2),
               "raid1": ("RAID 1 (espelho — cópia idêntica em cada disco)", 2),
               "raid5": ("RAID 5 (paridade — tolera 1 disco com defeito)", 3),
               "raid6": ("RAID 6 (paridade dupla — tolera 2 discos)", 4),
               "raid10": ("RAID 10 (espelho + faixas)", 4)}


@dataclass
class MdArray:
    name: str                 # md0
    path: str
    level: str = ""
    active: bool = True
    members: list = field(default_factory=list)   # (dispositivo, estado)
    blocks: int = 0
    status: str = ""          # [UU]
    sync: str = ""            # resync = 12.5% ...
    degraded: bool = False


def md_available() -> bool:
    return os.path.exists("/proc/mdstat")


def parse_mdstat(text: str) -> list[MdArray]:
    arrays = []
    cur = None
    for line in text.splitlines():
        m = re.match(r"^(md\w+)\s*:\s*(\w+)\s*(\(\w+\))?\s*(raid\d+|linear)?\s*(.*)$", line)
        if m:
            cur = MdArray(m.group(1), f"/dev/{m.group(1)}", m.group(4) or "", m.group(2) == "active")
            for mm in re.finditer(r"(\S+?)\[(\d+)\](\((\w)\))?", m.group(5)):
                st = {"F": "com defeito", "S": "reserva", "W": "write-mostly"}.get(mm.group(4) or "", "ativo")
                cur.members.append((f"/dev/{mm.group(1)}", st))
            arrays.append(cur)
            continue
        if cur is None:
            continue
        m = re.search(r"(\d+) blocks.*?(\[\d+/\d+\])\s*(\[[U_]+\])", line)
        if m:
            cur.blocks = int(m.group(1))
            cur.status = m.group(3)
            cur.degraded = "_" in m.group(3)
        m = re.search(r"(resync|recovery|reshape|check)\s*=\s*([\d.]+%).*?(finish=\S+)?", line)
        if m:
            cur.sync = f"{m.group(1)} {m.group(2)}" + (f" ({m.group(3)})" if m.group(3) else "")
    return arrays


def md_scan() -> list[MdArray]:
    try:
        with open("/proc/mdstat") as f:
            return parse_mdstat(f.read())
    except OSError:
        return []


def plan_md_create(name: str, level: str, members: list[Partition], fs: str, label: str) -> list:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", name or ""):
        raise ValueError("Nome inválido (letras, números, _ e -).")
    title, need = RAID_LEVELS[level]
    if len(members) < need:
        raise ValueError(f"{title.split(' (')[0]} precisa de pelo menos {need} partições.")
    for p in members:
        if p.in_use or p.is_system:
            raise ValueError(f"{p.path} está em uso.")
    st = [Step("Limpar assinaturas das partições", [C("wipefs", "-a", p.path) for p in members])]
    tcmds = [C("sfdisk", "--no-tell-kernel", "--part-type", p.disk.path, p.number,
               GPT_RAID if p.disk.pttype == "gpt" else "fd", soft=True) for p in members]
    st.append(Step("Marcar partições como Linux RAID", tcmds, allow_fail=True))
    dev = f"/dev/md/{name}"
    st.append(Step(f"Criar {level.upper()} {dev} com {len(members)} partições",
                   [Cmd(["mdadm", "--create", dev, f"--level={level}", f"--raid-devices={len(members)}",
                         "--metadata=1.2", "--run", f"--name={name}"] + [p.path for p in members],
                        input=b"y\n"), C("udevadm", "settle", soft=True)]))
    argv = mkfs_argv(fs, dev, label)
    if argv:
        st.append(Step(f"Formatar o RAID como {FILESYSTEMS[fs].name}", [Cmd(argv)]))
    return st


def plan_md_stop(a: MdArray) -> list:
    if any(current_mounts(a.path)):
        raise ValueError("Desmonte o RAID antes de pará-lo.")
    return [Step(f"Parar {a.path}", [C("mdadm", "--stop", a.path)])]


def plan_md_assemble() -> list:
    return [Step("Montar (ativar) todos os RAIDs encontrados", [C("mdadm", "--assemble", "--scan", ok=(0, 1, 2))])]


def plan_md_add(a: MdArray, p: Partition) -> list:
    if p.in_use:
        raise ValueError(f"{p.path} está em uso.")
    return [Step(f"Adicionar {p.path} ao {a.name}", [C("wipefs", "-a", p.path), C("mdadm", "--manage", a.path,
                                                                                   "--add", p.path)])]


def plan_md_remove(a: MdArray, dev: str) -> list:
    return [Step(f"Marcar {dev} como com defeito e retirar do {a.name}",
                 [C("mdadm", "--manage", a.path, "--fail", dev, soft=True),
                  C("mdadm", "--manage", a.path, "--remove", dev)])]


def plan_md_destroy(a: MdArray) -> list:
    if any(current_mounts(a.path)):
        raise ValueError("Desmonte o RAID antes de apagá-lo.")
    st = [Step(f"Parar {a.path}", [C("mdadm", "--stop", a.path)])]
    st.append(Step("Apagar os metadados RAID das partições",
                   [C("mdadm", "--zero-superblock", d) for d, _ in a.members] +
                   [C("wipefs", "-a", d, soft=True) for d, _ in a.members]))
    return st


def md_config_text() -> str:
    """Linhas ARRAY para mdadm.conf (para montar os RAIDs automaticamente na inicialização)."""
    if not ROOT.alive:
        return ""
    return ROOT.out(["mdadm", "--detail", "--scan"]).strip()


# ============================================================ clonagem inteligente (disco menor)
FILES_FS = {"ext2", "ext3", "ext4", "xfs", "btrfs", "vfat", "exfat", "f2fs"}


@dataclass
class ClonePart:
    """Uma partição de origem no assistente de clonagem."""
    src: Partition
    selected: bool = True
    size: int = 0                 # tamanho no destino (bytes)
    used: Optional[int] = None    # bytes ocupados (None = desconhecido)
    minimum: int = 0
    note: str = ""

    @property
    def kind(self) -> str:
        k = fs_key(self.src.fstype) or "none"
        if k == "swap":
            return "swap"
        if k in FILES_FS:
            return "files"
        return "raw"

    def method(self) -> str:
        """raw (setor a setor) | files (copiar arquivos) | swap (recriar)."""
        if self.kind == "swap":
            return "swap"
        if self.kind == "raw":
            return "raw"
        if self.size >= self.src.size and not self.src.mounted:
            return "raw"
        return "files"

    def method_text(self) -> str:
        m = self.method()
        if m == "raw" and self.size > self.src.size + MiB and can_grow(self.src.fstype):
            return "Cópia exata + estender"
        return {"raw": "Cópia exata (setores)", "files": "Copiar arquivos", "swap": "Recriar swap"}[m]


def fs_used(p: Partition) -> Optional[int]:
    """Bytes ocupados no sistema de arquivos (monta somente leitura se preciso)."""
    if p.fsused is not None:
        return p.fsused
    k = fs_key(p.fstype)
    if k not in FILES_FS or not ROOT.alive:
        return None
    rc, out = ROOT.run(["mktemp", "-d", "/tmp/diskscope.XXXXXX"])
    if rc:
        return None
    m = out.strip().splitlines()[-1]
    used = None
    rc, _ = ROOT.run(["mount", "-o", "ro", p.path, m])
    if rc == 0:
        rc, out = ROOT.run(["df", "-B1", "--output=used", m])
        try:
            used = int(out.split()[-1])
        except (ValueError, IndexError):
            used = None
        ROOT.run(["umount", m])
    ROOT.run(["rmdir", m])
    return used


def clone_parts(src: Disk, measure: bool = True) -> list[ClonePart]:
    out = []
    for p in sorted(src.parts, key=lambda x: x.start):
        if p.kind == "extended":
            continue
        cp = ClonePart(p, size=p.size)
        if cp.kind == "files":
            cp.used = fs_used(p) if measure else p.fsused
            if cp.used is not None:
                cp.minimum = max(align_up(int(cp.used * 1.10) + 256 * MiB, MiB), 64 * MiB)
                if fs_key(p.fstype) == "vfat":
                    cp.minimum = max(cp.minimum, 36 * MiB)
                cp.minimum = min(cp.minimum, align_up(p.size, MiB))
            else:
                cp.minimum = p.size
                cp.note = "não foi possível medir o espaço usado"
        elif cp.kind == "swap":
            cp.minimum = 64 * MiB
        else:
            cp.minimum = p.size
            if fs_key(p.fstype) == "ntfs":
                cp.note = "NTFS é copiado setor a setor; para caber num espaço menor, reduza-o antes"
        out.append(cp)
    return out


def clone_span(dst: Disk, label: str) -> tuple[int, int]:
    """(primeiro byte utilizável, fim utilizável) no destino com a nova tabela."""
    end = dst.size - (34 * dst.ss if label == "gpt" else 0)
    return MiB, align_down(end, dst.ss)


def clone_layout(parts: list[ClonePart], dst: Disk, label: str) -> tuple[list, int, int]:
    """Posições no destino: [(ClonePart, início, tamanho)], fim usado, fim disponível."""
    first, last = clone_span(dst, label)
    pos = align_up(first, MiB)
    lay = []
    for cp in parts:
        if not cp.selected:
            continue
        size = align_down(cp.size, MiB) if cp.size % MiB else cp.size
        lay.append((cp, pos, size))
        pos = align_up(pos + size, MiB)
    return lay, pos, last


def clone_autofit(parts: list[ClonePart], dst: Disk, label: str, grow: bool = True) -> bool:
    """Ajusta os tamanhos para caber no destino (como “Ajustar ao destino”). Retorna se coube."""
    sel = [c for c in parts if c.selected]
    for c in sel:
        c.size = align_up(c.src.size, MiB)
    first, last = clone_span(dst, label)
    avail = last - align_up(first, MiB) - MiB * len(sel)
    need = sum(c.size for c in sel)
    flex = sorted([c for c in sel if c.minimum < c.size and c.kind != "swap"], key=lambda c: c.size, reverse=True)
    if need > avail and sum(c.size - c.minimum for c in flex) < need - avail:
        flex += [c for c in sel if c.minimum < c.size and c.kind == "swap"]   # swap só se não houver outro jeito
    if need > avail:
        excess = need - avail
        room = sum(c.size - c.minimum for c in flex)
        if room < excess:
            for c in flex:
                c.size = c.minimum
            return False
        for c in flex:     # reduz proporcionalmente à folga de cada partição
            cut = align_up(int(excess * (c.size - c.minimum) / room), MiB)
            c.size = max(c.minimum, c.size - cut)
        over = sum(c.size for c in sel) - avail
        for c in flex:
            if over <= 0:
                break
            d = min(over, c.size - c.minimum)
            c.size -= align_up(d, MiB) if c.size - align_up(d, MiB) >= c.minimum else d
            over -= d
    elif grow and sel:
        extra = align_down(avail - need, MiB)
        growable = [c for c in sel if c.kind == "files" or can_grow(c.src.fstype)]
        if growable and extra > 0:
            biggest = max(growable, key=lambda c: c.size)
            biggest.size += extra
    return sum(c.size for c in sel) <= avail


def _sfdisk_dump(d: Disk) -> tuple[dict, dict]:
    rc, out = ROOT.run(["sfdisk", "-d", d.path])
    if rc:
        raise ValueError(f"Não foi possível ler a tabela de {d.path}.")
    head, lines = {}, {}
    for line in out.splitlines():
        if " : " in line and line.startswith("/dev/"):
            node, rest = line.split(" : ", 1)
            lines[node.strip()] = rest.strip()
        elif ":" in line:
            k, v = line.split(":", 1)
            head[k.strip()] = v.strip()
    return head, lines


def _clone_script(src: Disk, lay: list, keep_ids: bool) -> str:
    head, lines = _sfdisk_dump(src)
    out = [f"label: {head.get('label', src.pttype)}"]
    if keep_ids and head.get("label-id"):
        out.append(f"label-id: {head['label-id']}")
    out.append("unit: sectors")
    out.append(f"sector-size: {src.ss}")
    out.append("")
    for cp, start, size in lay:
        rest = lines.get(cp.src.path, f"type={cp.src.parttype or '83'}")
        fields = [f.strip() for f in re.split(r",(?=(?:[^\"]*\"[^\"]*\")*[^\"]*$)", rest) if f.strip()]
        keep = [f for f in fields if not f.startswith(("start=", "size="))]
        if not keep_ids:
            keep = [f for f in keep if not f.startswith("uuid=")]
        out.append(", ".join([f"start={start // src.ss}", f"size={size // src.ss}"] + keep))
    return "\n".join(out) + "\n"


def _part_node(disk_path: str, number: int) -> Optional[str]:
    rc, out = ROOT.run(["sfdisk", "-J", disk_path])
    try:
        for e in json.loads(out)["partitiontable"]["partitions"]:
            m = re.search(r"(\d+)$", e["node"])
            if m and int(m.group(1)) == number:
                return e["node"]
    except Exception:
        pass
    return None


def _mkfs_same(k: str, dev: str, label: Optional[str], uuid: Optional[str]) -> list:
    lab = label or ""
    if k in ("ext2", "ext3", "ext4"):
        return [f"mkfs.{k}", "-F", "-q"] + (["-L", lab[:16]] if lab else []) + (["-U", uuid] if uuid else []) + [dev]
    if k == "xfs":
        return ["mkfs.xfs", "-f", "-q"] + (["-L", lab[:12]] if lab else []) + (["-m", f"uuid={uuid}"] if uuid else []) \
            + [dev]
    if k == "btrfs":
        return ["mkfs.btrfs", "-f", "-q"] + (["-L", lab] if lab else []) + (["-U", uuid] if uuid else []) + [dev]
    if k == "vfat":
        vid = (uuid or "").replace("-", "")
        return ["mkfs.fat", "-F", "32"] + (["-n", lab.upper()[:11]] if lab else []) + \
            (["-i", vid] if re.fullmatch(r"[0-9A-Fa-f]{8}", vid) else []) + [dev]
    if k == "exfat":
        return ["mkfs.exfat"] + (["-L", lab[:15]] if lab else []) + [dev]
    if k == "f2fs":
        return ["mkfs.f2fs", "-f"] + (["-l", lab] if lab else []) + [dev]
    raise ValueError(f"Sem suporte para recriar {k}.")


def _rsync(ctx: StepContext, src: str, dst: str, total: Optional[int]) -> int:
    rc, _ = ctx.run(Cmd(["rsync", "-aHAXx", "--numeric-ids", "--info=progress2", "--no-inc-recursive",
                         src.rstrip("/") + "/", dst.rstrip("/") + "/"], ok=(0, 24), total=total))
    return 0 if rc in (0, 24) else rc     # 24 = arquivos que sumiram durante a cópia (sistema em uso)


def _mount_src(ctx: StepContext, p: Partition, m: str) -> int:
    k = fs_key(p.fstype)
    if k == "btrfs":
        rc, _ = ctx.run(C("mount", "-o", "ro,subvolid=5", p.path, m, soft=True))
        if rc:
            rc, _ = ctx.run(C("mount", "-o", "subvolid=5", p.path, m))
        return rc
    if p.mountpoints:
        return ctx.run(C("mount", "--bind", p.mountpoints[0], m))[0]
    return ctx.run(C("mount", "-o", "ro", p.path, m))[0]


def _verify_files(ctx: StepContext, src: str, dst: str) -> int:
    """Compara origem e cópia (tamanho, data e permissões) sem copiar nada."""
    rc, out = ROOT.run(["rsync", "-aHAXxn", "--numeric-ids", "--out-format=%n", src.rstrip("/") + "/",
                        dst.rstrip("/") + "/"])
    diff = [l for l in out.splitlines() if l.strip() and not l.endswith("/")]
    if diff:
        ctx.log(f"Verificação: {len(diff)} arquivo(s) diferente(s) — normal se o sistema de origem estava em uso:")
        for l in diff[:20]:
            ctx.log("   " + l)
    else:
        ctx.log("Verificação: todos os arquivos conferem.")
    return 0


def _clone_files(ctx: StepContext, cp: ClonePart, node: str, keep_ids: bool, snapshots: bool,
                 verify: bool = True) -> int:
    p, k = cp.src, fs_key(cp.src.fstype)
    rc, _ = ctx.run(Cmd(_mkfs_same(k, node, p.label, p.uuid if keep_ids else None)))
    if rc:
        return rc
    rc, out = ctx.run(C("mktemp", "-d", "/tmp/diskscope.XXXXXX"))
    S = out.strip().splitlines()[-1]
    rc, out = ctx.run(C("mktemp", "-d", "/tmp/diskscope.XXXXXX"))
    D = out.strip().splitlines()[-1]
    mounted = []
    try:
        if _mount_src(ctx, p, S):
            return 1
        mounted.append(S)
        if ctx.run(C("mount", node, D))[0]:
            return 1
        mounted.append(D)
        if k != "btrfs":
            rc = _rsync(ctx, S, D, cp.used)
            if rc == 0 and verify:
                _verify_files(ctx, S, D)
            return rc
        # Btrfs: recria os subvolumes e copia cada um separadamente
        subs = btrfs_list(p, S)
        chosen = sorted([s for s in subs if snapshots or not s.snapshot], key=lambda s: s.path)
        for s in chosen:
            parent = os.path.dirname(s.path)
            if parent:
                ctx.run(C("mkdir", "-p", f"{D}/{parent}", soft=True))
            if ctx.run(C("btrfs", "subvolume", "create", f"{D}/{s.path}"))[0]:
                return 1
        rc = _rsync(ctx, S, D, None)
        for s in chosen:
            if rc:
                return rc
            ctx.log(f"Subvolume {s.path}")
            rc = _rsync(ctx, f"{S}/{s.path}", f"{D}/{s.path}", None)
        new = {x.path: x for x in btrfs_list(p, D)} if chosen else {}
        for s in chosen:
            if s.readonly and s.path in new:
                ctx.run(C("btrfs", "property", "set", "-ts", f"{D}/{s.path}", "ro", "true", soft=True))
            if s.default and s.path in new:
                ctx.run(C("btrfs", "subvolume", "set-default", new[s.path].id, D, soft=True))
        return rc
    finally:
        for m in reversed(mounted):
            ctx.run(C("umount", m, soft=True))
        ctx.run(C("rmdir", S, soft=True))
        ctx.run(C("rmdir", D, soft=True))


def plan_smart_clone(src: Disk, dst: Disk, parts: list[ClonePart], keep_ids: bool = True,
                     snapshots: bool = False, verify: bool = True) -> list:
    if dst.path == src.path:
        raise ValueError("Escolha um disco de destino diferente.")
    if dst.in_use or any(p.is_system for p in dst.parts):
        raise ValueError("O disco de destino tem volumes montados ou em uso.")
    if dst.ss != src.ss:
        raise ValueError(f"Os discos têm setores de tamanhos diferentes ({src.ss} e {dst.ss} bytes).")
    if src.pttype not in ("gpt", "dos"):
        raise ValueError("O disco de origem não tem tabela de partições.")
    if any(p.kind == "logical" for p in src.parts):
        raise ValueError("Origens MBR com partições lógicas só podem ser clonadas setor a setor.")
    label = "gpt" if src.pttype == "gpt" else "dos"
    lay, end, last = clone_layout(parts, dst, label)
    if not lay:
        raise ValueError("Nenhuma partição selecionada.")
    if end > last + MiB:
        raise ValueError(f"As partições não cabem no destino (faltam {human(end - last)}). Use “Ajustar ao destino”.")
    for cp, _, size in lay:
        if size < cp.minimum:
            raise ValueError(f"{cp.src.path}: o tamanho mínimo é {human(cp.minimum)}.")
        if cp.method() == "raw" and cp.src.mounted:
            raise ValueError(f"{cp.src.path} está montada; desmonte-a para a cópia setor a setor.")
    script = _clone_script(src, lay, keep_ids)
    st = [Step(f"Apagar o conteúdo de {dst.path}", [C("wipefs", "-a", "-f", dst.path)], allow_fail=True),
          Step(f"Criar a tabela {label.upper()} com {len(lay)} partição(ões)",
               [Cmd(["sfdisk", "--no-reread", "--no-tell-kernel", "--force", dst.path], input=script.encode())]
               + reread(dst.path)),
          Step("Copiar o código de inicialização (MBR)",
               [C("dd", f"if={src.path}", f"of={dst.path}", "bs=440", "count=1", "conv=notrunc,fsync",
                  "status=none")], allow_fail=True)]
    if label == "dos":
        gap = min(lay[0][1], min(p.start for p in src.parts)) // src.ss - 1
        if gap > 0:
            st.append(Step("Copiar a área de inicialização após o MBR (GRUB)",
                           [C("dd", f"if={src.path}", f"of={dst.path}", f"bs={src.ss}", "skip=1", "seek=1",
                              f"count={gap}", "conv=notrunc,fsync", "status=none")], allow_fail=True))
    for idx, (cp, start, size) in enumerate(lay, 1):
        p, k, meth = cp.src, fs_key(cp.src.fstype) or "none", cp.method()

        def step(ctx, cp=cp, idx=idx, size=size, p=p, k=k, meth=meth):
            node = _part_node(dst.path, idx)
            if not node:
                ctx.log("Partição de destino não encontrada.")
                return 1
            ctx.log(f"{p.path} → {node}")
            if meth == "swap":
                argv = ["mkswap"] + (["-U", p.uuid] if keep_ids and p.uuid else []) + \
                    (["-L", p.label] if p.label else []) + [node]
                return ctx.run(Cmd(argv))[0]
            if meth == "raw":
                rc, _ = ctx.run(C("dd", f"if={p.path}", f"of={node}", "bs=4M", "conv=fsync", "status=progress",
                                  "iflag=count_bytes", f"count={p.size}", total=p.size))
                if rc:
                    return rc
                if verify:
                    rc, _ = ctx.run(C("cmp", "-n", p.size, p.path, node))
                    if rc:
                        ctx.log("A verificação encontrou diferenças.")
                        return rc
                if not keep_ids:
                    for c in new_uuid_cmds(k, node) or []:
                        ctx.run(c)
                if size > p.size and k in FILESYSTEMS and k not in ("none", "vfat", "fat16", "exfat"):
                    return fs_grow(ctx, node, k, None, None, p.label)
                return 0
            return _clone_files(ctx, cp, node, keep_ids, snapshots, verify)

        desc = {"raw": "copiar setor a setor", "files": "copiar arquivos", "swap": "recriar swap"}[meth]
        st.append(Step(f"{p.name} ({fs_display(p.fstype)}, {human(size)}): {desc}", step))
    st.append(Step("Atualizar kernel", reread(dst.path)))
    return st
