"""Recuperação de dados: arquivos apagados (Sleuth Kit), busca por assinatura (PhotoRec) e
partições perdidas (TestDisk). Tudo é feito só lendo a origem; a escrita acontece apenas na
pasta de destino escolhida pelo usuário (e, ao restaurar uma partição, na tabela de partições)."""
from __future__ import annotations

import os
import re
import secrets
from dataclasses import dataclass, field
from typing import Optional

from . import backend as B

# ------------------------------------------------------------------ tipos de arquivo
CATEGORIES = {
    "Imagens": {"jpg", "jpeg", "png", "gif", "bmp", "tif", "tiff", "webp", "heic", "heif", "raw", "cr2", "cr3",
                "nef", "arw", "dng", "psd", "svg", "ico"},
    "Vídeos": {"mp4", "mkv", "avi", "mov", "wmv", "flv", "webm", "m4v", "mpg", "mpeg", "3gp", "ts"},
    "Músicas": {"mp3", "flac", "wav", "ogg", "m4a", "aac", "wma", "opus"},
    "Documentos": {"pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "odt", "ods", "odp", "txt", "rtf", "csv",
                   "md", "epub"},
    "Compactados": {"zip", "rar", "7z", "gz", "xz", "bz2", "tar", "zst", "iso"},
}

# grupos do PhotoRec (nomes aceitos no modo /cmd, conferidos com o photorec 7.1)
CARVE_GROUPS = {
    "Imagens": ["jpg", "png", "gif", "bmp", "tif", "raw", "psd"],
    "Vídeos": ["mov", "mkv", "riff", "mpg"],
    "Músicas": ["mp3", "flac", "ogg", "riff"],
    "Documentos": ["pdf", "doc", "zip", "txt"],
    "Compactados": ["zip", "rar", "7z", "gz", "xz", "bz2", "iso"],
}

# sistemas de arquivos em que o Sleuth Kit encontra nomes de arquivos apagados
NAMED_FS = {"ntfs", "vfat", "fat12", "fat16", "fat32", "exfat", "ext2", "ext3", "hfsplus", "iso9660"}
LISTABLE_FS = NAMED_FS | {"ext4"}           # ext4: lista arquivos existentes (apagados quase nunca)


def category(name: str) -> str:
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    for cat, exts in CATEGORIES.items():
        if ext in exts:
            return cat
    return "Outros"


def deleted_support(fstype: Optional[str]) -> str:
    """'names' (lista nomes apagados) | 'carve' (só busca por assinatura) | 'none'."""
    k = B.fs_key(fstype)
    if k in NAMED_FS:
        return "names"
    if k in ("ext4", "btrfs", "xfs", "f2fs", "none", None, "") or not k:
        return "carve"
    return "carve"


def missing_tools(kind: str) -> list[str]:
    need = {"files": ["fls", "icat"], "carve": ["photorec"], "lost": ["testdisk"]}[kind]
    return [t for t in need if not B.which(t)]


def new_stop() -> str:
    """Arquivo de parada: o ajudante interrompe a operação quando ele aparece."""
    return f"/dev/shm/diskscope-stop-{secrets.token_hex(8)}"


def request_stop(path: str):
    try:
        with open(path, "w"):
            pass
    except OSError:
        pass


def clear_stop(path: str):
    try:
        os.unlink(path)
    except OSError:
        pass


# ------------------------------------------------------------------ arquivos apagados
@dataclass
class FoundFile:
    inode: str
    path: str               # caminho relativo dentro do sistema de arquivos
    size: int
    mtime: str
    deleted: bool
    realloc: bool
    is_dir: bool = False

    @property
    def name(self) -> str:
        return self.path.rsplit("/", 1)[-1]

    @property
    def folder(self) -> str:
        return self.path.rsplit("/", 1)[0] if "/" in self.path else ""

    @property
    def category(self) -> str:
        return category(self.name)

    @property
    def state(self) -> tuple[str, str]:
        """(texto, nível) — nível: ok | warn | bad."""
        if not self.deleted:
            return "Existente", "ok"
        if self.realloc:
            return "Sobrescrito", "bad"
        if self.size == 0:
            return "Vazio", "warn"
        return "Recuperável", "ok"


_FLS = re.compile(r"^(?P<t>[-a-z?]/[-a-z?])\s+(?P<del>\*\s+)?(?P<ino>[0-9]+(?:-[0-9]+-[0-9]+)?)"
                  r"(?P<re>\(realloc\))?:\t(?P<rest>.*)$")


