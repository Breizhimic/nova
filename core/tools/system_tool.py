"""
Outil : etat du systeme (batterie, processeur, temperature, memoire, disque) via psutil.

Note temperature : psutil.sensors_temperatures() ne renvoie generalement RIEN sous
Windows (l'API n'y expose pas les sondes). La temperature CPU necessiterait un
outil tiers type LibreHardwareMonitor. On la donne donc en "best-effort" : si elle
est disponible on l'affiche, sinon on l'omet simplement.
"""

import os


def system_status() -> str:
    """Renvoie une phrase orale sur l'etat de la machine."""
    try:
        import psutil
    except ImportError:
        return "psutil isn't installed, so I can't read the system status."

    parts = []

    # Batterie (None sur un PC fixe sans batterie)
    try:
        bat = psutil.sensors_battery()
        if bat is not None:
            etat = "en charge" if bat.power_plugged else "on battery"
            parts.append(f"battery at {int(bat.percent)}% ({etat})")
    except Exception:
        pass

    # Processeur (petit intervalle pour une mesure realiste)
    try:
        parts.append(f"CPU at {int(psutil.cpu_percent(interval=0.3))}%")
    except Exception:
        pass

    # Temperature CPU (best-effort : souvent indisponible sous Windows)
    try:
        temps = psutil.sensors_temperatures() if hasattr(psutil, "sensors_temperatures") else {}
        for _label, entries in (temps or {}).items():
            if entries and entries[0].current:
                parts.append(f"temperature {int(entries[0].current)}°C")
                break
    except Exception:
        pass

    # Memoire vive
    try:
        m = psutil.virtual_memory()
        parts.append(f"memory at {int(m.percent)}% "
                     f"({m.used/(1024**3):.1f} of {m.total/(1024**3):.1f} gigabytes)")
    except Exception:
        pass

    # Disque systeme
    try:
        d = psutil.disk_usage("C:\\" if os.name == "nt" else "/")
        parts.append(f"disk at {int(d.percent)}% ({d.free/(1024**3):.0f} gigabytes free)")
    except Exception:
        pass

    if not parts:
        return "I couldn't read the system status."
    return "System status: " + ", ".join(parts) + "."
