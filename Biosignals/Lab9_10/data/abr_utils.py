"""Funkcje pomocnicze do ćwiczenia ABR; bez implementacji detektora."""
from pathlib import Path

import numpy as np
from scipy.io import loadmat


def load_abr(directory="."):
    """Zwraca X, ref [ms], db, group, fs [Hz] dla trzech plików MAT."""
    X, ref, db, group = [], [], [], []
    for k in (2, 3, 4):
        name = f"abr_signal{k}"
        path = Path(directory) / f"{name}.mat"
        if not path.exists():
            # Obsługa nazw oryginalnych pobranych z sufiksem (1).
            path = Path(directory) / f"{name}(1).mat"
        rows = loadmat(path, simplify_cells=True)[name]
        for row in rows:
            x = np.asarray(row["data"], dtype=float).ravel()
            if x.size != 1000 or float(row["tfinal"]) != 10:
                raise ValueError(f"Nieoczekiwany format danych: {path}")
            X.append(x)
            ref.append(float(row["l5"]))
            db.append(float(row["dB"]))
            group.append(k)
    return (np.stack(X), np.asarray(ref), np.asarray(db),
            np.asarray(group), 100_000.0)


def add_noise(signal, snr_db, rng):
    """Dodaje szum gaussowski o zadanym SNR względem wariancji sygnału."""
    x = np.asarray(signal, dtype=float)
    if x.ndim != 1 or x.size < 2 or not np.all(np.isfinite(x)):
        raise ValueError("Wymagany skończony, jednowymiarowy sygnał.")
    if not np.isfinite(snr_db) or np.std(x) == 0:
        raise ValueError("SNR wymaga niezerowej wariancji i skończonej wartości.")
    z = rng.standard_normal(x.size)
    z -= z.mean()
    z /= z.std()
    return x + np.std(x) * 10.0 ** (-snr_db / 20.0) * z
