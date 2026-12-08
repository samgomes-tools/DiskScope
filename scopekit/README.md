# scopekit — base comum dos apps "Scope"

Pacote compartilhado pelo DiskScope e pensado para o HWScope, o PrintScope e o gerenciador de
tarefas. Ele reúne o que todos repetiam: o tema visual, os diálogos, a execução de comandos como
administrador e a detecção da distribuição.

Copie a pasta `scopekit/` para a raiz do projeto, ao lado do pacote do app, e importe.

## Módulos

| Módulo | Para que serve |
|---|---|
| `scopekit.theme` | Paleta e folha de estilo Qt do tema escuro comum. `app.setStyleSheet(build_qss())` |
| `scopekit.ui` | `ScopeDialog` (diálogo com cabeçalho e rodapé padrão), `btn`, `label`, `PasswordBox`, `PropsDialog`, `message()` e `ask()` no lugar do QMessageBox |
| `scopekit.root` | `RootHelper`: um processo root por sessão via pkexec, que executa **listas de argumentos sem shell**. Também traz `Cmd`, `Step`, `run_steps` (etapas com log e barra de progresso), `which` e `run_user` (sem as bibliotecas do AppImage) |
| `scopekit.helper` | Gera o script do ajudante root (`build_helper`) e a política do polkit (`build_policy`) de cada app |
| `scopekit.distro` | Detecta a distribuição (Arch, Debian/Ubuntu, Fedora, openSUSE e derivados), o gerenciador de pacotes, o comando de instalação, o agente do polkit e os módulos do kernel. Traz também `Check`/`report` para páginas de diagnóstico |

## Exemplo mínimo (num app novo)

```python
from PySide6.QtWidgets import QApplication
from scopekit import theme, ui
from scopekit.helper import build_helper, build_policy, paths
from scopekit.root import RootHelper, Step, C, run_steps, set_default_root
from scopekit.distro import DISTRO, install_command

APP = "hwscope"
HELPER = build_helper(APP, "HWScope", allow=["smartctl", "dmidecode", "sensors-detect"])
POLICY = build_policy(APP, "HWScope", "ler informações do hardware", "read hardware information")
ROOT = RootHelper(APP, HELPER, POLICY, *paths(APP))
set_default_root(ROOT)

app = QApplication([])
app.setStyleSheet(theme.build_qss())
ROOT.start()                                   # pede a senha uma vez (pkexec)
ok, msg = run_steps([Step("Ler SMART", [C("smartctl", "-a", "/dev/sda")])], print)
ui.message(None, "HWScope", msg, "ok" if ok else "error")
print(DISTRO.name, DISTRO.pm, install_command(["smartmontools"]))
```

## Segurança do ajudante

- Ele só executa os programas listados em `allow`; shells e interpretadores ficam de fora.
- Programas que gravam arquivos devem ter os argumentos validados na função bash `app_validate`.
  O DiskScope faz isso com `dd`, `cp`, `rm`, `blkdiscard`, `nvme`, `systemctl`, `modprobe` e `cat`
  (veja `diskscope/helper_script.py`).
- As operações embutidas são `RUN`, `INSTALL` (pacman, apt, dnf ou zypper, com nomes de pacote
  validados) e `INTEGRATE` (instala a política do polkit, que faz a janela de senha mostrar o nome
  do app). Operações próprias entram com `app_ops` e `dispatch` e são chamadas por `RootHelper.op()`.

## Como aplicar nos outros apps

1. Copie `scopekit/` para o projeto.
2. Troque o tema próprio por `scopekit.theme` e os diálogos por `ScopeDialog`, `message` e `ask`.
3. Se o app usa `sudo`, `pkexec` direto ou um `bash` root, troque por `RootHelper` com a lista de
   programas que ele realmente precisa.
4. Na tela de dependências, use `scopekit.distro` com um mapa de pacotes por família. O
   `diskscope/system.py` serve de modelo.
