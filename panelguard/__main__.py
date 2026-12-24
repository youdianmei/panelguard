"""主入口：python -m panelguard <工程>.eprj3 --net VBAT --amps 3

早期底座的复刻体检能力仍可通过 python -m panelguard.cli 使用。
"""
import sys

from .solver import main

if __name__ == "__main__":
    sys.exit(main())
