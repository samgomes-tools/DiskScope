"""Ajudante root do DiskScope, gerado pela base comum scopekit.

Só executa os programas de ALLOW. Comandos capazes de gravar arquivos ou apagar dispositivos
(dd, cp, rm, mkdir, blkdiscard, nvme, systemctl, modprobe, cat) têm os argumentos validados em
app_validate. A operação extra FSTAB grava /etc/fstab com validação e backup.
"""
from scopekit.helper import build_helper, build_policy, paths

ALLOW = ['sfdisk', 'parted', 'partprobe', 'partx', 'wipefs', 'blkid', 'lsblk', 'udevadm', 'resizepart', 'sync', 'blockdev', 'mkswap', 'swapon', 'swapoff', 'swaplabel', 'mkfs.ext2', 'mkfs.ext3', 'mkfs.ext4', 'mkfs.btrfs', 'mkfs.xfs', 'mkfs.f2fs', 'mkfs.ntfs', 'mkfs.fat', 'mkfs.exfat', 'e2fsck', 'resize2fs', 'dumpe2fs', 'e2label', 'tune2fs', 'fsck.fat', 'fatlabel', 'ntfsresize', 'ntfslabel', 'ntfsfix', 'fsck.exfat', 'exfatlabel', 'btrfs', 'btrfstune', 'xfs_growfs', 'xfs_admin', 'xfs_repair', 'resize.f2fs', 'fsck.f2fs', 'f2fslabel', 'mount', 'umount', 'fuser', 'findmnt', 'smartctl', 'cryptsetup', 'pvs', 'vgs', 'lvs', 'pvcreate', 'pvremove', 'pvresize', 'vgcreate', 'vgremove', 'vgextend', 'vgreduce', 'vgchange', 'lvcreate', 'lvremove', 'lvextend', 'lvreduce', 'lvresize', 'lvrename', 'lvchange', 'id', 'du', 'df', 'cmp', 'diff', 'mktemp', 'sha256sum', 'dd', 'cp', 'rm', 'rmdir', 'mkdir', 'systemctl', 'cat', 'modprobe', 'fstrim', 'blkdiscard', 'nvme', 'mdadm', 'rsync', 'fls', 'fsstat']

APP_DEFS = r"""TMP_OK='^(/tmp/diskscope\.[A-Za-z0-9]+|/var/tmp/diskscope-[A-Za-z0-9_.-]+|/dev/shm/diskscope-[A-Za-z0-9_.-]+|/mnt/diskscope/[A-Za-z0-9_.@-]+|/mnt/diskscope)(/.*)?$'
CAT_OK='^(/etc/fstab|/etc/crypttab|/etc/kernel/cmdline|/boot/grub/grub\.cfg|/boot/refind_linux\.conf|/(boot|efi|boot/efi)/loader/entries/[A-Za-z0-9_.-]+\.conf)$'

tmp_path() {  # caminho deve ficar dentro das áreas temporárias do DiskScope
    local r
    r=$(realpath -m -- "$1") || return 1
    [[ "$r" =~ $TMP_OK ]]
}

app_validate() {
    local prog=$1; shift
    local a
    case "$prog" in
        cp|rm|rmdir|mkdir|rsync)
            for a in "$@"; do
                [[ "$a" == -* ]] && continue
                tmp_path "$a" || { deny "$prog fora da área temporária: $a"; return; }
            done ;;
        dd)
            local okin=0 okout=0
            for a in "$@"; do
                case "$a" in
                    if=*) local f=${a#if=}
                          if [ -b "$f" ] || [ -f "$f" ] || [ "$f" = /dev/zero ]; then okin=1; fi ;;
                    of=*) local f=${a#of=}
                          if [ -b "$f" ]; then okout=1; else deny "dd só grava em dispositivos de bloco: $f"; return; fi ;;
                esac
            done
            [ $okin = 1 ] && [ $okout = 1 ] || { deny "dd precisa de if= e of= válidos"; return; } ;;
        systemctl)
            case "$*" in
                "daemon-reload"|"enable --now udisks2.service"|"start udisks2.service"|\
                "enable --now fstrim.timer"|"disable --now fstrim.timer") ;;
                *) deny "systemctl não permitido: $*"; return ;;
            esac ;;
        nvme)
            case "${1:-}" in
                list|id-ctrl|id-ns|smart-log) ;;
                format)
                    [[ "${2:-}" =~ ^/dev/nvme[0-9]+n[0-9]+$ ]] || { deny "nvme format: dispositivo inválido"; return; }
                    [[ " $* " == *" --ses=1 "* || " $* " == *" --ses=2 "* ]] || { deny "nvme format exige --ses"; return; } ;;
                *) deny "nvme: subcomando não permitido: ${1:-}"; return ;;
            esac ;;
        blkdiscard)
            for a in "$@"; do
                [[ "$a" == -* ]] && continue
                [ -b "$a" ] || { deny "blkdiscard só aceita dispositivos de bloco"; return; }
            done ;;
        modprobe)
            for a in "$@"; do
                case "$a" in dm_mod|dm_crypt|ntfs3|exfat|vfat|btrfs|xfs|f2fs|md_mod|raid0|raid1|raid456|raid10) ;;
                    *) deny "módulo não permitido: $a"; return ;; esac
            done ;;
        cat)
            for a in "$@"; do [[ "$a" =~ $CAT_OK ]] || { deny "cat não permitido: $a"; return; }; done ;;
    esac
    return 0
}"""

