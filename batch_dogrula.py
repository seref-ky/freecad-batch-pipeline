# -*- coding: utf-8 -*-
"""Deterministic STEP QA verifier for the PF flange family - headless FreeCAD.

    freecadcmd batch_dogrula.py

Re-imports EVERY exported STEP file from disk (not the in-memory solids) and checks against variants.csv:
  1. isNull() == False, isValid() == True, exactly 1 solid
  2. bounding box X/Y/Z within +-0.05 mm of the spec (exact B-Rep extents)
  3. volume vs. closed-form analytic volume (cylinder sums - bore - bolt holes + exact fillet ring - exact chamfer rings)
     and steel mass (kg) from rho
  4. spatial isInside() probes: every bolt hole open (False) at 3 heights, flange ring between holes solid (True),
     bore open, hub wall solid, raised face present / absent outside it, fillet corner filled, bore chamfer removed
A negative control re-runs the checks for one STEP against a deliberately wrong spec and must FAIL.
Outputs: cikti/batch_qa_report.json, cikti/batch_qa_summary.csv
"""
import csv
import json
import math
import os
import time

import FreeCAD
import Part
from FreeCAD import Vector as V

HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
OUT = os.path.join(HERE, "cikti")
BBOX_TOL = 0.05        # mm
VOL_TOL_PCT = 0.02     # % relative, STEP vs analytic
NUM = ("od", "hub_od", "stub_od", "stub_len", "bore_id", "flange_t", "total_h", "rf_od", "rf_h", "bcd",
       "bolt_d", "bore_chamfer", "fillet_r", "rho_g_cm3")
PI = math.pi


