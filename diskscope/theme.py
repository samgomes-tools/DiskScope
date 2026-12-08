"""Tema do DiskScope: é o próprio scopekit.theme (as cores são definidas em tempo de execução)."""
import sys

import scopekit.theme as _theme

sys.modules[__name__] = _theme
