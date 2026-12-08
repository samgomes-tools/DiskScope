#!/usr/bin/env python3
"""Testes do DiskScope em discos virtuais (loop devices).

Executar como root:  sudo python3 tests/run_tests.py
Cria imagens em /var/tmp/diskscope-tests, nunca toca em discos reais.
"""
import os
import subprocess
import sys
import time
import traceback

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from diskscope import backend as B  # noqa: E402

WORK = "/var/tmp/diskscope-tests"
VERBOSE = "-v" in sys.argv
RESULTS = []
LOOPS = []


def sh(cmd):
    return subprocess.run(cmd, shell=True, capture_output=True, text=True).stdout.strip()


def log(s):
    if VERBOSE:
        print("    |", s)


def run(steps):
    ok, msg = B.run_steps(steps, log)
    assert ok, msg


def new_loop(name, size):
    os.makedirs(WORK, exist_ok=True)
    img = f"{WORK}/{name}.img"
    sh(f"rm -f {img}; truncate -s {size} {img}")
    dev = sh(f"losetup -fP --show {img}")
    LOOPS.append(dev)
    return dev


def disk(dev):
    for d in B.scan(show_loop=True):
        if d.path == dev:
            return d
    raise AssertionError(f"{dev} não encontrado")


def part(dev, **kw):
    for p in disk(dev).parts:
        if all(getattr(p, k) == v for k, v in kw.items()):
            return p
    raise AssertionError(f"partição {kw} não encontrada em {dev}")


def free_segs(d):
    return [s for s in d.segments if isinstance(s, B.Free)]


def write_data(p, mb=20):
    """Grava arquivos de teste e devolve o hash."""
    m = sh("mktemp -d")
    sh(f"mount {p.path} {m}; mkdir -p {m}/pasta; head -c {mb}M /dev/urandom > {m}/pasta/dados.bin; "
       f"echo 'olá mundo' > {m}/texto.txt; sync")
    h = sh(f"cd {m} && sha256sum pasta/dados.bin texto.txt")
    sh(f"umount {m}; rmdir {m}")
    return h


def check_data(p, expected):
    m = sh("mktemp -d")
    sh(f"mount {p.path} {m}")
    h = sh(f"cd {m} && sha256sum pasta/dados.bin texto.txt")
    sh(f"umount {m}; rmdir {m}")
    assert h == expected, f"dados diferentes após a operação:\n{h}\n!=\n{expected}"


def test(fn):
    name = fn.__doc__ or fn.__name__
    t0 = time.time()
    try:
        fn()
        RESULTS.append((name, True, ""))
        print(f"  ✓ {name}  ({time.time() - t0:.1f}s)")
    except Exception as e:
        RESULTS.append((name, False, str(e)))
        print(f"  ✗ {name}: {e}")
        if VERBOSE:
            traceback.print_exc()
    return fn


# ---------------------------------------------------------------- testes
def t_helper_security():
    """Ajudante root recusa comandos e caminhos fora da lista"""
    for argv in (["bash", "-c", "id"], ["sh", "-c", "id"], ["python3", "-c", "1"],
                 ["dd", "if=/dev/zero", "of=/etc/diskscope-teste", "count=1"],
                 ["cp", "/etc/shadow", "/tmp/x"], ["rm", "-rf", "/etc/diskscope-x"],
                 ["mkdir", "/etc/diskscope-x"], ["systemctl", "stop", "sshd"], ["cat", "/etc/shadow"]):
        rc, out = B.ROOT.run(argv)
        assert rc == 126 and "recusado" in out, f"{argv} deveria ser recusado (rc={rc}: {out})"
    assert not os.path.exists("/etc/diskscope-teste")
    rc, out = B.ROOT.run(["id", "-u"])
    assert rc == 0 and out.strip() == "0"
    rc, out = B.ROOT.run(["cat", "-"], b"x")  # cat só lê arquivos de boot permitidos
    assert rc == 126


def t_gpt_basic(dev):
    """GPT: tabela, criar volumes (FAT32, ext4, NTFS, Btrfs, XFS, swap, exFAT)"""
    run(B.plan_table(disk(dev), "gpt"))
    d = disk(dev)
    assert d.pttype == "gpt"
    plan = [("vfat", 100, "EFI"), ("ext4", 400, "raiz"), ("ntfs", 300, "Dados"), ("btrfs", 300, "bt"),
            ("xfs", 320, "xf"), ("swap", 100, "sw"), ("exfat", 100, "ex")]
    for fs, mb, lab in plan:
        d = disk(dev)
        seg = free_segs(d)[-1]
        s, e = B.create_range(d, seg, mb * B.MiB, 0, "primary")
        run(B.plan_create(d, s, e, "primary", fs, lab, "p-" + fs))
    d = disk(dev)
    got = [(B.fs_key(p.fstype), p.label) for p in sorted(d.parts, key=lambda p: p.start)]
    want = [(fs, lab.upper() if fs == "vfat" else lab) for fs, _, lab in plan]
    assert got == want, got
    assert part(dev, fstype="ext4").partlabel == "p-ext4"


