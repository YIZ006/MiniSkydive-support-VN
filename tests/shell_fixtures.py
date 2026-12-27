"""Regression cases independent of the first-run calibration plan."""
from skydive_agent.windows_shell_samples import generate, score


def cases():
    # name, screen, scale, edge, alignment, theme, columns, app count
    rows = [
        ('notebook', (1366, 768), 1., 'bottom', 'left', 'dark', 3, 7),
        ('compact', (1440, 900), 1.25, 'bottom', 'center', 'light', 2, 5),
        ('studio', (1920, 1080), 1., 'bottom', 'center', 'dark', 5, 9),
        ('side', (1600, 900), 1., 'left', 'left', 'light', 4, 8),
        ('portrait', (1080, 1920), 1.25, 'right', 'center', 'dark', 3, 6),
        ('upper', (1920, 1200), 1.5, 'top', 'left', 'light', 3, 8),
        ('panorama', (3440, 1440), 1.25, 'bottom', 'center', 'dark', 4, 9),
        ('high_dpi', (3840, 2160), 2., 'bottom', 'center', 'light', 5, 8),
        ('workbench', (2560, 1440), 1.5, 'bottom', 'left', 'dark', 4, 6),
        ('dock', (2560, 1600), 1.75, 'right', 'left', 'light', 2, 7),
        ('tower', (1440, 2560), 1.5, 'left', 'center', 'dark', 3, 9),
        ('unobstructed', (1920, 1080), 1.25, 'hidden', 'left', 'light', 3, 0),
        ('freeform', (1680, 1050), 1., 'bottom', 'center', 'dark', 0, 5),
        ('minimal', (1366, 768), 1., 'hidden', 'left', 'dark', 0, 0),
    ]
    return [dict(name=n, size=sz, scale=s, edge=e, align=a, theme=t,
                 columns=c, count=k, seed=i + 42, jpeg=85 if i in (1, 4, 8, 11) else 0,
                 stress=not c or e == 'hidden')
            for i, (n, sz, s, e, a, t, c, k) in enumerate(rows)]


def challenges():
    """Additional configurations kept separate from the original tuning set."""
    rows = [
        ('fractional', (1536, 864), 1.15, 'top', 'center', 'light', 3, 6, 71),
        ('dense', (2256, 1504), 1.6, 'bottom', 'left', 'dark', 6, 11, 0),
        ('few_apps', (1280, 800), 1., 'bottom', 'center', 'dark', 2, 3, 0),
        ('one_column', (1920, 1080), 1.25, 'bottom', 'left', 'light', 1, 6, 0),
        ('vertical_jpeg', (1200, 1920), 1.35, 'left', 'center', 'dark', 4, 7, 64),
    ]
    return [dict(name=n, size=sz, scale=s, edge=e, align=a, theme=t,
                 columns=c, count=k, seed=i + 120, jpeg=j, stress=True)
            for i, (n, sz, s, e, a, t, c, k, j) in enumerate(rows)]