def parse_fls(out: str) -> list[FoundFile]:
    res = []
    for line in out.splitlines():
        m = _FLS.match(line)
        if not m:
            continue
        parts = m.group("rest").split("\t")
        path = parts[0]
        if not path or path in (".", ".."):
            continue
        size = 0
        if len(parts) >= 6:
            try:
                size = int(parts[5])
            except ValueError:
                size = 0
        mtime = parts[1].split(" (")[0] if len(parts) > 1 else ""
        if mtime.startswith("0000"):
            mtime = ""
        t = m.group("t")
        is_dir = t.endswith("d")
        base = path.rsplit("/", 1)[-1]
        if base.startswith("$") and "/" not in path:      # arquivos internos do NTFS ($MFT, $Bitmap…)
            continue
        res.append(FoundFile(m.group("ino"), path, size, mtime, bool(m.group("del")), bool(m.group("re")), is_dir))
    return res


def scan_files(dev: str, offset: int = 0, deleted_only: bool = True) -> list[FoundFile]:
    """Lista arquivos com o Sleuth Kit (somente leitura). offset em setores (partições perdidas)."""
    argv = ["fls", "-r", "-l", "-p"] + (["-d"] if deleted_only else []) + (["-o", str(offset)] if offset else []) \
        + [dev]
    rc, out = B.ROOT.run(argv)
    files = [f for f in parse_fls(out) if not f.is_dir]
    if rc and not files:
        msg = out.strip().splitlines()[-1] if out.strip() else "erro desconhecido"
        if "Cannot determine file system type" in out or "Possible encryption" in out:
            msg = "Sistema de arquivos não reconhecido (pode estar danificado ou criptografado)."
        raise ValueError(msg)
    return files


def safe_rel(path: str) -> str:
    """Caminho relativo seguro para gravar no destino (sem .., sem caracteres de controle)."""
    parts = []
    for p in path.replace("\\", "/").split("/"):
        p = re.sub(r"[\x00-\x1f]", "_", p).strip()
        if p in ("", ".", ".."):
            continue
        if p == "$OrphanFiles":
            p = "Sem nome"
        parts.append(p[:200])
    return "/".join(parts) or "arquivo"


def recover_files(ctx: B.StepContext, dev: str, files: list[FoundFile], dest: str, offset: int = 0,
                  stop: str = "", keep_tree: bool = True) -> int:
    fields = [dev, dest, str(offset), stop or new_stop(), str(len(files))]
    for f in files:
        rel = safe_rel(f.path if keep_tree else f.name)
        fields += [f.inode, rel]
    total = len(files)

    def on_line(line, cr=False):
        if line.startswith("__FILE "):
            _, i, n, name = line.split(" ", 3)
            ctx.progress(int(i), int(n))
            ctx.log(f"[{i}/{n}] {name}")
        elif not cr:
            ctx.log(line)
    rc, _ = B.ROOT.op("RECOVER", fields, on_line)
    ctx.progress(total, total)
    return rc


# ------------------------------------------------------------------ busca profunda (PhotoRec)
def carve_cmd(groups: list[str], freespace: bool) -> str:
    exts = []
    for g in groups:
        for e in CARVE_GROUPS.get(g, []):
            if e not in exts:
                exts.append(e)
    parts = ["partition_none", "fileopt"]
    if exts:
        parts += ["everything", "disable"] + [x for e in exts for x in (e, "enable")]
    else:
        parts += ["everything", "enable"]
    parts += ["freespace" if freespace else "wholespace", "search"]
    return ",".join(parts)


_PR_SECT = re.compile(r"(?:Reading|Analyse) sector\s+(\d+)\s*/\s*(\d+)")
_PR_FOUND = re.compile(r"(\d+)\s+files? found")


def carve(ctx: B.StepContext, dev: str, dest: str, groups: list[str], freespace: bool, stop: str) -> tuple[int, str]:
    """Roda o PhotoRec. Retorna (rc, pasta base dos resultados)."""
    state = {"found": 0, "dest": os.path.join(dest, "Recuperados"), "last": ""}

    def on_line(line, cr=False):
        m = _PR_SECT.search(line)
        if m:
            ctx.progress(int(m.group(1)), max(1, int(m.group(2))))
        f = _PR_FOUND.search(line)
        if f and int(f.group(1)) != state["found"]:
            state["found"] = int(f.group(1))
            ctx.log(f"{state['found']} arquivo(s) encontrado(s)…")
        if line.startswith("__DEST "):
            state["dest"] = line[7:].strip()
        elif "Interrompido" in line or "Unable to open" in line or "syntax error" in line.lower():
            ctx.log(line.strip())
    rc, _ = B.ROOT.op("CARVE", [dev, dest, carve_cmd(groups, freespace), stop], on_line)
    ctx.log(f"Total: {state['found']} arquivo(s) recuperado(s) em {state['dest']}.N")
    state["count"] = state["found"]
    return rc, state["dest"]