def t_resize_ext4(dev):
    """Reduzir e estender ext4 (dados intactos)"""
    p = part(dev, fstype="ext4")
    h = write_data(p)
    mn, _ = B.min_size(p)
    assert mn < p.size
    run(B.plan_resize(p, 250 * B.MiB))
    p = part(dev, fstype="ext4")
    assert p.size == 250 * B.MiB, p.size
    check_data(p, h)
    run(B.plan_resize(p, 400 * B.MiB))
    p = part(dev, fstype="ext4")
    assert p.size == 400 * B.MiB
    check_data(p, h)


def t_move_ext4(dev):
    """Mover ext4 para a esquerda e direita (dados intactos)"""
    # libera espaço antes do ext4 apagando o FAT? não: cria espaço reduzindo e movendo
    p = part(dev, fstype="ext4")
    h = write_data(p, 30)
    start0 = p.start
    run(B.plan_resize(p, 300 * B.MiB))                       # cria 100 MiB livres depois
    p = part(dev, fstype="ext4")
    run(B.plan_resize_move(p, start0 + 100 * B.MiB, 300 * B.MiB))  # move para a direita
    p = part(dev, fstype="ext4")
    assert p.start == start0 + 100 * B.MiB, (p.start, start0)
    check_data(p, h)
    run(B.plan_resize_move(p, start0, 400 * B.MiB))          # volta para a esquerda e cresce
    p = part(dev, fstype="ext4")
    assert p.start == start0 and p.size == 400 * B.MiB
    check_data(p, h)


def t_ntfs(dev):
    """NTFS: reduzir, mover e estender"""
    p = part(dev, fstype="ntfs")
    s0 = p.start
    run(B.plan_resize(p, 200 * B.MiB))
    p = part(dev, fstype="ntfs")
    run(B.plan_resize_move(p, s0 + 100 * B.MiB, 200 * B.MiB))
    p = part(dev, fstype="ntfs")
    assert p.start == s0 + 100 * B.MiB
    run(B.plan_resize_move(p, s0, 300 * B.MiB))
    p = part(dev, fstype="ntfs")
    assert p.start == s0 and p.size == 300 * B.MiB
    rc, out = B.ROOT.run(["ntfsresize", "-f", "-i", p.path])
    assert rc == 0, out


def t_btrfs_xfs_swap(dev):
    """Btrfs reduzir/estender, XFS estender, swap redimensionar mantendo UUID"""
    p = part(dev, fstype="btrfs")
    h = write_data(p, 10)
    run(B.plan_resize(p, 260 * B.MiB))
    p = part(dev, fstype="btrfs")
    run(B.plan_resize(p, 300 * B.MiB))
    check_data(part(dev, fstype="btrfs"), h)
    sw = part(dev, fstype="swap")
    uuid = sw.uuid
    run(B.plan_resize(sw, 64 * B.MiB))
    sw = part(dev, fstype="swap")
    assert sw.size == 64 * B.MiB and sw.uuid == uuid, (sw.size, sw.uuid, uuid)
    run(B.plan_resize_move(sw, sw.start + 36 * B.MiB, 64 * B.MiB))      # move a swap para a direita
    sw = part(dev, fstype="swap")
    assert sw.uuid == uuid
    x = part(dev, fstype="xfs")
    assert disk(dev).free_after(x) >= 35 * B.MiB
    run(B.plan_resize(x, x.size + disk(dev).free_after(x)))
    assert part(dev, fstype="xfs").size > x.size


def t_delete_label_flags(dev):
    """Excluir, rótulo, UUID novo, flags, tipo e nome"""
    p = part(dev, fstype="exfat")
    run(B.plan_delete(p))
    assert not [x for x in disk(dev).parts if x.fstype == "exfat"]
    p = part(dev, fstype="ext4")
    run(B.plan_label(p, "novo_root"))
    p = part(dev, fstype="ext4")
    assert p.label == "novo_root"
    u = p.uuid
    run(B.plan_uuid(p))
    assert part(dev, fstype="ext4").uuid != u
    f = part(dev, fstype="vfat")
    run(B.plan_flags(f, B.read_flags(f), {"esp"}))
    assert "esp" in B.read_flags(part(dev, fstype="vfat"))
    run(B.plan_partname(f, "Sistema EFI"))
    assert part(dev, fstype="vfat").partlabel == "Sistema EFI"
    run(B.plan_check(part(dev, fstype="ext4"), False))


def t_queue(dev):
    """Fila: simulação bate com o resultado real"""
    d = disk(dev)
    p_ntfs = part(dev, fstype="ntfs")
    p_sw = part(dev, fstype="swap")
    ops = [B.QOp("delete", dev, "Excluir swap", target=p_sw.start),
           B.QOp("resize", dev, "Reduzir NTFS", target=p_ntfs.start,
                 args={"start": p_ntfs.start, "size": 200 * B.MiB})]
    sim = B.simulate([d], ops)[0]
    seg = [s for s in sim.segments if isinstance(s, B.Free)][0]
    s, e = B.create_range(sim, seg, 80 * B.MiB, 0, "primary")
    ops.append(B.QOp("create", dev, "Criar ext4", args={"start": s, "end": e, "fs": "ext4", "label": "fila"}))
    sim = B.simulate([d], ops)[0]
    ok, msg = B.run_queue(ops, log)
    assert ok, msg
    real = disk(dev)
    lay = lambda dd: [(x.start, x.size, B.fs_key(x.fstype)) for x in sorted(dd.parts, key=lambda x: x.start)]
    assert lay(sim) == lay(real), f"\nsim={lay(sim)}\nreal={lay(real)}"


