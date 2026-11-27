"""Точка входа: Jarvis.exe."""
import os
import sys


def _fix_streams():
    # В exe без консоли stdout/stderr = None, а некоторые библиотеки пишут туда — подставляем «пустоту».
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115


def main():
    _fix_streams()
    if "--selftest" in sys.argv:
        from jarvis.selftest import run
        return run(sys.argv)
    from jarvis.app import main as app_main
    return app_main(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