def carve_results(base: str) -> list[str]:
    """Pastas recup_dir criadas pelo PhotoRec (Recuperados.1, Recuperados.2…)."""
    parent, name = os.path.split(base)
    try:
        return sorted(os.path.join(parent, d) for d in os.listdir(parent) if d.startswith(name + "."))
    except OSError:
        return []


# ------------------------------------------------------------------ partições perdidas (TestDisk)
@dataclass
class LostPart:
    start: int              # setor
    end: int                # setor (inclusivo)
    kind: str               # texto do TestDisk ("MS Data", "Linux filesys. data"…)
    fs: str                 # "NTFS", "FAT32", "ext4"…
    label: str
    note: str = ""
    exists: bool = False    # já está na tabela atual
    flags: list = field(default_factory=list)

    @property
    def sectors(self) -> int:
        return self.end - self.start + 1

    def size(self, ss: int = 512) -> int:
        return self.sectors * ss

    @property
    def fskey(self) -> str:
        f = self.fs.lower()
        for k in ("ntfs", "fat32", "fat16", "fat12", "exfat", "ext4", "ext3", "ext2", "btrfs", "xfs", "swap",
                  "luks", "lvm", "f2fs", "hfs"):
            if f.startswith(k):
                return {"fat32": "vfat", "fat16": "vfat", "fat12": "vfat"}.get(k, k)
        return f.split()[0] if f else ""


_TD_PART = re.compile(r"^ {3,}(?P<flag>[*PLED] )?(?P<kind>\S.*?)\s{2,}(?P<s>\d+)\s+(?P<e>\d+)\s+(?P<n>\d+)"
                      r"(?:\s+\[(?P<label>.*)\])?\s*$")


def parse_testdisk(log: str) -> list[LostPart]:
    lines = log.splitlines()
    out = []
    in_search = False
    for i, line in enumerate(lines):
        if line.startswith("search_part()") or line.startswith("Results"):
            in_search = True
            continue
        if not in_search:
            continue
        m = _TD_PART.match(line)
        if not m:
            continue
        s, e = int(m.group("s")), int(m.group("e"))
        detail = lines[i + 1].strip() if i + 1 < len(lines) else ""
        fs = detail.split(",")[0].split(" blocksize")[0].strip()
        flags = [w for w in ("backup", "Backup_SB", "Recover") if w in detail]
        out.append(LostPart(s, e, m.group("kind").strip(), fs, (m.group("label") or "").strip(), detail, flags=flags))
    return out


def best_candidates(found: list[LostPart], disk_sectors: int = 0, align: int = 2048) -> list[LostPart]:
    """Remove duplicatas (superblocos de reserva, setores de boot de backup) e sobreposições."""
    uniq = {}
    for p in found:
        if p.end <= p.start or (disk_sectors and p.end >= disk_sectors):
            continue
        uniq.setdefault((p.start, p.end), p)
        if not p.flags and uniq[(p.start, p.end)].flags:
            uniq[(p.start, p.end)] = p

    def score(p):
        return (bool(p.flags), p.start % align != 0, p.start % 8 != 0, not p.label, -p.sectors)
    chosen = []
    for p in sorted(uniq.values(), key=score):
        if any(not (p.end < q.start or p.start > q.end) for q in chosen):
            continue
        chosen.append(p)
    return sorted(chosen, key=lambda p: p.start)


