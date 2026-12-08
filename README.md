<p align="center">
  <img src="packaging/diskscope.png" width="96" alt="Ícone do DiskScope">
</p>

<h1 align="center">DiskScope</h1>

<p align="center">
Gerenciador de discos e partições para Linux, no estilo do Gerenciamento de Disco do Windows,
distribuído como AppImage. Visual do KDE Plasma 6. Desenvolvido por <b>Samuel Gomes</b>.
</p>

<p align="center">
  <a href="https://github.com/samgomes-tools/DiskScope/releases/latest"><b>⬇ Baixar a versão mais recente</b></a>
</p>

![DiskScope — discos e partições](docs/screenshots/discos-escuro.png)

## Capturas de tela

O visual segue o seu KDE Plasma: cores, cor de destaque, fonte e tema claro ou escuro.

| Tema claro | Recuperar dados |
|---|---|
| ![Tema claro](docs/screenshots/discos-claro.png) | ![Recuperar dados](docs/screenshots/recuperar-dados.png) |
| **Montagem automática (fstab)** | **Janela estreita: barra lateral recolhida** |
| ![Montagem automática](docs/screenshots/montagem-automatica.png) | ![Janela estreita](docs/screenshots/janela-estreita.png) |
| **Novo volume** | **Aviso de atualização** |
| ![Novo volume](docs/screenshots/novo-volume.png) | ![Atualização](docs/screenshots/atualizacao.png) |

<details>
<summary><b>Animações</b> (troca de página, destaque da barra lateral, barra recolhível)</summary>

![Animações](docs/screenshots/animacoes.gif)

</details>

## Instalar

Baixe o `DiskScope-<versão>-x86_64.AppImage` em
[Releases](https://github.com/samgomes-tools/DiskScope/releases/latest) e rode:

```bash
chmod +x DiskScope-*-x86_64.AppImage
./DiskScope-*-x86_64.AppImage
```

O app se atualiza sozinho pelas Releases deste repositório.

## Funções

- **Discos e partições:** criar, excluir, formatar, redimensionar e mover (arrastando as bordas no mapa),
  copiar/colar partições, rótulos, flags, tipos, nova tabela GPT/MBR, fila de operações com desfazer.
- **Sistemas de arquivos:** ext2/3/4, NTFS, FAT32, exFAT, Btrfs (subvolumes e snapshots), XFS, F2FS, swap,
  LUKS (criptografia) e BitLocker (desbloqueio).
- **Clonar disco:** assistente em 4 etapas, inclusive para um disco **menor** (ex.: HD → SSD), mantendo
  UUIDs, subvolumes Btrfs e o código de inicialização.
- **Recuperar dados:**
  - *Arquivos apagados* — lista os arquivos excluídos com nome e pasta (NTFS, FAT32, exFAT, ext2/3),
    com filtros por tipo e estado; salva em outra pasta sem alterar a origem.
  - *Busca profunda* — PhotoRec por assinatura (fotos, vídeos, documentos…), funciona em qualquer sistema de
    arquivos, mesmo formatado; pode ler só o espaço livre.
  - *Partições perdidas* — TestDisk encontra partições excluídas; dá para ver os arquivos delas ou
    recolocá-las na tabela.
- **LVM, RAID (mdadm), montagem automática (fstab)**, SMART, TRIM, apagamento seguro, gravação de ISO.
- **Diagnóstico:** detecta a distribuição (Arch, Debian/Ubuntu, Fedora, openSUSE) e instala o que faltar
  pelo gerenciador de pacotes oficial (pacman, apt, dnf, zypper).

## Executar a partir do código

```bash
pip install PySide6
python3 run.py
```

As operações que exigem administrador passam por um ajudante executado com `pkexec`, que só aceita uma
lista fechada de programas, com os argumentos validados (`diskscope/helper_script.py`).

## Gerar o AppImage

```bash
./build.sh
```

## Atualização automática (GitHub Releases)

O app consulta `https://api.github.com/repos/<repo>/releases/latest` uma vez por dia (pode desligar em
*Sobre o DiskScope*) e, se houver versão maior, mostra um aviso com **Atualizar agora**: baixa o AppImage
novo ao lado do atual, confere o SHA-256 (se a release tiver `SHA256SUMS` ou `*.sha256`) e troca o
arquivo de forma atômica; depois é só reiniciar.

Para publicar uma versão:

1. Aumente `VERSION` em `diskscope/app_common.py` e rode `./build.sh`.
2. Crie uma release com a tag `v<versão>` (ex.: `v1.8.0`) e anexe `DiskScope-<versão>-x86_64.AppImage`
   e, de preferência, o `SHA256SUMS` (`sha256sum DiskScope-*.AppImage > SHA256SUMS`).

O repositório fica em `UPDATE_REPO` (`diskscope/app_common.py`) e pode ser trocado pela variável de
ambiente `DISKSCOPE_UPDATE_REPO=dono/repositorio`. Rascunhos e pré-lançamentos são ignorados.

## Testes

Os testes usam dispositivos loop e precisam de root:

```bash
sudo python3 tests/run_tests.py
```

## Licença e créditos

O DiskScope é software livre, distribuído sob a **GNU General Public License versão 3** (GPL-3.0):
você pode usar, estudar, modificar e redistribuir, desde que as versões modificadas continuem sob a
mesma licença. Veja o texto completo em [LICENSE](LICENSE).

Desenvolvido por Samuel Gomes. Usa as ferramentas livres util-linux, parted, e2fsprogs, ntfs-3g,
dosfstools, Sleuth Kit, TestDisk/PhotoRec, entre outras, instaladas pelo sistema.
