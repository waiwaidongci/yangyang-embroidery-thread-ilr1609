"""Generate photographed stitch grids with scale variation and reproduction drifts."""
from random import Random


def sample_rows():
    rng = Random(40265)
    motifs = ((0.34, 0.26, 0.22, 0.18), (0.22, 0.14, 0.42, 0.22),
              (0.20, 0.37, 0.21, 0.22), (0.17, 0.20, 0.27, 0.36),
              (0.32, 0.16, 0.23, 0.29), (0.29, 0.28, 0.18, 0.25))
    rows = []
    for index in range(180):
        motif, position = divmod(index, 30)
        prototype = position < 12
        total = rng.randrange(190, 430)
        shares = list(motifs[motif])
        if not prototype and position % 3 != 0:
            weak = (position + motif) % 4
            shares[weak] *= 0.37
        points = [round(total * part * rng.uniform(0.94, 1.06)) for part in shares]
        rows.append({
            "id": f"thread-{index + 1:03d}", "motif": f"pattern-{motif + 1}",
            "frame": f"ref-{position // 4 + 1}" if prototype else f"copy-{(position - 12) // 2 + 1}",
            "role_name": "reference" if prototype else "reproduction",
            **dict(zip(("scarlet_count", "ochre_count", "indigo_count", "jade_count"), points)),
        })
    return rows