def scan_lost(ctx: B.StepContext, disk: B.Disk, deep: bool, stop: str) -> list[LostPart]:
    log_lines, grab = [], {"on": False}

    def on_line(line, cr=False):
        if line.startswith("__LOG_BEGIN"):
            grab["on"] = True
            return
        if line.startswith("__LOG_END"):
            grab["on"] = False
            return
        if grab["on"]:
            log_lines.append(line)
            return
        m = re.search(r"Analyse (?:sector|cylinder)\s+(\d+)\s*/\s*(\d+)", line)
        if m:
            ctx.progress(int(m.group(1)), max(1, int(m.group(2))))
        elif "Interrompido" in line:
            ctx.log(line.strip())
    rc, _ = B.ROOT.op("LOSTPART", [disk.path, "deep" if deep else "quick", stop], on_line)
    found = best_candidates(parse_testdisk("\n".join(log_lines)), disk.size // disk.ss)
    for p in found:
        p.exists = any(abs(x.start // disk.ss - p.start) <= 8 and abs((x.start + x.size) // disk.ss - 1 - p.end) <= 8
                       for x in disk.parts)
    return found


GPT_TYPES = {"ntfs": "EBD0A0A2-B9E5-4433-87C0-68B6B72699C7", "vfat": "EBD0A0A2-B9E5-4433-87C0-68B6B72699C7",
             "exfat": "EBD0A0A2-B9E5-4433-87C0-68B6B72699C7", "swap": "0657FD6D-A4AB-43C4-84E5-0933C84B4F4F",
             "lvm": "E6D6D379-F507-44C2-A23C-238F2A3DF928", "luks": "CA7D7CCB-63ED-4C53-861C-1742536059CC"}
MBR_TYPES = {"ntfs": "7", "exfat": "7", "vfat": "c", "swap": "82", "lvm": "8e"}


def restore_overlaps(disk: B.Disk, lp: LostPart) -> Optional[str]:
    ss = disk.ss
    for x in disk.parts:
        if x.kind == "extended":
            continue
        xs, xe = x.start // ss, (x.start + x.size) // ss - 1
        if not (lp.end < xs or lp.start > xe):
            return x.path
    return None


def plan_restore(disk: B.Disk, parts: list[LostPart], label: str = "") -> list:
    """Recoloca partições encontradas na tabela (não toca nos dados)."""
    if not parts:
        raise ValueError("Nenhuma partição selecionada.")
    for lp in parts:
        o = restore_overlaps(disk, lp)
        if o:
            raise ValueError(f"A partição encontrada em {lp.start} sobrepõe {o}. Exclua-a antes ou escolha outra.")
    pt = disk.pttype or label or "gpt"
    lines = []
    for lp in parts:
        k = lp.fskey
        t = (GPT_TYPES.get(k, "0FC63DAF-8483-4772-8E79-3D69D8477DE4") if pt == "gpt" else MBR_TYPES.get(k, "83"))
        name = f', name="{lp.label}"' if pt == "gpt" and lp.label and re.fullmatch(r"[\w .-]{1,36}", lp.label) else ""
        lines.append(f"start={lp.start}, size={lp.sectors}, type={t}{name}")
    steps = []
    if not disk.pttype:
        steps.append(B.Step(f"Criar tabela {pt.upper()} em {disk.path}",
                            [B.Cmd(["sfdisk", "--no-reread", "--no-tell-kernel", disk.path],
                                   input=f"label: {pt}\n".encode())]))
    steps.append(B.Step(f"Recolocar {len(parts)} partição(ões) na tabela de {disk.path}",
                        [B.Cmd(["sfdisk", "--append", "--no-reread", "--no-tell-kernel", "--force", disk.path],
                               input=("\n".join(lines) + "\n").encode())] + B.reread(disk.path)))
    return steps


# ------------------------------------------------------------------ destino
def dest_problem(dest: str, src_paths: list[str]) -> Optional[str]:
    """Erro se o destino estiver na mesma partição/disco que está sendo recuperado."""
    if not dest or not os.path.isdir(dest):
        return "Escolha uma pasta de destino existente."
    if not os.access(dest, os.W_OK):
        return "Sem permissão de escrita na pasta de destino."
    rc, out = B.run_user(["findmnt", "-n", "-o", "SOURCE", "-T", dest])
    src_dev = out.strip().split("[")[0]
    if not src_dev.startswith("/dev/"):
        return None
    chain = {src_dev}
    rc, out = B.run_user(["lsblk", "-n", "-s", "-o", "PATH", src_dev])
    chain |= {x.strip() for x in out.splitlines() if x.strip().startswith("/dev/")}
    for s in src_paths:
        if s in chain:
            return (f"A pasta de destino fica em {s}, o mesmo lugar de onde os dados serão recuperados. Gravar ali "
                    "pode sobrescrever justamente os arquivos que você quer salvar — escolha uma pasta em outro "
                    "disco ou partição (um pendrive ou HD externo, por exemplo).")
    return None
