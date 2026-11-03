"""A picture of a model, coloured per object: the dashboard's model tile and its NS 3451 / NS 3457-8
pages (bygg_landskap.py).

    masker(ifc, label, sha16, cache)      tessellate once per file: <cache>/maske/<label>_<sha16>.npz
    tegn(sett, bredde_px, hoyde_px)       render offscreen to a PIL image

Meshes come from ifcfast (`iter_meshes(unit="m")`, its `global_shift` added back), so every model
lies in the same world frame and Revit's slabs and openings, which carry their position in the
geometry rather than in ObjectPlacement, land where they are. The degenerate giant planes of
ifcfast#66 are dropped by extent (a mesh far larger than the model's own elements). One file at a
time; RIV (139 MB) peaked at 0.8 GB.

The renderer is numpy alone, nothing to install and nothing to crash on Windows: a fixed iso-like
orthographic view (from the south-east, 30° up), flat Lambert shading per triangle, a z-buffer
filled by sampling each triangle at a few samples per pixel at twice the size, then downscaled.
Only the objects given a colour are drawn (the counted set); the rest are left out.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np

VERSJON = 1         # the mesh file
TEGNING = 13        # the picture: part of a cached picture's key
STABEL = 2          # the exploded stack's own drawing: part of its cached picture's key
AZIMUT = -45.0      # degrees from +x (east), counterclockwise: the camera stands south-east
HOYDE = 30.0        # degrees above the horizon
OVERSAMPLE = 2
# The frame is the building's core: the objects' projected centres between the KJERNE percentiles,
# widened to the outermost 0.5 % only as far as UTVID of the core's width on each side (the
# building's own perimeter), then padded a little. What lies further out (site pipes, a stray
# object at the origin) runs off the edge rather than shrinking the building.
KJERNE = 5.0
UTVID = 0.5


def kjerne(S):
    lo, hi = np.percentile(S, KJERNE, 0), np.percentile(S, 100 - KJERNE, 0)
    w = hi - lo
    return (np.maximum(np.percentile(S, 0.5, 0), lo - UTVID * w),
            np.minimum(np.percentile(S, 99.5, 0), hi + UTVID * w))
TETTHET = 1.4       # samples per supersampled pixel of a triangle's projected area


def maskefil(cache: Path, label: str, sha16: str) -> Path:
    return cache / "maske" / f"{label}_{sha16}.npz"


def masker(ifc: Path, label: str, sha16: str, cache: Path) -> Path:
    """The model's meshes in world metres, cached by file hash: vertices relative to `origo` as
    float32, faces, and per mesh its GlobalId and its range of faces."""
    ut = maskefil(cache, label, sha16)
    if ut.exists():
        return ut
    import ifcfast
    m = ifcfast.open(str(ifc))
    it = m.iter_meshes(unit="m")
    origo = np.asarray(getattr(it, "global_shift", (0.0, 0.0, 0.0)) or (0.0, 0.0, 0.0), float).reshape(3)
    guider, vs, fs, utstrekning = [], [], [], []
    nv = 0
    for mesh in it:
        V = np.asarray(mesh.vertices, np.float64).reshape(-1, 3)
        F = np.asarray(mesh.faces, np.int64).reshape(-1, 3)
        if not len(V) or not len(F):
            continue
        F = F[(F < len(V)).all(1)]
        if not len(F):
            continue
        guider.append(mesh.guid)
        vs.append(V.astype(np.float32))
        fs.append((F + nv).astype(np.int32))
        utstrekning.append(float((V.max(0) - V.min(0)).max()))
        nv += len(V)
    if not guider:
        raise SystemExit(f"FEIL: {label}: ingen geometri i {ifc.name}")
    # ifcfast#66: a degenerate plane spans far beyond the model; a real element (a 127 m roof) does not
    grense = max(50.0, 10.0 * float(np.percentile(utstrekning, 99)))
    behold = [i for i, e in enumerate(utstrekning) if e <= grense]
    tri_fra = np.cumsum([0] + [len(fs[i]) for i in behold])
    ut.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(ut, versjon=VERSJON, origo=origo, V=np.concatenate(vs),
                        F=np.concatenate([fs[i] for i in behold]), tri_fra=tri_fra.astype(np.int64),
                        guid=np.array([guider[i] for i in behold]), forkastet=len(guider) - len(behold))
    return ut


def les(sti: Path) -> dict:
    with np.load(sti, allow_pickle=False) as z:
        if int(z["versjon"]) != VERSJON:
            raise SystemExit(f"FEIL: {sti.name} er fra en annen versjon av modellbilde.py, slett den")
        return {k: z[k] for k in z.files}


def _akser(blikk: float | None = None):
    a, e = math.radians(AZIMUT), math.radians(HOYDE if blikk is None else blikk)
    d = np.array([math.cos(e) * math.cos(a), math.cos(e) * math.sin(a), math.sin(e)])   # towards the camera
    r = np.cross([0.0, 0.0, 1.0], d)
    r /= np.linalg.norm(r)
    u = np.cross(d, r)
    lys = d * 0.55 + np.array([0.0, 0.0, 1.0]) * 0.65 + r * 0.25
    return r, u, d, lys / np.linalg.norm(lys)


def tegn(sett: list[tuple[dict, dict[str, tuple[int, int, int]]]], bredde: int, hoyde: int,
         bakgrunn: tuple[int, int, int, int] = (0, 0, 0, 0), rang: dict[str, int] | None = None,
         blikk: float | None = None, ramme: tuple | None = None,
         nivaa_m: dict[str, float] | None = None, brudd: float = 8.0):
    """Render the given (meshes, colour per GlobalId) sets in one picture of bredde × hoyde px.
    Objects without a colour are not drawn. Returns a PIL RGBA image; None when nothing is drawn.

    With `rang` (GlobalId -> the rank of its storey, lowest 0) the picture is the exploded storey
    view: the ranks are stacked in order, each one lifted until its whole band in the picture clears
    the band of the rank below by a small margin, so every storey reads on its own. A storey keeps
    its own geometry; only the gaps are made, and the frame scales the whole stack to fit. Returns (image, anchors) then, an
    anchor per rank: the right edge and the middle height of its objects in the picture, in px.

    With `nivaa_m` (GlobalId -> its host storey's stated elevation, m) every object is drawn at its
    height above its own storey, on its rank's plate: the data as presented. Where that height is
    more than `brudd` metres (or the object lies more than `brudd` below), the empty height is cut:
    the object sits on a band just above (below) its plate, and the anchors carry a break mark with
    the real heights. An object without an entry stands on its plate. The result is then
    (image, {"ankre": anchors, "brudd": [[rank, x, y, "over"|"under", from m, to m], ...]}).

    `blikk` replaces the view's elevation (degrees); `ramme` (from `ramme()`) replaces the picture's
    own frame, so several pictures share one view and one scale."""
    from PIL import Image
    r, u, d, lys = _akser(blikk)
    base = sett[0][0]["origo"]
    deler, guider_i = [], []
    for mk, farge in sett:
        guid = mk["guid"]
        idx = np.array([i for i, g in enumerate(guid) if str(g) in farge], np.int64)
        if not len(idx):
            continue
        fra, til = mk["tri_fra"][idx], mk["tri_fra"][idx + 1]
        tri = np.concatenate([np.arange(a, b) for a, b in zip(fra, til)])
        objekt = np.repeat(np.arange(len(idx)), til - fra)
        rgb = np.array([farge[str(guid[i])] for i in idx], np.float32)
        V = mk["V"].astype(np.float64) + (mk["origo"] - base)
        nivaa = (np.array([rang.get(str(guid[i]), 0) for i in idx], np.int64)[objekt] if rang is not None else None)
        deler.append([V, mk["F"][tri], rgb[objekt], objekt, nivaa])
        guider_i.append([str(guid[i]) for i in idx])
    if not deler:
        return None
    brutt = [None] * len(deler)
    baandinfo: dict[tuple[int, str], list] = {}
    if rang is not None and nivaa_m is not None:
        # each object at its height above its own storey; the empty height above `brudd` cut
        per_sett = []
        for n_, (V, F, _, objekt, nivaa) in enumerate(deler):
            zt = V[F][:, :, 2]
            start = np.flatnonzero(np.r_[True, objekt[1:] != objekt[:-1]])
            omin = np.minimum.reduceat(zt.min(1), start)
            omax = np.maximum.reduceat(zt.max(1), start)
            ref = np.array([nivaa_m[g] - base[2] if g in nivaa_m else omin[j]
                            for j, g in enumerate(guider_i[n_])])
            per_sett.append((start, omin - ref, omax - ref, ref, nivaa[start]))
            for j in range(len(start)):
                rmin, rmax = omin[j] - ref[j], omax[j] - ref[j]
                side = "over" if rmin > brudd else "under" if rmax < -brudd else None
                if side:
                    b_ = baandinfo.setdefault((int(nivaa[start][j]), side), [np.inf, -np.inf])
                    b_[0], b_[1] = min(b_[0], rmin), max(b_[1], rmax)
        for n_, (start, rmin, rmax, ref, rk) in enumerate(per_sett):
            V, F, _, objekt, nivaa = deler[n_]
            skyv = np.zeros(len(start))
            brk = np.zeros(len(start), bool)
            for j in range(len(start)):
                if rmin[j] > brudd:
                    skyv[j], brk[j] = -(baandinfo[(int(rk[j]), "over")][0] - brudd), True
                elif rmax[j] < -brudd:
                    skyv[j], brk[j] = -brudd - baandinfo[(int(rk[j]), "under")][1], True
            dz = (skyv - ref)[objekt]
            adj = np.zeros(len(V))
            adj[F.ravel()] = np.repeat(dz, 3)
            deler[n_][0] = V + np.stack([np.zeros(len(V)), np.zeros(len(V)), adj], 1)
            brutt[n_] = brk[objekt]
    if rang is not None:
        # each rank's band IN THE PICTURE (screen height, 2-98 % of its vertices, walls and plan depth
        # included), then each rank lifted so its band clears the band of the rank below by a margin:
        # the storeys come apart in the drawing, not only in z. A lift of dz raises a band by dz·cos(el).
        rangene = sorted({int(x) for *_, nivaa in deler for x in np.unique(nivaa)})
        baand = {}
        for k in rangene:
            y = np.concatenate([(V[F[nivaa == k][::max(1, int((nivaa == k).sum()) // 200000)]].reshape(-1, 3) @ u)
                                for V, F, _, _, nivaa in deler if (nivaa == k).any()])
            baand[k] = (float(np.percentile(y, 2)), float(np.percentile(y, 98)))
        cos_e = float(u[2])
        margin = 0.04 * max(b - a for a, b in baand.values())
        loft_rang = np.zeros(max(rangene) + 1)
        topp = None
        for k in rangene:
            a, b = baand[k]
            loft_rang[k] = 0.0 if topp is None else max(0.0, (topp + margin - a) / cos_e)
            topp = b + loft_rang[k] * cos_e
        for del_ in deler:
            V, F, _, _, nivaa = del_
            loft = np.zeros(len(V))
            loft[F.ravel()] = np.repeat(loft_rang[nivaa], 3)
            del_[0] = V + np.stack([np.zeros(len(V)), np.zeros(len(V)), loft], 1)
    # the view's frame: the objects' projected centres, the outer 1 % on each side left out, so a few
    # long site lines or a stray element do not shrink the building to a dot (they run off the edge)
    sentre, sentre_rang = [], []
    for V, F, _, objekt, nivaa in deler:
        P = V @ np.stack([r, u], 1)
        c = P[F].mean(1)
        n = np.bincount(objekt, minlength=objekt.max() + 1).astype(float)
        sentre.append(np.stack([np.bincount(objekt, c[:, 0]), np.bincount(objekt, c[:, 1])], 1)[n > 0] / n[n > 0, None])
        if nivaa is not None:
            for k in np.unique(nivaa):
                sentre_rang.append(np.percentile(c[nivaa == k], 10, 0))
                sentre_rang.append(np.percentile(c[nivaa == k], 90, 0))
    S = np.concatenate(sentre)
    lo, hi = kjerne(S)
    # the storey stack keeps every storey's core in frame, however few objects it holds
    if sentre_rang:
        R_ = np.stack(sentre_rang)
        lo, hi = np.minimum(lo, R_.min(0)), np.maximum(hi, R_.max(0))
    pad = (hi - lo) * (0.12 if rang is not None else 0.04) + 1.0
    lo, hi = lo - pad, hi + pad
    if ramme is not None:
        # frames are in world view coordinates (see `ramme`): shift them into this picture's base
        av = base @ np.stack([r, u], 1)
        lo, hi = np.asarray(ramme[0], float) - av, np.asarray(ramme[1], float) - av
    B, H = bredde * OVERSAMPLE, hoyde * OVERSAMPLE
    skala = min(B / (hi[0] - lo[0]), H / (hi[1] - lo[1]))
    sx = (B - skala * (hi[0] - lo[0])) / 2 - skala * lo[0]
    sy = (H - skala * (hi[1] - lo[1])) / 2 - skala * lo[1]
    dybde = np.full(B * H, -np.inf, np.float32)
    bilde = np.zeros((B * H, 3), np.float32)
    rng = np.random.default_rng(7)
    for V, F, rgb, _, _ in deler:
        px = (V @ r * skala + sx).astype(np.float32)
        py = (H - (V @ u * skala + sy)).astype(np.float32)
        z = (V @ d).astype(np.float32)
        for a in range(0, len(F), 400000):
            f = F[a:a + 400000]
            x0, x1, x2 = px[f[:, 0]], px[f[:, 1]], px[f[:, 2]]
            y0, y1, y2 = py[f[:, 0]], py[f[:, 1]], py[f[:, 2]]
            areal = 0.5 * np.abs((x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0))
            n = np.cross(V[f[:, 1]] - V[f[:, 0]], V[f[:, 2]] - V[f[:, 0]])
            ln = np.linalg.norm(n, axis=1)
            ok = ln > 0
            skygge = np.where(ok, 0.5 + 0.5 * np.abs((n @ lys) / np.where(ok, ln, 1)), 0.75).astype(np.float32)
            farge = rgb[a:a + 400000] * skygge[:, None]
            k = np.clip(np.floor(areal * TETTHET), 0, 2_000_000).astype(np.int64)
            # a few million samples at a time, whatever the triangles' sizes
            cs = np.cumsum(k)
            start = 0
            while start < len(f):
                foran = int(cs[start - 1]) if start else 0
                slutt = max(start + 1, int(np.searchsorted(cs, foran + 4_000_000, side="right")))
                _samle(slice(start, slutt), k, (x0, x1, x2), (y0, y1, y2), z, f, farge, rng, B, H, dybde, bilde)
                start = slutt
    _tett(dybde.reshape(H, B), bilde.reshape(H, B, 3))
    alfa = np.isfinite(dybde).astype(np.float32) * 255
    rgba = np.concatenate([bilde.reshape(H, B, 3), alfa.reshape(H, B, 1)], 2).clip(0, 255).astype(np.uint8)
    stort = Image.fromarray(rgba, "RGBA")
    ut = Image.new("RGBA", (B, H), bakgrunn)
    ut.alpha_composite(stort)
    ut = ut.resize((bredde, hoyde), Image.LANCZOS)
    if rang is None:
        return ut
    ankre: dict[int, tuple[float, float]] = {}
    for n in sorted({int(x) for *_, nivaa in deler for x in np.unique(nivaa)}):
        xs, ys = [], []
        # the plate's own content where it has any; a rank of broken objects alone anchors on them
        egen = any(((nivaa == n) & ~brutt[i]).any() for i, (*_, nivaa) in enumerate(deler)
                   if brutt[i] is not None)
        for i, (V, F, _, _, nivaa) in enumerate(deler):
            valg = nivaa == n
            if egen and brutt[i] is not None:
                valg = valg & ~brutt[i]
            f = F[valg]
            if not len(f):
                continue
            c = V[f[::max(1, len(f) // 100000)]].mean(1)
            xs.append(c @ r * skala + sx)
            ys.append(H - (c @ u * skala + sy))
        x, y = np.concatenate(xs), np.concatenate(ys)
        ankre[n] = (float(np.percentile(x, 98)) / OVERSAMPLE, float(np.median(y)) / OVERSAMPLE)
    if nivaa_m is None:
        return ut, ankre
    # a break mark per cut band: between the plate and the band, at the band's plan centre
    merker = []
    for (n, side), (fra, til) in sorted(baandinfo.items()):
        punkt = []
        for i, (V, F, _, _, nivaa) in enumerate(deler):
            valg = (nivaa == n) & brutt[i]
            if valg.any():
                punkt.append(V[F[valg][::max(1, int(valg.sum()) // 50000)]].reshape(-1, 3))
        P = np.concatenate(punkt)
        c = P.mean(0)
        c[2] = (P[:, 2].min() - 0.5 * brudd) if side == "over" else (P[:, 2].max() + 0.5 * brudd)
        x = (c @ r * skala + sx) / OVERSAMPLE
        y = (H - (c @ u * skala + sy)) / OVERSAMPLE
        merker.append([n, float(x), float(y), side, float(fra), float(til)])
    return ut, {"ankre": ankre, "brudd": merker}


def hex_rgb(h: str) -> tuple[int, int, int]:
    return int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)


def _samle(sl, k, xs, ys, z, f, farge, rng, B, H, dybde, bilde) -> None:
    """Sample the triangles `sl` of a chunk (their corners, centroid and k uniform points each) into
    the z-buffer: the nearest sample per pixel wins."""
    x0, x1, x2 = (x[sl] for x in xs)
    y0, y1, y2 = (y[sl] for y in ys)
    f, farge, k = f[sl], farge[sl], k[sl]
    n = len(f)
    # every triangle its centroid, one wider than a couple of pixels also its corners, and k
    # uniform points inside
    t = np.repeat(np.arange(n), k)
    s1, s2 = rng.random(len(t), np.float32), rng.random(len(t), np.float32)
    q = np.sqrt(s1)
    stor = np.flatnonzero(k >= 3)
    m = len(stor)
    en, null, tredel = np.ones(m, np.float32), np.zeros(m, np.float32), np.full(n, 1 / 3, np.float32)
    w0 = np.concatenate([1 - q, tredel, en, null, null])
    w1 = np.concatenate([q * (1 - s2), tredel, null, en, null])
    w2 = np.concatenate([q * s2, tredel, null, null, en])
    t = np.concatenate([t, np.arange(n)] + [stor] * 3)
    sx = w0 * x0[t] + w1 * x1[t] + w2 * x2[t]
    sy = w0 * y0[t] + w1 * y1[t] + w2 * y2[t]
    sz = w0 * z[f[t, 0]] + w1 * z[f[t, 1]] + w2 * z[f[t, 2]]
    ix, iy = sx.astype(np.int64), sy.astype(np.int64)
    inne = (ix >= 0) & (ix < B) & (iy >= 0) & (iy < H)
    pix = iy[inne] * B + ix[inne]
    sz, t = sz[inne].astype(np.float32), t[inne]
    naer = sz > dybde[pix]
    pix, sz, t = pix[naer], sz[naer], t[naer]
    if not len(pix):
        return
    # the nearest sample per pixel: one sort on pixel, then depth (quantised into the low 31 bits)
    lo, hi = float(sz.min()), float(sz.max())
    dq = ((sz - lo) / ((hi - lo) or 1.0) * (2**31 - 1)).astype(np.int64)
    o = np.argsort((pix << 31) | dq, kind="stable")
    pix, sz, t = pix[o], sz[o], t[o]
    siste = np.ones(len(pix), bool)
    siste[:-1] = pix[1:] != pix[:-1]
    pix, sz, t = pix[siste], sz[siste], t[siste]
    dybde[pix] = sz
    bilde[pix] = farge[t]


def _tett(dybde, bilde, toleranse: float = 0.25, runder: int = 2) -> None:
    """Close the sampling's pinholes in place: a pixel no sample of the nearest surface reached
    shows what lies behind it (or nothing). Where all four neighbours are nearer than the pixel by
    more than `toleranse` metres, it takes their mean colour and their nearest depth."""
    for _ in range(runder):
        nb = [np.roll(dybde, 1, 0), np.roll(dybde, -1, 0), np.roll(dybde, 1, 1), np.roll(dybde, -1, 1)]
        laveste = np.minimum.reduce(nb)
        hull = np.isfinite(laveste) & (dybde < laveste - toleranse)
        hull[0, :] = hull[-1, :] = hull[:, 0] = hull[:, -1] = False
        if not hull.any():
            return
        farge = sum(np.roll(bilde, sk, ax)[hull] for sk, ax in ((1, 0), (-1, 0), (1, 1), (-1, 1))) / 4
        dybde[hull] = np.maximum.reduce(nb)[hull]
        bilde[hull] = farge


def ramme(sett: list[tuple[dict, dict]], blikk: float | None = None) -> tuple[list[float], list[float]]:
    """The frame a picture of these (meshes, colour per GlobalId) sets takes in the view: the core
    of the objects' projected centres (KJERNE), padded as `tegn` pads. For several pictures at
    one scale (the per-storey panels): frame them all once, draw each with it."""
    r, u, _, _ = _akser(blikk)
    base = sett[0][0]["origo"]
    S = []
    for mk, farge in sett:
        guid = mk["guid"]
        idx = np.array([i for i, g in enumerate(guid) if str(g) in farge], np.int64)
        if not len(idx):
            continue
        V = mk["V"].astype(np.float64) + (mk["origo"] - base)
        P = V @ np.stack([r, u], 1)
        for i in idx:
            f = mk["F"][mk["tri_fra"][i]:mk["tri_fra"][i + 1]]
            S.append(P[f[::max(1, len(f) // 64)]].reshape(-1, 2).mean(0))
    S = np.array(S)
    lo, hi = kjerne(S)
    pad = (hi - lo) * 0.04 + 1.0
    av = base @ np.stack([r, u], 1)   # in world view coordinates, so any set of models can use it
    return (lo - pad + av).tolist(), (hi + pad + av).tolist()


def senter_z(mk: dict) -> dict[str, float]:
    """Each mesh's centre height in world metres, by GlobalId."""
    ut = {}
    Vz = mk["V"][:, 2].astype(np.float64) + float(mk["origo"][2])
    for i, g in enumerate(mk["guid"]):
        f = mk["F"][mk["tri_fra"][i]:mk["tri_fra"][i + 1]]
        if len(f):
            ut[str(g)] = float(Vz[f[::max(1, len(f) // 64)]].mean())
    return ut


def utenfor(sett: list[tuple[dict, dict]], ramme_, blikk: float | None = None) -> list[str]:
    """The GlobalIds whose projected centre falls outside a frame (for the report)."""
    r, u, _, _ = _akser(blikk)
    base = sett[0][0]["origo"]
    av = base @ np.stack([r, u], 1)
    lo, hi = np.asarray(ramme_[0]) - av, np.asarray(ramme_[1]) - av
    ut = []
    for mk, farge in sett:
        V = mk["V"].astype(np.float64) + (mk["origo"] - base)
        P = V @ np.stack([r, u], 1)
        for i, g in enumerate(mk["guid"]):
            if str(g) not in farge:
                continue
            f = mk["F"][mk["tri_fra"][i]:mk["tri_fra"][i + 1]]
            if not len(f):
                continue
            c = P[f[::max(1, len(f) // 64)]].reshape(-1, 2).mean(0)
            if (c < lo).any() or (c > hi).any():
                ut.append(str(g))
    return ut


def hoyder(mk: dict) -> dict[str, tuple[float, float]]:
    """Each mesh's bottom and top in world metres, by GlobalId."""
    ut = {}
    Vz = mk["V"][:, 2].astype(np.float64) + float(mk["origo"][2])
    for i, g in enumerate(mk["guid"]):
        f = mk["F"][mk["tri_fra"][i]:mk["tri_fra"][i + 1]]
        if len(f):
            z = Vz[f]
            ut[str(g)] = (float(z.min()), float(z.max()))
    return ut


def toppflate(sett: list[tuple[dict, set]], celle: float = 2.0) -> tuple[np.ndarray, np.ndarray]:
    """The top surface of a set of objects: the highest vertex per plan cell of `celle` metres, in
    world coordinates. Returns (cell keys, heights), keys sorted."""
    nokler, hoyde = [], []
    for mk, guider in sett:
        idx = [i for i, g in enumerate(mk["guid"]) if str(g) in guider]
        if not idx:
            continue
        f = np.concatenate([mk["F"][mk["tri_fra"][i]:mk["tri_fra"][i + 1]].ravel() for i in idx])
        f = np.unique(f)
        V = mk["V"][f].astype(np.float64) + mk["origo"]
        ix = np.floor(V[:, 0] / celle).astype(np.int64)
        iy = np.floor(V[:, 1] / celle).astype(np.int64)
        nokler.append(ix * 10_000_000 + iy)
        hoyde.append(V[:, 2])
    if not nokler:
        return np.zeros(0, np.int64), np.zeros(0)
    k, h = np.concatenate(nokler), np.concatenate(hoyde)
    unike, inv = np.unique(k, return_inverse=True)
    topp = np.full(len(unike), -np.inf)
    np.maximum.at(topp, inv, h)
    return unike, topp


def ramme_full(sett: list[tuple[dict, dict]], blikk: float | None = None) -> tuple[list[float], list[float]]:
    """The frame that holds everything drawn, outliers included: every vertex's extent in the view,
    padded 3 %. The bounding-box inset draws in it."""
    r, u, _, _ = _akser(blikk)
    base = sett[0][0]["origo"]
    lo, hi = np.full(2, np.inf), np.full(2, -np.inf)
    for mk, farge in sett:
        idx = [i for i, g in enumerate(mk["guid"]) if str(g) in farge]
        if not idx:
            continue
        f = np.unique(np.concatenate([mk["F"][mk["tri_fra"][i]:mk["tri_fra"][i + 1]].ravel() for i in idx]))
        P = (mk["V"][f].astype(np.float64) + (mk["origo"] - base)) @ np.stack([r, u], 1)
        lo, hi = np.minimum(lo, P.min(0)), np.maximum(hi, P.max(0))
    pad = (hi - lo) * 0.03 + 0.5
    av = base @ np.stack([r, u], 1)   # in world view coordinates, so any set of models can use it
    return (lo - pad + av).tolist(), (hi + pad + av).tolist()


def _kart(ramme_, B: int, H: int):
    """How `tegn` maps view coordinates into a B × H px picture drawn in `ramme_`."""
    lo, hi = np.asarray(ramme_[0], float), np.asarray(ramme_[1], float)
    skala = min(B / (hi[0] - lo[0]), H / (hi[1] - lo[1]))
    sx = (B - skala * (hi[0] - lo[0])) / 2 - skala * lo[0]
    sy = (H - skala * (hi[1] - lo[1])) / 2 - skala * lo[1]
    return lambda x, y: (x * skala + sx, H - (y * skala + sy))


def innfelt(sett, bredde: int, blikk, full, rekt, bakgrunn, strek, kant):
    """The bounding-box window: everything drawn in the full frame at the same angle, light, with a
    thin rectangle round the area the main picture shows (`rekt`). Sized `bredde` px wide, its
    height from the full frame's proportions."""
    from PIL import ImageDraw
    w = full[1][0] - full[0][0]
    h = full[1][1] - full[0][1]
    hoyde = max(8, int(round(bredde * h / w)))
    bilde = tegn(sett, bredde, hoyde, bakgrunn, blikk=blikk, ramme=full)
    if bilde is None:
        return None
    kart = _kart(full, bredde, hoyde)
    x0, y1 = kart(rekt[0][0], rekt[0][1])
    x1, y0 = kart(rekt[1][0], rekt[1][1])
    t = ImageDraw.Draw(bilde)
    t.rectangle([max(0, x0), max(0, y0), min(bredde - 1, x1), min(hoyde - 1, y1)], outline=strek, width=2)
    t.rectangle([0, 0, bredde - 1, hoyde - 1], outline=kant, width=1)
    return bilde


def legg_inn(bilde, vindu, bakgrunn, marg: int):
    """Paste the window into the corner of the picture where it covers the least drawn content."""
    a = np.asarray(bilde.convert("RGB")).astype(int)
    innhold = (np.abs(a - np.array(bakgrunn[:3])).max(2) > 12)
    H, B = innhold.shape
    w, h = vindu.size
    hjorner = {"ov": (marg, marg), "oh": (B - w - marg, marg), "nv": (marg, H - h - marg), "nh": (B - w - marg, H - h - marg)}
    beste = min(hjorner.values(), key=lambda p: innhold[max(0, p[1]):p[1] + h, max(0, p[0]):p[0] + w].mean())
    bilde.paste(vindu, beste)
    return bilde
