# -*- coding: utf-8 -*-
"""PF family batch generator - headless FreeCAD.

    freecadcmd batch_uret.py

Reads variants.csv (one row per flange variant) and builds a parametric B-Rep solid for each row:
raised face, flange disc, hub, weld-end stub, fillet at flange/hub transition, bore with end chamfers
and a radial bolt-hole array. Exports STEP, STL and FCStd and records the real wall-clock time per variant.

All dimensions in mm. Z axis = flange axis, Z = 0 at the raised-face sealing surface.
Outputs: cikti/step/<code>.step, cikti/stl/<code>.stl, cikti/fcstd/<code>.FCStd, cikti/batch_uret_log.json
"""
import csv
import json
import math
import os
import time

import FreeCAD
import Mesh
import MeshPart
import Part
from FreeCAD import Vector as V

HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
OUT = os.path.join(HERE, "cikti")
NUM = ("od", "hub_od", "stub_od", "stub_len", "bore_id", "flange_t", "total_h", "rf_od", "rf_h", "bcd",
       "bolt_d", "bore_chamfer", "fillet_r", "rho_g_cm3")


def read_variants(path):
    rows = []
    with open(path, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            p = {"code": r["code"].strip(), "bolt_n": int(r["bolt_n"])}
            for k in NUM:
                p[k] = float(r[k])
            rows.append(p)
    return rows


def check_geometry(p):
    """Reject parameter sets whose features would collide, so the analytic volume model stays valid."""
    hub_len = p["total_h"] - p["rf_h"] - p["flange_t"] - p["stub_len"]
    errs = []
    if hub_len <= p["fillet_r"]:
        errs.append("hub length %.2f <= fillet radius" % hub_len)
    if not (p["bore_id"] < p["stub_od"] < p["hub_od"] < p["od"]):
        errs.append("diameters must satisfy bore < stub < hub < OD")
    if (p["stub_od"] - p["bore_id"]) / 2.0 <= p["bore_chamfer"]:
        errs.append("stub wall <= bore chamfer")
    n = p["bolt_n"]
    if n < 1:
        errs.append("bolt count must be positive")
    elif n > 1 and p["bcd"] * math.sin(math.pi / n) <= p["bolt_d"]:
        errs.append("adjacent bolt holes touch or overlap")
    inner = p["bcd"] / 2.0 - p["bolt_d"] / 2.0
    if inner <= max(p["rf_od"] / 2.0, p["hub_od"] / 2.0 + p["fillet_r"]):
        errs.append("bolt hole overlaps raised face / hub fillet")
    if p["bcd"] / 2.0 + p["bolt_d"] / 2.0 >= p["od"] / 2.0:
        errs.append("bolt hole breaks out of flange OD")
    if errs:
        raise ValueError("%s: %s" % (p["code"], "; ".join(errs)))
    return hub_len


def circle_edge(shape, radius, z, tol=1e-6):
    for e in shape.Edges:
        c = e.Curve
        if isinstance(c, Part.Circle) and abs(c.Radius - radius) < tol and abs(c.Center.z - z) < tol:
            return e
    raise RuntimeError("circle edge R=%.3f z=%.3f not found" % (radius, z))


def build(p):
    hub_len = check_geometry(p)
    rf_h, t, H = p["rf_h"], p["flange_t"], p["total_h"]
    z_top_flange = rf_h + t
    rf = Part.makeCylinder(p["rf_od"] / 2.0, rf_h, V(0, 0, 0))
    fl = Part.makeCylinder(p["od"] / 2.0, t, V(0, 0, rf_h))
    hub = Part.makeCylinder(p["hub_od"] / 2.0, hub_len, V(0, 0, z_top_flange))
    stub = Part.makeCylinder(p["stub_od"] / 2.0, p["stub_len"], V(0, 0, H - p["stub_len"]))
    body = rf.fuse(fl).fuse(hub).fuse(stub).removeSplitter()
    # fillet at the flange / hub transition (concave edge)
    body = body.makeFillet(p["fillet_r"], [circle_edge(body, p["hub_od"] / 2.0, z_top_flange)])
    # through bore, then chamfer both bore ends
    body = body.cut(Part.makeCylinder(p["bore_id"] / 2.0, H + 2.0, V(0, 0, -1.0)))
    rb = p["bore_id"] / 2.0
    body = body.makeChamfer(p["bore_chamfer"], [circle_edge(body, rb, 0.0), circle_edge(body, rb, H)])
    # radial bolt-hole array, holes straddle the axes: angle_k = 360*k/n + 180/n
    n = p["bolt_n"]
    for k in range(n):
        a = math.radians(360.0 * k / n + 180.0 / n)
        x, y = p["bcd"] / 2.0 * math.cos(a), p["bcd"] / 2.0 * math.sin(a)
        body = body.cut(Part.makeCylinder(p["bolt_d"] / 2.0, t + 2.0, V(x, y, rf_h - 1.0)))
    return body.removeSplitter()


def export(code, shape):
    for sub in ("step", "stl", "fcstd"):
        os.makedirs(os.path.join(OUT, sub), exist_ok=True)
    step = os.path.join(OUT, "step", code + ".step")
    shape.exportStep(step)
    doc = FreeCAD.newDocument(code.replace("-", "_"))
    obj = doc.addObject("Part::Feature", code.replace("-", "_"))
    obj.Shape = shape
    obj.Label = code
    doc.recompute()
    mesh = doc.addObject("Mesh::Feature", "m")
    mesh.Mesh = MeshPart.meshFromShape(Shape=shape, LinearDeflection=0.05, AngularDeflection=math.radians(8), Relative=False)
    stl = os.path.join(OUT, "stl", code + ".stl")
    Mesh.export([mesh], stl)
    doc.removeObject("m")
    doc.recompute()
    fcstd = os.path.join(OUT, "fcstd", code + ".FCStd")
    doc.saveAs(fcstd)
    FreeCAD.closeDocument(doc.Name)
    return step, stl, fcstd


def main():
    rows = read_variants(os.path.join(HERE, "variants.csv"))
    log = {"freecad": ".".join(FreeCAD.Version()[:3]), "variants": []}
    t_all = time.perf_counter()
    for p in rows:
        t0 = time.perf_counter()
        shape = build(p)
        t1 = time.perf_counter()
        step, stl, fcstd = export(p["code"], shape)
        t2 = time.perf_counter()
        rec = {"code": p["code"], "build_s": round(t1 - t0, 4), "export_s": round(t2 - t1, 4), "total_s": round(t2 - t0, 4),
               "volume_mm3_in_memory": round(shape.Volume, 3), "valid_in_memory": bool(shape.isValid()),
               "step_bytes": os.path.getsize(step), "stl_bytes": os.path.getsize(stl), "fcstd_bytes": os.path.getsize(fcstd)}
        log["variants"].append(rec)
        print("%-6s build %.3f s  export %.3f s  total %.3f s  V=%.1f mm3" % (p["code"], rec["build_s"], rec["export_s"], rec["total_s"], shape.Volume))
    log["wall_total_s"] = round(time.perf_counter() - t_all, 4)
    log["sum_variant_s"] = round(sum(v["total_s"] for v in log["variants"]), 4)
    log["n_variants"] = len(rows)
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "batch_uret_log.json"), "w", encoding="utf-8") as fh:
        json.dump(log, fh, indent=2)
    print("batch done: %d variants, wall %.3f s" % (len(rows), log["wall_total_s"]))


main()