def read_variants(path):
    rows = []
    with open(path, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            p = {"code": r["code"].strip(), "bolt_n": int(r["bolt_n"])}
            for k in NUM:
                p[k] = float(r[k])
            rows.append(p)
    return rows


def analytic_volume(p):
    """Closed-form volume in mm3 (no CAD kernel involved)."""
    t, H, rf_h = p["flange_t"], p["total_h"], p["rf_h"]
    hub_len = H - rf_h - t - p["stub_len"]
    cyl = lambda d, h: PI / 4.0 * d * d * h
    v_cyl = cyl(p["rf_od"], rf_h) + cyl(p["od"], t) + cyl(p["hub_od"], hub_len) + cyl(p["stub_od"], p["stub_len"])
    v_bore = cyl(p["bore_id"], H)
    v_holes = p["bolt_n"] * cyl(p["bolt_d"], t)
    # fillet ring (concave quarter-round between hub wall and flange top): Pappus on the cross-section
    r, Rh = p["fillet_r"], p["hub_od"] / 2.0
    area = r * r * (1.0 - PI / 4.0)
    cen = (r * r * (Rh + r / 2.0) - PI * r * r / 4.0 * (Rh + r - 4.0 * r / (3.0 * PI))) / area
    v_fillet = 2.0 * PI * cen * area
    # 45-degree bore chamfers at both bore ends: triangle c^2/2, centroid rho = Rb + c/3
    c, Rb = p["bore_chamfer"], p["bore_id"] / 2.0
    v_cham = 2.0 * (2.0 * PI * (Rb + c / 3.0) * c * c / 2.0)
    parts = dict(cylinders=v_cyl, bore=-v_bore, bolt_holes=-v_holes, fillet=v_fillet, chamfers=-v_cham)
    return v_cyl - v_bore - v_holes + v_fillet - v_cham, parts


def tight_bbox(s):
    try:
        return s.optimalBoundingBox(True, False)
    except Exception:
        return s.BoundBox


def inside(s, x, y, z):
    return bool(s.isInside(V(x, y, z), 1e-6, True))


def qa(p, shape):
    """Run all checks of one variant. Returns (checks, metrics). checks: list of (name, ok, detail)."""
    ch = []

    def add(name, ok, detail=""):
        ch.append({"name": name, "ok": bool(ok), "detail": detail})

    add("isNull == False", not shape.isNull())
    add("isValid == True", shape.isValid())
    add("exactly 1 solid", len(shape.Solids) == 1, "solids=%d shells=%d" % (len(shape.Solids), len(shape.Shells)))
    bb = tight_bbox(shape)
    exp = dict(XMin=-p["od"] / 2, XMax=p["od"] / 2, YMin=-p["od"] / 2, YMax=p["od"] / 2, ZMin=0.0, ZMax=p["total_h"])
    dev = {k: round(getattr(bb, k) - v, 5) for k, v in exp.items()}
    mdev = max(abs(d) for d in dev.values())
    add("bbox X/Y/Z within +-%.2f mm" % BBOX_TOL, mdev <= BBOX_TOL, "max |dev| = %.5f mm" % mdev)
    v_an, parts = analytic_volume(p)
    v_step = shape.Volume
    dpct = (v_step - v_an) / v_an * 100.0
    add("volume vs analytic within %.2f %%" % VOL_TOL_PCT, abs(dpct) <= VOL_TOL_PCT, "delta = %+.5f %%" % dpct)
    mass_step = v_step / 1000.0 * p["rho_g_cm3"] / 1000.0
    mass_an = v_an / 1000.0 * p["rho_g_cm3"] / 1000.0

    t, rf_h = p["flange_t"], p["rf_h"]
    n, R = p["bolt_n"], p["bcd"] / 2.0
    z_levels = (rf_h + 1.0, rf_h + t / 2.0, rf_h + t - 1.0)
    holes_ok = holes_n = 0
    for k in range(n):
        a = math.radians(360.0 * k / n + 180.0 / n)
        for z in z_levels:
            holes_n += 1
            holes_ok += (not inside(shape, R * math.cos(a), R * math.sin(a), z))
    add("every bolt hole open (isInside False) x %d heights = %d probes" % (len(z_levels), holes_n), holes_ok == holes_n,
        "%d/%d open" % (holes_ok, holes_n))
    ring_ok = ring_n = 0
    for k in range(n):
        a = math.radians(360.0 * k / n)          # midway between neighbouring holes
        ring_n += 1
        ring_ok += inside(shape, R * math.cos(a), R * math.sin(a), rf_h + t / 2.0)
    add("flange ring solid between holes (isInside True) = %d probes" % ring_n, ring_ok == ring_n, "%d/%d solid" % (ring_ok, ring_n))

    zm = rf_h + t / 2.0
    Rb, Rh = p["bore_id"] / 2.0, p["hub_od"] / 2.0
    hub_len = p["total_h"] - rf_h - t - p["stub_len"]
    r_f, c = p["fillet_r"], p["bore_chamfer"]
    feat = [
        ("bore axis open", not inside(shape, 0, 0, zm)),
        ("hub wall solid", inside(shape, (Rb + Rh) / 2.0, 0, rf_h + t + hub_len / 2.0)),
        ("stub wall solid", inside(shape, (Rb + p["stub_od"] / 2.0) / 2.0, 0, p["total_h"] - p["stub_len"] / 2.0)),
        ("raised face solid inside RF OD", inside(shape, p["rf_od"] / 2.0 - 1.0, 0, rf_h / 2.0)),
        ("no material outside RF OD at RF height", not inside(shape, p["rf_od"] / 2.0 + 2.0, 0, rf_h / 2.0)),
        ("fillet corner filled", inside(shape, Rh + 0.1 * r_f, 0, rf_h + t + 0.1 * r_f)),
        ("hub outside fillet open", not inside(shape, Rh + r_f + 1.0, 0, rf_h + t + 1.0)),
        ("bore chamfer removed at sealing face", not inside(shape, Rb + 0.1 * c, 0, 0.1 * c)),
        ("bore chamfer removed at weld end", not inside(shape, Rb + 0.1 * c, 0, p["total_h"] - 0.1 * c)),
    ]
    feat_ok = sum(1 for _, ok in feat if ok)
    add("feature probes (bore, hub, stub, RF, fillet, chamfers) = %d" % len(feat), feat_ok == len(feat),
        "; ".join("%s=%s" % (nm, "ok" if ok else "FAIL") for nm, ok in feat))
    m = dict(solids=len(shape.Solids), isValid=bool(shape.isValid()), isNull=bool(shape.isNull()),
             bbox_dev_mm=dev, bbox_max_dev_mm=round(mdev, 5),
             bbox_size_mm=[round(bb.XLength, 4), round(bb.YLength, 4), round(bb.ZLength, 4)],
             volume_step_mm3=round(v_step, 3), volume_analytic_mm3=round(v_an, 3), volume_delta_pct=round(dpct, 12), volume_delta_mm3=round(v_step - v_an, 9),
             volume_parts_mm3={k: round(v, 3) for k, v in parts.items()},
             mass_step_kg=round(mass_step, 4), mass_analytic_kg=round(mass_an, 4),
             faces=len(shape.Faces), edges=len(shape.Edges),
             hole_probes=[holes_ok, holes_n], ring_probes=[ring_ok, ring_n], feature_probes=[feat_ok, len(feat)])
    return ch, m


def main():
    rows = read_variants(os.path.join(HERE, "variants.csv"))
    gen = {}
    lp = os.path.join(OUT, "batch_uret_log.json")
    if os.path.exists(lp):
        gen = {v["code"]: v for v in json.load(open(lp, encoding="utf-8"))["variants"]}
    t_all = time.perf_counter()
    report = {"freecad": ".".join(FreeCAD.Version()[:3]), "bbox_tol_mm": BBOX_TOL, "volume_tol_pct": VOL_TOL_PCT, "variants": []}
    shapes = {}
    for p in rows:
        t0 = time.perf_counter()
        step = os.path.join(OUT, "step", p["code"] + ".step")
        shape = Part.read(step)                      # re-import from disk
        shapes[p["code"]] = shape
        ch, m = qa(p, shape)
        qa_s = time.perf_counter() - t0
        npass = sum(1 for c in ch if c["ok"])
        rec = dict(code=p["code"], step_file=os.path.relpath(step, HERE).replace("\\", "/"), spec={k: p[k] for k in p if k != "code"},
                   checks=ch, checks_passed=npass, checks_total=len(ch), status="PASS" if npass == len(ch) else "FAIL",
                   qa_s=round(qa_s, 4), gen_s=gen.get(p["code"], {}).get("total_s"), **m)
        report["variants"].append(rec)
        print("%-6s %s  %d/%d checks  dV=%+.2e %%  mass=%.3f kg  holes %d/%d  ring %d/%d  feat %d/%d" % (
            p["code"], rec["status"], npass, len(ch), m["volume_delta_pct"], m["mass_step_kg"],
            m["hole_probes"][0], m["hole_probes"][1], m["ring_probes"][0], m["ring_probes"][1], m["feature_probes"][0], m["feature_probes"][1]))

    # negative control: wrong spec (BCD +24 mm, OD +0.2 mm) on a real STEP -> must FAIL
    ctrl = next(p for p in rows if p["code"] == "PF-50")
    bad = dict(ctrl, bcd=ctrl["bcd"] + 24.0, od=ctrl["od"] + 0.2)
    ch, _ = qa(bad, shapes[ctrl["code"]])
    failed = [c["name"] for c in ch if not c["ok"]]
    report["negative_control"] = dict(code=ctrl["code"], wrong_spec="bcd +24.0 mm, od +0.2 mm", checks_total=len(ch),
                                      checks_flagged_fail=len(failed), flagged=failed, detected=len(failed) > 0)
    print("negative control (%s, wrong spec): %d/%d checks flagged FAIL -> %s" % (ctrl["code"], len(failed), len(ch), "detected" if failed else "NOT DETECTED"))

    report["n_variants"] = len(rows)
    report["n_pass"] = sum(1 for v in report["variants"] if v["status"] == "PASS")
    report["checks_passed_total"] = sum(v["checks_passed"] for v in report["variants"])
    report["checks_total"] = sum(v["checks_total"] for v in report["variants"])
    report["hole_probes_passed"] = sum(v["hole_probes"][0] for v in report["variants"])
    report["hole_probes_total"] = sum(v["hole_probes"][1] for v in report["variants"])
    report["ring_probes_passed"] = sum(v["ring_probes"][0] for v in report["variants"])
    report["ring_probes_total"] = sum(v["ring_probes"][1] for v in report["variants"])
    report["qa_wall_s"] = round(time.perf_counter() - t_all, 4)
    with open(os.path.join(OUT, "batch_qa_report.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)
    cols = ["code", "status", "checks_passed", "checks_total", "solids", "bbox_max_dev_mm", "volume_step_mm3", "volume_analytic_mm3",
            "volume_delta_pct", "volume_delta_mm3", "mass_step_kg", "hole_probes_ok", "hole_probes_total", "ring_probes_ok", "ring_probes_total",
            "feature_probes_ok", "feature_probes_total", "gen_s", "qa_s"]
    with open(os.path.join(OUT, "batch_qa_summary.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for v in report["variants"]:
            w.writerow([v["code"], v["status"], v["checks_passed"], v["checks_total"], v["solids"], v["bbox_max_dev_mm"], v["volume_step_mm3"],
                        v["volume_analytic_mm3"], v["volume_delta_pct"], v["volume_delta_mm3"], v["mass_step_kg"], v["hole_probes"][0], v["hole_probes"][1],
                        v["ring_probes"][0], v["ring_probes"][1], v["feature_probes"][0], v["feature_probes"][1], v["gen_s"], v["qa_s"]])
    print("QA done: %d/%d variants PASS, %d/%d checks, wall %.3f s" % (report["n_pass"], len(rows), report["checks_passed_total"],
                                                                      report["checks_total"], report["qa_wall_s"]))
    if report["n_pass"] != len(rows):
        raise SystemExit(1)


main()