def t_paste(dev, dev2):
    """Copiar partição para outro disco (novo UUID, dados intactos, cópia maior estendida)"""
    run(B.plan_table(disk(dev2), "gpt"))
    src = part(dev, fstype="ext4")
    h = write_data(src, 5)
    src = part(dev, fstype="ext4")
    d2 = disk(dev2)
    s, e = B.create_range(d2, free_segs(d2)[0], src.size + 100 * B.MiB, 0, "primary")
    run(B.plan_paste(d2, s, e, src, True))
    cp = disk(dev2).parts[0]
    assert cp.fstype == "ext4" and cp.uuid != src.uuid
    check_data(cp, h)
    rc, out = B.ROOT.run(["dumpe2fs", "-h", cp.path])
    bc = int([l for l in out.splitlines() if l.startswith("Block count")][0].split()[-1])
    bs = int([l for l in out.splitlines() if l.startswith("Block size")][0].split()[-1])
    assert bc * bs > src.size, "a cópia deveria ter sido estendida"


def t_clone_disk(dev, dev2):
    """Clonar disco inteiro (GPT realocada e IDs novos)"""
    src = disk(dev)
    for p in src.parts:
        if p.mounted:
            B.unmount(p)
    run(B.plan_clone_disk(disk(dev), disk(dev2)))
    a, b = disk(dev), disk(dev2)
    assert [(p.start, p.size, p.fstype) for p in a.parts] == [(p.start, p.size, p.fstype) for p in b.parts]
    assert a.ptuuid != b.ptuuid
    rc, out = B.ROOT.run(["sfdisk", "--verify", dev2])
    assert rc == 0, out


def t_iso(dev):
    """Gravar imagem ISO e conferir"""
    iso = f"{WORK}/teste.iso"
    sh(f"head -c 50M /dev/urandom > {iso}")
    lines = []
    ok, msg = B.run_steps(B.plan_iso(iso, disk(dev)), log, progress=lambda a, b: lines.append((a, b)))
    assert ok, msg
    assert lines and lines[-1][0] == lines[-1][1]
    assert sh(f"cmp -n 52428800 {iso} {dev} && echo igual") == "igual"


def t_mbr(dev):
    """MBR: primária, estendida, lógicas, redimensionar lógica e formatar"""
    run(B.plan_table(disk(dev), "msdos"))
    d = disk(dev)
    s, e = B.create_range(d, free_segs(d)[0], 300 * B.MiB, 0, "primary")
    run(B.plan_create(d, s, e, "primary", "ext4", "prim"))
    d = disk(dev)
    s, e = B.create_range(d, free_segs(d)[-1], 10 ** 12, 0, "extended")
    run(B.plan_create(d, s, e, "extended", "none"))
    d = disk(dev)
    inner = d.inner_segments(d.extended)
    s, e = B.create_range(d, inner[0], 300 * B.MiB, 0, "logical")
    run(B.plan_create(d, s, e, "logical", "ext4", "log1"))
    d = disk(dev)
    s, e = B.create_range(d, d.inner_segments(d.extended)[-1], 300 * B.MiB, 0, "logical")
    run(B.plan_create(d, s, e, "logical", "swap", "log2"))
    lg = part(dev, label="log1")
    assert lg.kind == "logical"
    run(B.plan_resize(lg, 200 * B.MiB))
    assert part(dev, label="log1").size == 200 * B.MiB
    run(B.plan_format(part(dev, label="log2"), "xfs", "xfsvol"))
    assert part(dev, label="xfsvol").fstype == "xfs"
    ok, why = B.can_move(part(dev, label="log1"))
    assert not ok


def t_fstab():
    """fstab: adicionar, validar, backup e remover"""
    orig = open("/etc/fstab").read() if os.path.exists("/etc/fstab") else ""
    try:
        e = B.FstabEntry("UUID=00000000-1111-2222-3333-444444444444", "/mnt/diskscope-teste-fstab", "ext4",
                         "defaults,nofail,noauto", "0", "0")
        new = B.build_fstab(orig, B.parse_fstab(orig) + [e], set())
        rc, out = B.ROOT.write_fstab(new, ["/mnt/diskscope-teste-fstab"])
        assert rc == 0, out
        cur = open("/etc/fstab").read()
        assert "/mnt/diskscope-teste-fstab" in cur and os.path.isdir("/mnt/diskscope-teste-fstab")
        ents = B.parse_fstab(cur)
        idx = [x.line for x in ents if x.file == "/mnt/diskscope-teste-fstab"][0]
        rc, out = B.ROOT.write_fstab(B.build_fstab(cur, ents, {idx}), [])
        assert rc == 0 and "/mnt/diskscope-teste-fstab" not in [x.file for x in B.parse_fstab(open("/etc/fstab").read())]
        bad = cur + "/dev/nao-existe /etc ext4 defaults 0 0 extra campos\n"
        rc, out = B.ROOT.write_fstab(bad, ["/etc"])
        assert rc != 0, "deveria recusar ponto de montagem /etc"
    finally:
        open("/etc/fstab", "w").write(orig)
        sh("rmdir /mnt/diskscope-teste-fstab 2>/dev/null; rm -f /etc/fstab.diskscope-*.bak")


