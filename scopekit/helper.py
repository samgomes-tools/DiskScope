"""scopekit.helper — gera o script do ajudante root e a política do polkit de cada app.

O ajudante não interpreta shell: recebe argumentos separados por NUL e só executa programas da
lista `allow`. Validações extras de argumentos ficam na função bash `app_validate` do app.

Exemplo (num app novo):

    HELPER = build_helper("hwscope", "HWScope", allow=["smartctl", "dmidecode", "sensors-detect"],
                          app_defs='app_validate() { return 0; }')
    POLICY = build_policy("hwscope", "HWScope")
"""
from __future__ import annotations

VENDOR = "io.github.samuelgomes"

_TEMPLATE = r"""#!/bin/bash
# @APP@-helper — executado como root pelo @NAME@ (via pkexec). Gerado por scopekit.
set -u
umask 022
export LC_ALL=C LANG=C PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
unset LD_PRELOAD LD_LIBRARY_PATH BASH_ENV ENV

ALLOW=" @ALLOW@ "

deny() { echo "@APP@-helper: recusado: $*"; return 126; }

@APP_DEFS@

validate() {  # $@ = argv
    local prog=$1; shift
    case " $ALLOW " in *" $prog "*) ;; *) deny "programa não permitido: $prog"; return ;; esac
    app_validate "$prog" "$@"
}

rd() { IFS= read -r -d '' "$1"; }

end() { printf '\n__DS_END_%s %d\n' "$1" "$2"; }

op_run() {
    local tok n i a input rc
    rd tok; rd n
    local args=()
    for ((i = 0; i < n; i++)); do rd a; args+=("$a"); done
    rd input
    if ! validate "${args[@]}"; then end "$tok" 126; return; fi
    if [ -n "$input" ]; then
        printf '%s' "$input" | base64 -d | "${args[@]}" 2>&1
        rc=${PIPESTATUS[2]}
    else
        "${args[@]}" </dev/null 2>&1
        rc=$?
    fi
    end "$tok" "$rc"
}

op_install() {
    local tok pm n i p pkgs=() rc
    rd tok; rd pm; rd n
    for ((i = 0; i < n; i++)); do
        rd p
        [[ "$p" =~ ^[a-z0-9][a-z0-9+_.-]*$ ]] && pkgs+=("$p")
    done
    if [ ${#pkgs[@]} = 0 ]; then echo "Nenhum pacote válido."; end "$tok" 1; return; fi
    case "$pm" in
        pacman) pacman -S --needed --noconfirm "${pkgs[@]}" </dev/null 2>&1; rc=$? ;;
        apt)    export DEBIAN_FRONTEND=noninteractive
                echo "Atualizando a lista de pacotes (apt-get update)…"
                apt-get update </dev/null 2>&1
                apt-get install -y "${pkgs[@]}" </dev/null 2>&1; rc=$? ;;
        dnf)    dnf install -y "${pkgs[@]}" </dev/null 2>&1; rc=$? ;;
        zypper) zypper --non-interactive install "${pkgs[@]}" </dev/null 2>&1; rc=$? ;;
        *)      echo "Gerenciador de pacotes não suportado: $pm"; rc=1 ;;
    esac
    end "$tok" "$rc"
}

op_integrate() {
    local tok h pol rc=0
    rd tok; rd h; rd pol
    if [ "$h" = "-" ]; then
        rm -f @INSTALLED@ @POLICY@
        rmdir @LIBEXEC@ 2>/dev/null
        echo "Integração removida."
    else
        install -d -m 755 @LIBEXEC@ /usr/share/polkit-1/actions || rc=1
        printf '%s' "$h" | base64 -d > @INSTALLED@ && \
            chmod 755 @INSTALLED@ && chown root:root @INSTALLED@ || rc=1
        printf '%s' "$pol" | base64 -d > @POLICY@ && \
            chmod 644 @POLICY@ || rc=1
        [ $rc = 0 ] && echo "Integração instalada: @INSTALLED@"
    fi
    end "$tok" "$rc"
}

@APP_OPS@

echo "SCOPEKIT-HELPER-READY $(id -u) @VERSION@"
while rd op; do
    case "$op" in
        RUN) op_run ;;
        INSTALL) op_install ;;
        INTEGRATE) op_integrate ;;
@DISPATCH@
        EXIT) exit 0 ;;
        *) echo "@APP@-helper: operação desconhecida"; exit 2 ;;
    esac
done
"""


def paths(app_id: str) -> tuple[str, str]:
    """(caminho do ajudante instalado, caminho da política do polkit)."""
    return (f"/usr/local/libexec/{app_id}/{app_id}-helper",
            f"/usr/share/polkit-1/actions/{VENDOR}.{app_id}.policy")


def build_helper(app_id: str, name: str, allow: list, app_defs: str = "app_validate() { return 0; }",
                 app_ops: str = "", dispatch: str = "", version: int = 3) -> str:
    """app_defs deve definir `app_validate prog args...` (retorna != 0 para recusar).
    app_ops/dispatch adicionam operações próprias (ex.: FSTAB) chamadas via RootHelper.op()."""
    installed, policy = paths(app_id)
    return (_TEMPLATE.replace("@APP@", app_id).replace("@NAME@", name)
            .replace("@ALLOW@", " ".join(sorted(set(allow) | {"id"})))
            .replace("@APP_DEFS@", app_defs).replace("@APP_OPS@", app_ops).replace("@DISPATCH@", dispatch)
            .replace("@INSTALLED@", installed).replace("@POLICY@", policy)
            .replace("@LIBEXEC@", installed.rsplit("/", 1)[0]).replace("@VERSION@", str(version)))


def build_policy(app_id: str, name: str, what_pt: str = "gerenciar o sistema",
                 what_en: str = "manage the system") -> str:
    installed, _ = paths(app_id)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE policyconfig PUBLIC "-//freedesktop//DTD PolicyKit Policy Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/PolicyKit/1/policyconfig.dtd">
<policyconfig>
  <vendor>{name}</vendor>
  <action id="{VENDOR}.{app_id}.manage">
    <description>{name}: {what_en}</description>
    <description xml:lang="pt_BR">{name}: {what_pt}</description>
    <message>Authentication is required to {what_en} with {name}</message>
    <message xml:lang="pt_BR">O {name} precisa de autenticação para {what_pt}</message>
    <icon_name>system-run</icon_name>
    <defaults>
      <allow_any>auth_admin</allow_any>
      <allow_inactive>auth_admin</allow_inactive>
      <allow_active>auth_admin</allow_active>
    </defaults>
    <annotate key="org.freedesktop.policykit.exec.path">{installed}</annotate>
  </action>
</policyconfig>
"""
