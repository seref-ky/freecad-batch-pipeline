import ast
import csv
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import pytest
from hypothesis import given, settings, strategies as st

ROOT = Path(__file__).resolve().parents[1]


def pure_functions(filename):
    # Both scripts invoke main() unconditionally and import the FreeCAD kernel.
    path = ROOT / filename
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    tree.body = [node for node in tree.body
                 if (isinstance(node, ast.FunctionDef) and node.name in
                     {"read_variants", "check_geometry", "analytic_volume"})
                 or (isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
                     and node.targets[0].id in {"NUM", "PI"})]
    scope = dict(csv=csv, math=math)
    exec(compile(tree, str(path), "exec"), scope)
    return SimpleNamespace(**scope)


qa = pure_functions("batch_dogrula.py")
build = pure_functions("batch_uret.py")
base = qa.read_variants(ROOT / "variants.csv")[0]


@settings(max_examples=24, derandomize=True, deadline=None)
@given(st.integers(1, 12), st.integers(2, 6))
def test_csv_and_incremental_volume(diameter, count):
    p = dict(base, bolt_d=diameter, bolt_n=count)
    with TemporaryDirectory() as folder:
        path = Path(folder) / "variant.csv"
        with path.open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=list(reversed(p)))
            writer.writeheader()
            writer.writerow(dict(p, code="  " + p["code"] + " "))
        assert build.read_variants(path) == qa.read_variants(path) == [p]
    build.check_geometry(p)
    volume, parts = qa.analytic_volume(p)
    assert volume == pytest.approx(sum(parts.values()))
    extra = qa.analytic_volume(dict(p, bolt_n=count + 1))[0]
    assert volume - extra == pytest.approx(math.pi * (diameter / 2) ** 2 * p["flange_t"])
    # Extending just the hub adds an annular slice.
    taller = qa.analytic_volume(dict(p, total_h=p["total_h"] + 1))[0]
    assert taller - volume == pytest.approx(math.pi * (p["hub_od"]**2 - p["bore_id"]**2) / 4)


@settings(max_examples=16, derandomize=True, deadline=None)
@given(st.integers(1, 16))
def test_fillet_clearance_and_chamfer_frusta(n):
    c = n / 10
    p = dict(base, bore_chamfer=c)
    radius = p["bore_id"] / 2
    frustum = math.pi * c * (radius**2 + radius * (radius+c) + (radius+c)**2) / 3
    lost = qa.analytic_volume(dict(p, bore_chamfer=0))[0] - qa.analytic_volume(p)[0]
    assert lost == pytest.approx(2 * (frustum - math.pi * radius**2 * c))
    limit = sum(p[k] for k in ("flange_t", "stub_len", "rf_h", "fillet_r"))
    build.check_geometry(dict(p, total_h=limit + c))
    with pytest.raises(ValueError, match="hub length"):
        build.check_geometry(dict(p, total_h=limit))


@pytest.mark.parametrize("n, reason", [(0, "must be positive"), (-1, "must be positive"), (20, "touch or overlap")])
def test_invalid_bolt_pattern_is_rejected(n, reason):
    with pytest.raises(ValueError, match=reason):
        build.check_geometry(dict(base, bolt_n=n))


def test_shipped_variants_pass_geometry_check():
    for p in build.read_variants(ROOT / "variants.csv"):
        build.check_geometry(p)