def t_refs(dev):
    """Encontrar referências da partição no fstab"""
    p = part(dev, fstype="ext4")
    orig = open("/etc/fstab").read() if os.path.exists("/etc/fstab") else ""
    try:
        open("/etc/fstab", "a").write(f"UUID={p.uuid} /mnt/x ext4 defaults 0 0\n")
        refs = B.find_refs(p)
        assert any(f == "/etc/fstab" for f, _, _ in refs), refs
    finally:
        open("/etc/fstab", "w").write(orig)


def t_luks(dev):
    """LUKS: criar volume criptografado (abrir requer device-mapper)"""
    d = disk(dev)
    fr = free_segs(d)
    if not fr:
        raise AssertionError("sem espaço livre para o teste")
    s, e = B.create_range(d, fr[-1], 40 * B.MiB, 0, "primary")
    ok, msg = B.run_steps(B.plan_create(d, s, e, "primary", "none", luks_pass="senha-teste"), log)
    assert ok, msg
    p = [x for x in disk(dev).parts if x.fstype == "crypto_LUKS"]
    assert p, "volume LUKS não criado"
    rc, out = B.ROOT.run(["cryptsetup", "open", "--test-passphrase", "--key-file=-", p[0].path], b"senha-teste")
    assert rc == 0, out
    rc, _ = B.ROOT.run(["cryptsetup", "open", "--test-passphrase", "--key-file=-", p[0].path], b"errada")
    assert rc != 0
    if B.dm_available():
        rc, out = B.luks_unlock(p[0], "senha-teste")
        assert rc == 0, out
        assert B.luks_lock(disk(dev).parts[-1])[0] == 0


def t_lvm(dev):
    """LVM: PV e grupo de volumes (volumes lógicos requerem device-mapper)"""
    run(B.plan_table(disk(dev), "gpt"))
    d = disk(dev)
    s, e = B.create_range(d, free_segs(d)[0], 300 * B.MiB, 0, "primary")
    run(B.plan_create(d, s, e, "primary", "none"))
    p = disk(dev).parts[0]
    run(B.plan_pvcreate(p))
    assert p.path in B.free_pvs()
    run(B.plan_vgcreate("dsteste", [p.path]))
    vg = [v for v in B.lvm_scan() if v.name == "dsteste"]
    assert vg and vg[0].size > 200 * B.MiB
    if B.dm_available():
        run(B.plan_lvcreate("dsteste", "dados", 100 * B.MiB, "ext4", "lv"))
        lv = [x for x in B.lvm_scan() if x.name == "dsteste"][0].lvs[0]
        run(B.plan_lvextend(lv, 150 * B.MiB))
        run(B.plan_lvremove(lv))
    run(B.plan_vgremove([v for v in B.lvm_scan() if v.name == "dsteste"][0]))
    assert not [v for v in B.lvm_scan() if v.name == "dsteste"]


def t_integration():
    """Integração com o sistema: instalar, conferir e remover a política do polkit"""
    rc, out = B.ROOT.integrate(True)
    assert rc == 0, out
    assert B.integration_state() == "ok"
    assert os.stat(B.INSTALLED_HELPER).st_mode & 0o777 == 0o755
    assert subprocess.run(["bash", "-n", B.INSTALLED_HELPER]).returncode == 0
    rc, out = B.ROOT.integrate(False)
    assert rc == 0 and B.integration_state() == "none", out


def t_distro():
    """Detecção da distribuição e nomes de pacote (Arch, Debian/Ubuntu, Fedora, openSUSE)"""
    from diskscope import system as S
    cases = {
        'ID=arch': ("arch", "pacman", "util-linux", "ntfs-3g"),
        'ID=cachyos\nID_LIKE=arch': ("arch", "pacman", "util-linux", "ntfs-3g"),
        'ID=linuxmint\nID_LIKE="ubuntu debian"': ("debian", "apt", "fdisk", "ntfs-3g"),
        'ID=debian': ("debian", "apt", "fdisk", "ntfs-3g"),
        'ID=fedora': ("fedora", "dnf", "util-linux", "ntfsprogs"),
        'ID=nobara\nID_LIKE="rhel centos fedora"': ("fedora", "dnf", "util-linux", "ntfsprogs"),
        'ID="opensuse-tumbleweed"\nID_LIKE="opensuse suse"': ("suse", "zypper", "util-linux", "ntfsprogs"),
    }
    for text, (fam, pm, sf, nt) in cases.items():
        path = f"{WORK}/os-release-teste"
        os.makedirs(WORK, exist_ok=True)
        open(path, "w").write(text.replace("\\n", "\n") + "\n")
        d = S.detect(path)
        assert (d.family, d.pm) == (fam, pm), (text, d.family, d.pm)
        assert S.pkg_for("sfdisk", fam) == sf and S.pkg_for("ntfs", fam) == nt, text
    ch = S.run_diagnostics()
    assert any(c.name == "Distribuição" for c in ch)


