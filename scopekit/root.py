"""scopekit.root — execução privilegiada sem shell para os apps "Scope".

Um processo ajudante (bash) é aberto uma vez por sessão via pkexec. O app envia listas de
argumentos separadas por NUL; o ajudante só executa programas da sua lista permitida.
Veja scopekit.helper.build_helper para gerar o script do ajudante de cada app.
"""
from __future__ import annotations

import base64
import os
import re
import secrets
import shlex
import shutil
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from typing import Callable, Optional

SYS_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"


# ----------------------------------------------------------------- utilidades
def clean_env() -> dict:
    """Ambiente sem as bibliotecas do bundle (PyInstaller/AppImage)."""
    env = dict(os.environ)
    for k in ("LD_LIBRARY_PATH", "LD_PRELOAD"):
        orig = env.pop(k + "_ORIG", None)
        if orig:
            env[k] = orig
        else:
            env.pop(k, None)
    for k in list(env):
        if k.startswith(("PYTHON", "QT_PLUGIN", "QML", "_MEI", "APPDIR_")) or k in (
            "QT_QPA_PLATFORM_PLUGIN_PATH",
        ):
            env.pop(k, None)
    env["PATH"] = env.get("PATH", "") + ":" + SYS_PATH
    env["LC_ALL"] = "C"
    env["LANG"] = "C"
    return env


def which(tool: str) -> Optional[str]:
    return shutil.which(tool, path=os.environ.get("PATH", "") + ":" + SYS_PATH)


def run_user(argv: list[str], timeout: int = 30) -> tuple[int, str]:
    try:
        p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           env=clean_env(), timeout=timeout, stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout.decode(errors="replace")
    except FileNotFoundError:
        return 127, f"{argv[0]}: não encontrado"
    except subprocess.TimeoutExpired:
        return 124, "tempo esgotado"



# ------------------------------------------------------------ comandos/etapas
@dataclass
class Cmd:
    """Um comando executado pelo ajudante root (sem shell)."""
    argv: list
    input: Optional[bytes] = None
    ok: tuple = (0,)
    soft: bool = False          # falha ignorada
    total: Optional[int] = None  # bytes esperados (barra de progresso do dd)
    secret: bool = False         # entrada sensível (senha) — nunca exibida

    def show(self) -> str:
        s = shlex.join(str(a) for a in self.argv)
        if self.input is not None:
            s += "  < (senha)" if self.secret else "  < (dados)"
        return s


@dataclass
class Step:
    desc: str
    cmds: object                # list[Cmd] ou callable(ctx) -> int
    allow_fail: bool = False

    def show(self) -> str:
        if callable(self.cmds):
            return "(etapa com verificações internas)"
        return "\n".join(c.show() for c in self.cmds)


_DEFAULT_ROOT = None


def set_default_root(root: "RootHelper"):
    """Define o ajudante usado por StepContext/run_steps quando nenhum é informado."""
    global _DEFAULT_ROOT
    _DEFAULT_ROOT = root