APP_OPS = r"""# ------------------------------------------------------------ recuperação de dados
caller_ids() {  # usuário que abriu o DiskScope (os arquivos recuperados ficam com ele)
    CU=${PKEXEC_UID:-${SUDO_UID:-0}}
    [[ "$CU" =~ ^[0-9]+$ ]] || CU=0
    CG=$(id -g "$CU" 2>/dev/null || echo "$CU")
}

dest_ok() {  # pasta existente, não é link, pertence ao usuário
    local d=$1
    [ -d "$d" ] && [ ! -L "$d" ] || { echo "Destino inválido: $d"; return 1; }
    case "$d/" in
        /run/media/*|/var/tmp/*) ;;
        /|/bin/*|/boot/*|/dev/*|/efi/*|/etc/*|/lib/*|/lib32/*|/lib64/*|/opt/*|/proc/*|/root/*|/run/*|/sbin/*|\
        /sys/*|/usr/*|/var/*|/snap/*)
            echo "Pastas do sistema não podem receber arquivos recuperados: $d"; return 1 ;;
    esac
    [ "$(stat -c %u -- "$d")" = "$CU" ] || { echo "O destino precisa ser uma pasta sua: $d"; return 1; }
    return 0
}

src_ok() { [ -b "$1" ] || { echo "Origem precisa ser um dispositivo de bloco: $1"; return 1; }; }

stop_ok() { [[ "$1" =~ ^/dev/shm/diskscope-stop-[a-f0-9]{16}$ ]]; }

as_user() { setpriv --reuid="$CU" --regid="$CG" --init-groups -- "$@"; }

op_recover() {  # copia arquivos (por inode) com icat, gravando como o usuário
    local tok src dest off stop n i ino rel size target rc=0 ok=0 fail=0
    rd tok; rd src; rd dest; rd off; rd stop; rd n
    caller_ids
    local inos=() rels=()
    for ((i = 0; i < n; i++)); do rd ino; rd rel; inos+=("$ino"); rels+=("$rel"); done
    src_ok "$src" && dest=$(realpath -e -- "$dest") && dest_ok "$dest" && stop_ok "$stop" && \
        [[ "$off" =~ ^[0-9]+$ ]] || { end "$tok" 1; return; }
    for ((i = 0; i < n; i++)); do
        [ -e "$stop" ] && { echo "Interrompido pelo usuário."; rc=130; break; }
        ino=${inos[$i]}; rel=${rels[$i]}
        if ! [[ "$ino" =~ ^[0-9]+(-[0-9]+-[0-9]+)?$ ]] || [[ "$rel" == /* || "/$rel/" == */../* || -z "$rel" ]]; then
            echo "Item inválido ignorado: $rel"; fail=$((fail + 1)); continue
        fi
        echo "__FILE $((i + 1)) $n $rel"
        target="$dest/$rel"
        if icat -R -o "$off" "$src" "$ino" 2>/dev/null | as_user /bin/sh -c '
                t=$1; mkdir -p -- "$(dirname -- "$t")" || exit 1
                if [ -e "$t" ]; then b=${t%.*}; e=${t##*.}; [ "$b" = "$t" ] && e="" || e=".$e"
                    k=1; while [ -e "$b ($k)$e" ]; do k=$((k + 1)); done; t="$b ($k)$e"; fi
                cat > "$t"' sh "$target"; then
            ok=$((ok + 1))
        else
            echo "Falha ao recuperar: $rel"; fail=$((fail + 1))
        fi
    done
    echo "Recuperados: $ok  ·  falhas: $fail"
    [ $ok = 0 ] && [ $fail -gt 0 ] && rc=1
    end "$tok" "$rc"
}

run_stoppable() {  # $1 = arquivo de parada; resto = comando. Saída com ESC/CR viram quebras de linha.
    local stop=$1; shift
    local pidf rc
    pidf=$(mktemp /tmp/diskscope.XXXXXX)
    ( "$@" </dev/null 2>&1 & echo $! > "$pidf"; wait $!; echo "__RC $?" ) | tr '\033\r' '\n\n' &
    local pipe=$!
    sleep 0.3
    local pid; pid=$(cat "$pidf" 2>/dev/null)
    local stopped=0
    while kill -0 "$pipe" 2>/dev/null; do
        if [ $stopped = 0 ] && [ -e "$stop" ] && [ -n "$pid" ]; then
            kill "$pid" 2>/dev/null; stopped=1; echo "Interrompido pelo usuário."
        fi
        sleep 0.5
    done
    wait "$pipe"
    rm -f "$pidf"
}

op_carve() {  # PhotoRec: busca por assinatura, grava na pasta do usuário
    local tok src dest cmd stop out
    rd tok; rd src; rd dest; rd cmd; rd stop
    caller_ids
    src_ok "$src" && dest=$(realpath -e -- "$dest") && dest_ok "$dest" && stop_ok "$stop" || { end "$tok" 1; return; }
    [[ "$cmd" =~ ^[a-z0-9_,]+$ ]] || { echo "Opções inválidas."; end "$tok" 1; return; }
    out="$dest/Recuperados"
    local work; work=$(mktemp -d /tmp/diskscope.XXXXXX)
    cd "$work" || { end "$tok" 1; return; }
    TERM=xterm run_stoppable "$stop" photorec /log /d "$out" /cmd "$src" "$cmd"
    cd / && rm -rf "$work"
    chown -R -h "$CU:$CG" -- "$out".* 2>/dev/null
    echo "__DEST $out"
    end "$tok" 0
}

op_lostpart() {  # TestDisk: procura partições perdidas (só leitura) e devolve o log
    local tok src mode stop work
    rd tok; rd src; rd mode; rd stop
    src_ok "$src" && stop_ok "$stop" || { end "$tok" 1; return; }
    case "$mode" in quick) mode=analyze ;; deep) mode=analyze,search ;; *) end "$tok" 1; return ;; esac
    work=$(mktemp -d /tmp/diskscope.XXXXXX); cd "$work" || { end "$tok" 1; return; }
    TERM=xterm run_stoppable "$stop" testdisk /log /cmd "$src" "$mode"
    echo "__LOG_BEGIN"
    cat testdisk.log 2>/dev/null
    echo "__LOG_END"
    cd / && rm -rf "$work"
    end "$tok" 0
}

op_fstab() {
    local tok data n i d tmp out rc=0
    rd tok; rd data; rd n
    local dirs=()
    for ((i = 0; i < n; i++)); do rd d; dirs+=("$d"); done
    tmp=$(mktemp /etc/.fstab.diskscope.XXXXXX) || { end "$tok" 1; return; }
    printf '%s' "$data" | base64 -d > "$tmp" || rc=1
    for d in "${dirs[@]}"; do   # cria pontos de montagem novos (somente em áreas de dados)
        d=$(realpath -m -- "$d")
        if [[ "$d" =~ ^/(mnt|media|srv|home|data|dados)/[^/].*$ || "$d" =~ ^/[A-Za-z0-9_-]+$ ]] && \
           [[ ! "$d" =~ ^/(bin|boot|dev|efi|etc|lib|lib64|opt|proc|root|run|sbin|sys|tmp|usr|var)$ ]]; then
            [ -e "$d" ] || { mkdir -p -- "$d" && echo "Pasta criada: $d"; }
        else
            echo "Ponto de montagem não permitido: $d"; rc=1
        fi
    done
    if [ $rc = 0 ] && command -v findmnt >/dev/null; then
        echo "Validando com findmnt --verify…"
        out=$(findmnt --verify --tab-file "$tmp" 2>&1)
        echo "$out"
        if printf '%s\n' "$out" | grep -q '\[E\]'; then
            echo "O novo fstab tem erros — nada foi alterado."; rc=1
        fi
    fi
    if [ $rc = 0 ]; then
        cp -p /etc/fstab "/etc/fstab.diskscope-$(date +%Y%m%d-%H%M%S).bak" 2>/dev/null
        chmod 644 "$tmp" && mv -f "$tmp" /etc/fstab && echo "Backup salvo e /etc/fstab atualizado." || rc=1
        command -v systemctl >/dev/null && systemctl daemon-reload 2>/dev/null
    fi
    rm -f "$tmp"
    end "$tok" "$rc"
}

"""

HELPER = build_helper("diskscope", "DiskScope", ALLOW, APP_DEFS, APP_OPS,
                      dispatch="        FSTAB) op_fstab ;;\n        RECOVER) op_recover ;;\n        CARVE) op_carve ;;\n"
                      "        LOSTPART) op_lostpart ;;", version=4)
POLICY = build_policy("diskscope", "DiskScope", "gerenciar discos e partições", "manage disks and partitions")
INSTALLED_HELPER, POLICY_PATH = paths("diskscope")