def t_trim(dev):
    """TRIM: suporte detectado e fstrim em volume montado"""
    run(B.plan_table(disk(dev), "gpt"))
    d = disk(dev)
    s, e = B.create_range(d, free_segs(d)[0], 200 * B.MiB, 0, "primary")
    run(B.plan_create(d, s, e, "primary", "ext4", "trim"))
    assert B.trim_supported(disk(dev)), "loop deveria suportar discard"
    p = part(dev, label="trim")
    print_ok = B.mount(p)
    assert print_ok[0] == 0, print_ok
    out = []
    ok, msg = B.run_steps(B.plan_trim(disk(dev)), out.append)
    assert ok and any("trimmed" in l for l in out), out
    B.unmount(part(dev, label="trim"))
    rc, o = B.ROOT.run(["systemctl", "stop", "fstrim.timer"])
    assert rc == 126, "systemctl stop deveria ser recusado"


def t_erase(dev):
    """Apagar com segurança: descarte total e sobrescrever com zeros"""
    sh(f"dd if=/dev/urandom of={dev} bs=1M count=4 conv=fsync status=none")
    methods = {k: ok for k, _, _, ok in B.erase_methods(disk(dev))}
    assert methods["discard"] and methods["zeros"] and not methods["nvme"], methods
    run(B.plan_erase(disk(dev), "discard"))
    assert sh(f"cmp -n 4194304 {dev} /dev/zero && echo zero") == "zero"
    sh(f"dd if=/dev/urandom of={dev} bs=1M count=4 conv=fsync status=none")
    prog = []
    ok, msg = B.run_steps(B.plan_erase(disk(dev), "zeros"), log, progress=lambda a, b: prog.append((a, b)))
    assert ok, msg
    assert prog and prog[-1][0] == prog[-1][1] == disk(dev).size
    assert sh(f"cmp {dev} /dev/zero 2>&1 | grep -c differ") == "0"
    for argv in (["nvme", "format", "/dev/sda", "--ses=1"], ["nvme", "format", "/dev/nvme0n1"],
                 ["nvme", "admin-passthru", "/dev/nvme0"], ["blkdiscard", "/etc/passwd"]):
        assert B.ROOT.run(argv)[0] == 126, f"{argv} deveria ser recusado"


def t_btrfs_subvols(dev):
    """Btrfs: subvolumes, snapshots somente leitura, padrão e exclusão"""
    run(B.plan_table(disk(dev), "gpt"))
    d = disk(dev)
    s, e = B.create_range(d, free_segs(d)[0], 400 * B.MiB, 0, "primary")
    run(B.plan_create(d, s, e, "primary", "btrfs", "bt"))
    p = part(dev, label="bt")
    rc, root = B.btrfs_open(p)
    assert rc == 0, root
    run(B.plan_subvol_create(root, "@dados"))
    run(B.plan_subvol_create(root, "@home"))
    sh(f"echo teste > {root}/@dados/arquivo.txt")
    subs = {x.path: x for x in B.btrfs_list(p, root)}
    run(B.plan_snapshot(root, subs["@dados"], ".snapshots/@dados-1", True))
    subs = {x.path: x for x in B.btrfs_list(p, root)}
    snap = subs[".snapshots/@dados-1"]
    assert snap.snapshot and snap.readonly and not subs["@dados"].readonly, subs
    assert sh(f"cat {root}/.snapshots/@dados-1/arquivo.txt") == "teste"
    run(B.plan_subvol_default(root, subs["@home"]))
    assert {x.path: x for x in B.btrfs_list(p, root)}["@home"].default
    try:
        B.plan_subvol_delete(root, {x.path: x for x in B.btrfs_list(p, root)}["@home"])
        raise AssertionError("não deveria apagar o subvolume padrão")
    except ValueError:
        pass
    run(B.plan_subvol_delete(root, snap))
    assert ".snapshots/@dados-1" not in {x.path for x in B.btrfs_list(p, root)}
    assert B.btrfs_usage(root).get("size", 0) > 300 * B.MiB
    assert not B.valid_subvol_name("../etc") and not B.valid_subvol_name("/abs")
    assert B.btrfs_close(p)[0] == 0


def t_raid_logic():
    """RAID: leitura do /proc/mdstat e comandos de criação (driver md ausente no ambiente de teste)"""
    sample = """Personalities : [raid1] [raid6] [raid5] [raid4]
md0 : active raid1 sdb1[1] sda1[0]
      1046528 blocks super 1.2 [2/2] [UU]

md1 : active raid5 sdc1[3] sdd1[1] sde1[0](F)
      2093056 blocks super 1.2 level 5, 512k chunk, algorithm 2 [3/2] [_U_]
      [=>...................]  recovery =  7.3% (77056/1046528) finish=1.2min speed=12842K/sec

unused devices: <none>
"""
    arr = B.parse_mdstat(sample)
    assert [a.name for a in arr] == ["md0", "md1"]
    assert arr[0].level == "raid1" and not arr[0].degraded and len(arr[0].members) == 2
    assert arr[1].degraded and ("/dev/sde1", "com defeito") in arr[1].members and "recovery 7.3%" in arr[1].sync
    d = B.Disk(0, "/dev/sdx", "sdx", 10 * B.GiB, pttype="gpt")
    ps = [B.Partition(d, f"/dev/sdx{i}", f"sdx{i}", i, i * B.GiB, B.GiB) for i in (1, 2)]
    st = B.plan_md_create("dados", "raid1", ps, "ext4", "espelho")
    cmd = [c for s_ in st for c in (s_.cmds if not callable(s_.cmds) else []) if c.argv[0] == "mdadm"][0]
    assert cmd.argv[:4] == ["mdadm", "--create", "/dev/md/dados", "--level=raid1"] and "/dev/sdx2" in cmd.argv
    try:
        B.plan_md_create("x", "raid5", ps, "ext4", "")
        raise AssertionError("RAID 5 com 2 discos deveria ser recusado")
    except ValueError:
        pass


