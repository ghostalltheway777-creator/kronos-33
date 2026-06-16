__version__ = "0.1.0"

import os


def _load_user_env() -> None:
    """
    Læs HKCU\\Environment direkte ind i os.environ.
    [System.Environment]::SetEnvironmentVariable(...,'User') skriver til
    registry, men allerede-kørende processer (og deres børneprocesser)
    ser ikke ændringen før Explorer genstartes/log-out. Dette sikrer at
    Kronos altid ser de gemte API-nøgler, uanset hvordan processen blev startet.
    """
    if os.name != "nt":
        return
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            i = 0
            while True:
                try:
                    name, value, _ = winreg.EnumValue(key, i)
                except OSError:
                    break
                if value and not os.environ.get(name):
                    os.environ[name] = value
                i += 1
    except Exception:
        pass


_load_user_env()