class StepContext:
    def __init__(self, log: Callable[[str], None], progress: Optional[Callable[[int, int], None]] = None,
                 root: "RootHelper" = None):
        self.log = log
        self.progress = progress or (lambda done, total: None)
        self.root = root

    def run(self, cmd: "Cmd | list") -> tuple[int, str]:
        if isinstance(cmd, list):
            cmd = Cmd(cmd)
        self.log("$ " + cmd.show())
        total = cmd.total

        def on_line(line, cr=False):
            m = re.match(r"\s*(\d+) bytes", line)                      # dd status=progress
            r = re.match(r"\s*([\d,.]+)\s+(\d+)%", line)                # rsync --info=progress2
            if total and m:
                self.progress(int(m.group(1)), total)
                if cr:
                    return
            elif r:
                done = int(re.sub(r"[,.]", "", r.group(1)))
                pct = int(r.group(2))
                self.progress(done, total or max(done, 1) * 100 // max(pct, 1) if pct else done)
                if cr:
                    return
            self.log(line)

        rc, out = (self.root or _DEFAULT_ROOT).run(cmd.argv, cmd.input, on_line)
        if total and rc == 0:
            self.progress(total, total)
        return rc, out

    def run_all(self, cmds: list) -> int:
        for c in cmds:
            rc, _ = self.run(c)
            if rc not in c.ok and not c.soft:
                return rc or 1
        return 0


def run_steps(steps: list, log: Callable[[str], None], on_step=None, progress=None,
              root: "RootHelper" = None) -> tuple[bool, str]:
    ctx = StepContext(log, progress, root)
    for i, s in enumerate(steps):
        if on_step:
            on_step(i, "run")
        log(f"\n▶ {s.desc}")
        try:
            rc = s.cmds(ctx) if callable(s.cmds) else ctx.run_all(s.cmds)
        except AuthError:
            raise
        except Exception as e:  # erro inesperado na etapa
            log(f"Erro: {e}")
            rc = 1
        if rc != 0 and not s.allow_fail:
            if on_step:
                on_step(i, "fail")
            return False, f"Falhou em: {s.desc} (código {rc})"
        if on_step:
            on_step(i, "ok" if rc == 0 else "warn")
    return True, "Operação concluída com sucesso."


def C(*argv, **kw) -> Cmd:
    return Cmd([str(a) for a in argv], **kw)


# ------------------------------------------------------------------ ajudante root
class AuthError(RuntimeError):
    pass


def integration_state(helper: str, installed: str, policy_path: str) -> str:
    """'ok' (instalada e atual), 'old' (desatualizada) ou 'none'."""
    if not (os.path.exists(installed) and os.path.exists(policy_path)):
        return "none"
    try:
        with open(installed) as f:
            return "ok" if f.read() == helper else "old"
    except OSError:
        return "old"


class RootHelper:
    """Processo root persistente que executa listas de argumentos permitidas."""

    def __init__(self, app_id: str, helper: str, policy: str, installed: str, policy_path: str):
        """helper/policy: textos gerados por scopekit.helper; installed/policy_path: onde a integração
        com o polkit é instalada (fora do AppImage, legível pelo root)."""
        self.app_id, self.helper, self.policy = app_id, helper, policy
        self.installed, self.policy_path = installed, policy_path
        self.proc: Optional[subprocess.Popen] = None
        self.lock = threading.RLock()
        self.buf = b""
        self.mode = ""

    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self):
        if self.alive:
            return
        tmp = None
        if os.geteuid() == 0:
            tmp = self._write_tmp()
            argv = [which("bash") or "/bin/bash", tmp]
            self.mode = "root"
        else:
            pk = which("pkexec")
            if not pk:
                raise AuthError("pkexec não encontrado. Instale o pacote 'polkit'.")
            if self.integration() == "ok":
                argv = [pk, self.installed]
                self.mode = "integrado"
            else:
                tmp = self._write_tmp()
                argv = [pk, which("bash") or "/usr/bin/bash", tmp]
                self.mode = "temporário"
        self.buf = b""
        self.proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, env=clean_env(), bufsize=0)
        try:
            line = None
            while True:
                r = self._readline()
                if r is None:
                    break
                if r[0].startswith("SCOPEKIT-HELPER-READY"):
                    line = r[0]
                    break
            if not line or line.split()[1] != "0":
                self.close()
                raise AuthError("Autenticação cancelada ou negada.")
        finally:
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass

    def integration(self) -> str:
        return integration_state(self.helper, self.installed, self.policy_path)

    def _write_tmp(self) -> str:
        base = os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()
        if not os.path.isdir(base):
            base = tempfile.gettempdir()
        path = os.path.join(base, f"{self.app_id}-helper-{secrets.token_hex(6)}.sh")
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o700)
        with os.fdopen(fd, "w") as f:
            f.write(self.helper)
        return path

    def close(self):
        if self.proc:
            try:
                self.proc.stdin.write(b"EXIT\0")
                self.proc.stdin.flush()
            except Exception:
                pass
            try:
                self.proc.wait(timeout=2)
            except Exception:
                self.proc.kill()
        self.proc = None

    def _readline(self):
        """Lê até \\n ou \\r. Retorna (texto, foi_cr) ou None no fim."""
        fd = self.proc.stdout.fileno()
        while True:
            m = re.search(rb"[\r\n]", self.buf)
            if m:
                line = self.buf[:m.start()]
                cr = self.buf[m.start():m.end()] == b"\r"
                self.buf = self.buf[m.end():]
                return line.decode(errors="replace"), cr
            chunk = os.read(fd, 65536)
            if not chunk:
                if self.buf:
                    line, self.buf = self.buf, b""
                    return line.decode(errors="replace"), False
                return None
            self.buf += chunk

    def _request(self, fields: list, on_line=None) -> tuple[int, str]:
        with self.lock:
            if not self.alive:
                raise AuthError("Sem privilégios de administrador.")
            tok = secrets.token_hex(8)
            data = []
            for i, f in enumerate(fields):
                if i == 1:
                    data.append(tok)
                data.append(f)
            payload = b"".join((x if isinstance(x, bytes) else str(x).encode()) + b"\0" for x in data)
            if b"\0" in b"".join(x if isinstance(x, bytes) else str(x).encode() for x in data):
                raise ValueError("Argumento inválido (contém byte nulo).")
            self.proc.stdin.write(payload)
            self.proc.stdin.flush()
            marker = "__DS_END_" + tok
            lines = []
            while True:
                r = self._readline()
                if r is None:
                    self.proc = None
                    raise AuthError("O processo administrador terminou inesperadamente.")
                line, cr = r
                if line.startswith(marker):
                    rc = int(line.split()[-1])
                    break
                if not cr:
                    lines.append(line)
                if on_line:
                    try:
                        on_line(line, cr)
                    except TypeError:
                        if not cr:
                            on_line(line)
            if lines and lines[-1] == "":
                lines.pop()
            return rc, "\n".join(lines)

    # ---- operações
    def run(self, argv: list, input: Optional[bytes] = None, on_line=None) -> tuple[int, str]:
        b64 = base64.b64encode(input).decode() if input else ""
        return self._request(["RUN", len(argv), *[str(a) for a in argv], b64], on_line)

    def out(self, argv: list) -> str:
        return self.run(argv)[1]

    def op(self, name: str, fields: list, on_line=None) -> tuple[int, str]:
        """Operação extra definida pelo app (extra_ops em build_helper)."""
        return self._request([name, *fields], on_line)

    def install(self, pm: str, pkgs: list, on_line=None) -> tuple[int, str]:
        """pm: pacman | apt | dnf | zypper (detectado em system.DISTRO)."""
        return self._request(["INSTALL", pm, len(pkgs), *pkgs], on_line)

    def integrate(self, install: bool = True, on_line=None) -> tuple[int, str]:
        if not install:
            return self._request(["INTEGRATE", "-", "-"], on_line)
        return self._request(["INTEGRATE", base64.b64encode(self.helper.encode()).decode(),
                              base64.b64encode(self.policy.encode()).decode()], on_line)