def t_bitlocker_cmd():
    """BitLocker: comando de desbloqueio (sem volume real para teste)"""
    calls = []
    real_run = B.ROOT.run
    B.ROOT.run = lambda argv, input=None, on_line=None: (calls.append((argv, input)), (0, ""))[1]
    try:
        d = B.Disk(0, "/dev/sdx", "sdx", B.GiB)
        p = B.Partition(d, "/dev/sdx1", "sdx1", 1, B.MiB, B.GiB // 2, fstype="BitLocker")
        assert p.is_crypt and not p.is_luks
        B.crypt_unlock(p, "123456-123456-123456-123456-123456-123456-123456-123456")
        argv, inp = calls[0]
        assert argv[:4] == ["cryptsetup", "open", "--type", "bitlk"] and "--key-file=-" in argv
        assert inp.startswith(b"123456") and "123456" not in " ".join(argv)
    finally:
        B.ROOT.run = real_run


def _mkparts(dev, spec, label="gpt"):
    run(B.plan_table(disk(dev), "msdos" if label == "dos" else label))
    for fs, mb, lab in spec:
        d = disk(dev)
        seg = [x for x in d.segments if isinstance(x, B.Free)][-1]
        s, e = B.create_range(d, seg, mb * B.MiB, 0, "primary")
        run(B.plan_create(d, s, e, "primary", fs, lab, "p-" + lab if label == "gpt" else None))


def t_smart_clone(src_dev, dst_dev):
    """Clonagem inteligente para disco MENOR (GPT, ESP + ext4 + swap + Btrfs)"""
    _mkparts(src_dev, (("vfat", 100, "EFI"), ("ext4", 1000, "raiz"), ("swap", 200, "sw"), ("btrfs", 500, "dados")))
    d = disk(src_dev)
    p = [x for x in d.parts if x.fstype == "ext4"][0]
    m = sh("mktemp -d")
    sh(f"mount {p.path} {m}; head -c 120M /dev/urandom > {m}/a.bin; ln {m}/a.bin {m}/h.bin; ln -s a.bin {m}/l")
    h1 = sh(f"sha256sum < {m}/a.bin")
    bt = [x for x in d.parts if x.fstype == "btrfs"][0]
    bm = sh("mktemp -d")
    sh(f"mount {bt.path} {bm}; btrfs subvolume create {bm}/@; btrfs subvolume create {bm}/@home; "
       f"echo casa > {bm}/@home/x; mkdir {bm}/.s; btrfs subvolume snapshot -r {bm}/@home {bm}/.s/1; umount {bm}")
    src, dst = disk(src_dev), disk(dst_dev)
    parts = B.clone_parts(src)
    assert B.clone_layout(parts, dst, "gpt")[1] > B.clone_layout(parts, dst, "gpt")[2]   # não cabe sem ajuste
    assert B.clone_autofit(parts, dst, "gpt")
    assert [c.method() for c in parts] == ["raw", "files", "swap", "files"]
    prog = []
    ok, msg = B.run_steps(B.plan_smart_clone(src, dst, parts, True, True, True), log,
                          progress=lambda a, b: prog.append(a))
    assert ok, msg
    assert prog
    sh(f"umount {m}")
    n = disk(dst_dev)
    for x, y in zip(sorted(src.parts, key=lambda q: q.start), sorted(n.parts, key=lambda q: q.start)):
        assert (x.fstype, x.uuid, x.partuuid, x.label) == (y.fstype, y.uuid, y.partuuid, y.label), (x, y)
    assert sh(f"sfdisk --verify {dst_dev} >/dev/null && echo ok") == "ok"
    np = [x for x in n.parts if x.fstype == "ext4"][0]
    sh(f"mount -o ro {np.path} {m}")
    try:
        assert sh(f"sha256sum < {m}/a.bin") == h1
        assert sh(f"stat -c %h {m}/a.bin") == "2" and sh(f"readlink {m}/l") == "a.bin"
    finally:
        sh(f"umount {m}")
    nb = [x for x in n.parts if x.fstype == "btrfs"][0]
    sh(f"mount -o subvolid=5 {nb.path} {bm}")
    try:
        subs = sh(f"btrfs subvolume list {bm} | awk '{{print $NF}}'").split()
        assert sorted(subs) == [".s/1", "@", "@home"], subs
        assert sh(f"btrfs property get -ts {bm}/.s/1 ro") == "ro=true"
        assert sh(f"cat {bm}/@home/x") == "casa"
    finally:
        sh(f"umount {bm}")


def t_smart_clone_mbr(src_dev, dst_dev):
    """Clonagem inteligente MBR (código de boot, área do GRUB e redução de ext4)"""
    _mkparts(src_dev, (("ext4", 600, "boot"), ("ext4", 300, "home")), "dos")
    sh(f"printf 'GRUBBOOT' | dd of={src_dev} bs=1 conv=notrunc status=none; "
       f"printf 'CORE-IMG' | dd of={src_dev} bs=512 seek=5 conv=notrunc status=none")
    src, dst = disk(src_dev), disk(dst_dev)
    parts = B.clone_parts(src)
    assert B.clone_autofit(parts, dst, "dos")
    ok, msg = B.run_steps(B.plan_smart_clone(src, dst, parts), log)
    assert ok, msg
    assert sh(f"head -c 8 {dst_dev}") == "GRUBBOOT"
    assert sh(f"dd if={dst_dev} bs=512 skip=5 count=1 status=none | head -c 8") == "CORE-IMG"
    n = disk(dst_dev)
    assert n.pttype == "dos" and n.ptuuid == src.ptuuid
    assert [x.uuid for x in n.parts] == [x.uuid for x in sorted(src.parts, key=lambda q: q.start)]
    with_lg = B.clone_parts(src)
    assert all(c.minimum <= c.src.size for c in with_lg)


def t_recover_deleted(dev, _unused=None):
    """Recuperar arquivos apagados (NTFS e FAT32) pelo ajudante, gravando no destino"""
    from diskscope import recovery as R
    import hashlib
    run(B.plan_table(disk(dev), "gpt"))
    for fs, mb, lab in (("ntfs", 120, "WIN"), ("vfat", 80, "PEN")):
        d = disk(dev)
        seg = [x for x in d.segments if isinstance(x, B.Free)][-1]
        s, e = B.create_range(d, seg, mb * B.MiB, 0, "primary")
        run(B.plan_create(d, s, e, "primary", fs, lab, lab))
    d = disk(dev)
    ntfs = [p for p in d.parts if p.fstype == "ntfs"][0]
    fat = [p for p in d.parts if p.fstype == "vfat"][0]
    sh("head -c 300K /dev/urandom > /tmp/ds_rec_a.bin; head -c 50K /dev/urandom > /tmp/ds_rec_b.jpg")
    want = {n: hashlib.md5(open(f"/tmp/ds_rec_{n}", "rb").read()).hexdigest() for n in ("a.bin", "b.jpg")}
    m = sh("mktemp -d")
    sh(f"mount {ntfs.path} {m}; mkdir -p '{m}/Pasta X'; cp /tmp/ds_rec_a.bin '{m}/Pasta X/a.bin'; "
       f"cp /tmp/ds_rec_b.jpg {m}/b.jpg; sync; rm -rf '{m}/Pasta X' {m}/b.jpg; sync; umount {m}")
    sh(f"MTOOLS_SKIP_CHECK=1 mcopy -i {fat.path} /tmp/ds_rec_b.jpg ::/foto.jpg; "
       f"MTOOLS_SKIP_CHECK=1 mdel -i {fat.path} ::/foto.jpg")
    files = R.scan_files(ntfs.path)
    names = {f.path: f for f in files}
    assert "Pasta X/a.bin" in names and "b.jpg" in names, list(names)
    assert names["b.jpg"].category == "Imagens" and names["b.jpg"].state[0] == "Recuperável"
    dest = sh("mktemp -d")
    ctx = B.StepContext(log)
    assert R.recover_files(ctx, ntfs.path, [names["Pasta X/a.bin"], names["b.jpg"]], dest, stop=R.new_stop()) == 0
    md5 = lambda p: hashlib.md5(open(p, "rb").read()).hexdigest()
    assert md5(f"{dest}/Pasta X/a.bin") == want["a.bin"] and md5(f"{dest}/b.jpg") == want["b.jpg"]
    # de novo: não sobrescreve, cria "b (1).jpg"
    assert R.recover_files(ctx, ntfs.path, [names["b.jpg"]], dest, stop=R.new_stop()) == 0
    assert os.path.exists(f"{dest}/b (1).jpg")
    ff = [f for f in R.scan_files(fat.path) if f.name.endswith("oto.jpg")]
    assert ff, "FAT: arquivo apagado não listado"
    assert R.recover_files(ctx, fat.path, ff, dest, stop=R.new_stop(), keep_tree=False) == 0
    assert md5(f"{dest}/{ff[0].name}") == want["b.jpg"]
    # segurança do ajudante: destino de outro usuário e caminho com .. são recusados
    rc, out = B.ROOT.op("RECOVER", [ntfs.path, "/etc", "0", R.new_stop(), "1", names["b.jpg"].inode, "x.jpg"])
    assert rc != 0 or not os.path.exists("/etc/x.jpg")
    rc, out = B.ROOT.op("RECOVER", [ntfs.path, dest, "0", R.new_stop(), "1", names["b.jpg"].inode, "../fora.jpg"])
    assert not os.path.exists(os.path.dirname(dest) + "/fora.jpg") and "inválido" in out
    assert R.dest_problem(dest, [ntfs.path]) is None


def t_recover_carve_and_lost(dev, _unused=None):
    """Busca profunda (PhotoRec) e partições perdidas (TestDisk) com restauração"""
    from diskscope import recovery as R
    import hashlib
    from PIL import Image
    run(B.plan_table(disk(dev), "gpt"))
    for fs, mb, lab in (("ext4", 150, "LNX"), ("vfat", 100, "PEN")):
        d = disk(dev)
        seg = [x for x in d.segments if isinstance(x, B.Free)][-1]
        s, e = B.create_range(d, seg, mb * B.MiB, 0, "primary")
        run(B.plan_create(d, s, e, "primary", fs, lab, lab))
    d = disk(dev)
    ext = [p for p in d.parts if p.fstype == "ext4"][0]
    Image.new("RGB", (640, 480), (200, 40, 90)).save("/tmp/ds_carve.jpg", quality=92)
    want = hashlib.md5(open("/tmp/ds_carve.jpg", "rb").read()).hexdigest()
    m = sh("mktemp -d")
    sh(f"mount {ext.path} {m}; cp /tmp/ds_carve.jpg {m}/x.jpg; sync; rm {m}/x.jpg; sync; umount {m}")
    dest = sh("mktemp -d")
    rc, base = R.carve(B.StepContext(log), ext.path, dest, ["Imagens"], True, R.new_stop())
    got = [os.path.join(dd, f) for dd in R.carve_results(base) for f in os.listdir(dd) if f.endswith(".jpg")]
    assert any(hashlib.md5(open(g, "rb").read()).hexdigest() == want for g in got), got
    # partição perdida: apaga a 2ª da tabela e encontra de novo
    fat = [p for p in d.parts if p.fstype == "vfat"][0]
    sh(f"sfdisk -q --delete {dev} {fat.number}; partx -d --nr {fat.number} {dev}")
    d = disk(dev)
    assert len(d.parts) == 1
    found = R.scan_lost(B.StepContext(log), d, False, R.new_stop())
    lost = [p for p in found if not p.exists]
    assert len(lost) == 1 and lost[0].fskey == "vfat" and lost[0].label == "PEN", found
    assert [p for p in found if p.exists][0].fskey == "ext4"
    # ver arquivos da partição perdida sem restaurar (pelo deslocamento)
    sh(f"MTOOLS_SKIP_CHECK=1 mcopy -o -i {fat.path} /tmp/ds_carve.jpg ::/a.jpg 2>/dev/null || true")
    run(R.plan_restore(d, lost))
    d = disk(dev)
    assert len(d.parts) == 2
    p2 = [p for p in d.parts if p.start // d.ss == lost[0].start][0]
    assert p2.fstype == "vfat" and p2.label == "PEN"
    files = R.scan_files(d.path, lost[0].start, deleted_only=False)
    assert isinstance(files, list)
    # sobreposição é recusada
    try:
        R.plan_restore(d, lost)
        assert False, "deveria recusar a sobreposição"
    except ValueError:
        pass
    p = R.parse_testdisk("search_part()\n     MS Data                   2048     411647     409600 [WIN]\n"
                         "     NTFS, blocksize=4096\n     MS Data                   2048     411647     409600 [WIN]\n"
                         "     NTFS found using backup sector, blocksize=4096\n")
    assert len(R.best_candidates(p)) == 1 and not R.best_candidates(p)[0].flags


def main():
    if os.geteuid() != 0:
        sys.exit("Execute como root (sudo).")
    B.ROOT.start()
    print("DiskScope — testes em discos virtuais\n")
    a = new_loop("a", "3G")
    b = new_loop("b", "2G")
    c = new_loop("c", "1G")
    d = new_loop("d", "3200M")
    e = new_loop("e", "1G")
    f = new_loop("f", "64M")
    g = new_loop("g", "2G")
    h = new_loop("h", "1200M")
    i = new_loop("i", "1G")
    j = new_loop("j", "700M")
    k = new_loop("k", "300M")
    m2 = new_loop("m", "300M")
    try:
        test(t_helper_security)
        test(t_distro)
        for fn, args in ((t_gpt_basic, (a,)), (t_resize_ext4, (a,)), (t_move_ext4, (a,)), (t_ntfs, (a,)), (t_btrfs_xfs_swap, (a,)),
                         (t_delete_label_flags, (a,)), (t_queue, (a,)), (t_refs, (a,)), (t_paste, (a, b)),
                         (t_clone_disk, (a, d)), (t_iso, (c,)), (t_mbr, (c,)), (t_fstab, ()), (t_luks, (a,)),
                         (t_lvm, (c,)), (t_integration, ()), (t_trim, (e,)), (t_erase, (f,)),
                         (t_btrfs_subvols, (e,)), (t_raid_logic, ()), (t_bitlocker_cmd, ()),
                         (t_smart_clone, (g, h)), (t_smart_clone_mbr, (i, j)),
                         (t_recover_deleted, (k,)), (t_recover_carve_and_lost, (m2,))):
            w = (lambda fn=fn, args=args: fn(*args))
            w.__doc__ = fn.__doc__
            test(w)
    finally:
        sh("vgchange -an dsteste 2>/dev/null; vgremove -f dsteste 2>/dev/null")
        for l in LOOPS:
            sh(f"umount {l}p* 2>/dev/null; losetup -d {l}")
        B.ROOT.close()
    bad = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(bad)}/{len(RESULTS)} testes passaram")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
