import collections


def score(seq):
    c = collections.Counter()
    for i, (y, r) in enumerate(seq):
        c.update(
            dict(
                n=1,
                exact=r == y,
                enough=r >= y,
                over=r > y,
                lower=y < 3,
                lowerHit=y < 3 and r == y,
                light=y == 0,
                lightHit=y == r == 0,
                lightOver=y == 0 and r > 0,
            )
        )
        c[f"tier{r}"] += 1
        if not i:
            c.update(dict(first=1, firstHit=y == r))
            continue
        t, p = seq[i - 1]
        move = p != r and min(p, r) >= 0
        hit = r == y
        c.update(
            dict(
                edges=1,
                switch=move,
                model=move and (p == 3) != (r == 3),
                effort=move and {p, r} != {2, 3},
                retainable=p == y,
                extra=p == y and move,
                retained=p == r == y,
                correctable=p != y,
                missCorrection=p != y and not hit,
            )
        )
        if y == t:
            c.update(dict(stable=1, stableGood=p == t, kept=p == t == r))
            continue
        up = y > t
        good = move and hit
        c.update(
            dict(
                required=1,
                moved=move,
                end=hit,
                lucky=hit and not move,
                actual=good,
                both=good and p == t,
                up=up,
                down=not up,
                actualUp=good and up,
                actualDown=good and not up,
                bothUp=good and up and p == t,
                bothDown=good and not up and p == t,
                heldTooLong=p == t and r == p,
                overshoot=r > y,
                aligned=move and (r > p) == up,
            )
        )
    return c
