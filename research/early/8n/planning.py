"""Illustrative paired sample sizing. No outcomes or tariffs assumed observed."""

import json
from math import ceil, log
from statistics import NormalDist


def design(discordance, sd=1, ratio=0.85, power=0.8, m=5, icc=0.1, loss=0.1):
    z = NormalDist().inv_cdf
    critical = z(0.975) + z(power)
    quality = critical**2 * discordance / 0.02**2
    cost_zero = (critical * sd / log(1 / ratio)) ** 2
    cost_point = (z(power) * sd / log(0.9 / ratio)) ** 2
    # require every individual condition with specified marginal power
    n = max(quality, cost_zero, cost_point)
    return dict(
        discordance=discordance,
        logInfluenceSD=sd,
        expectedRatio=ratio,
        power=power,
        perProject=m,
        icc=icc,
        attrition=loss,
        quality=ceil(quality),
        costCI=ceil(cost_zero),
        costPoint=ceil(cost_point),
        independent=ceil(n),
        planned=m * ceil(ceil(n) * (1 + (m - 1) * icc) / (1 - loss) / m),
    )


if __name__ == "__main__":
    print(
        json.dumps(
            [design(d) for d in (0.05, 0.1, 0.2)] + [design(0.1, power=1 - 0.2 / 3)],
            indent=2,
        )
    )
