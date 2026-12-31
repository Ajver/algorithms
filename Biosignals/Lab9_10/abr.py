import numpy as np
import pywt


def detect_wave_v(signal, fs, wavelet="haar", scales=(6, 7)):
    x = np.asarray(signal, dtype=float)
    N = x.size
    J = max(scales)
    L = int(np.ceil(N / 2**J)) * 2**J
    xp = np.pad(x, (0, L - N), mode="reflect")

    comps = pywt.mra(xp, wavelet, level=J, transform="swt")

    S = sum(comps[J - j + 1] for j in scales)[:N]

    t = np.arange(N) * 1000 / fs
    idx = np.flatnonzero((t >= 5) & (t <= 9.5))
    n_hat = idx[np.argmax(S[idx])]
    return t[n_hat], S
