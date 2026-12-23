"""Point d'entrée pour PyInstaller (qui n'accepte pas « python -m anyx »)."""

from anyx.__main__ import main

if __name__ == "__main__":
    main()
