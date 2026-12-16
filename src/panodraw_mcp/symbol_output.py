"""Common symbol plotting and independent DXF block readback."""

from __future__ import annotations

import hashlib
import json
from collections import Counter

from .symbols import Arc, Circle, Line

SYMBOL_LAYER = "PD_SYMBOLS"
MECHANICAL = "PD_MECHANICAL"
SYMBOL_APP = "PANODRAW_SYMBOL"


def _weight(part):
    return 13 if part.pen == "mechanical" else 25


def _key(part):
    if isinstance(part, Line):
        geometry = part.a, part.b
    elif isinstance(part, Circle):
        geometry = part.center, part.radius
    elif isinstance(part, Arc):
        geometry = part.center, part.radius, part.start, (part.start + part.sweep) % 360
    else:
        geometry = part.points, part.closed
    return (
        part.kind.upper() if part.kind != "polyline" else "LWPOLYLINE",
        geometry,
        (
            _weight(part),
            MECHANICAL if part.pen == "mechanical" else "CONTINUOUS",
        ),
    )


def _name(shape):
    raw = json.dumps(
        [part.model_dump(mode="json") for part in shape.parts],
        sort_keys=True,
        separators=(",", ":"),
    )
    return "PD_" + hashlib.sha256(raw.encode()).hexdigest()


def draw_shapes(pdf, shapes, mm):
    for shape in shapes:
        pdf.saveState()
        pdf.translate(*(value * mm for value in shape.origin))
        pdf.rotate(shape.rotation)
        pdf.scale(shape.scale, shape.scale)
        pdf.setLineCap(1)
        pdf.setLineJoin(1)
        for part in shape.parts:
            pdf.setLineWidth(_weight(part) * mm / (100 * shape.scale))
            if part.pen == "mechanical":
                pdf.setDash([1.5 * mm / shape.scale, 1 * mm / shape.scale])
            else:
                pdf.setDash()
            if isinstance(part, Line):
                pdf.line(*(v * mm for xy in (part.a, part.b) for v in xy))
            elif isinstance(part, Circle):
                pdf.circle(*(v * mm for v in (*part.center, part.radius)), stroke=1)
            elif isinstance(part, Arc):
                x, y = part.center
                radius = part.radius
                pdf.arc(
                    (x - radius) * mm,
                    (y - radius) * mm,
                    (x + radius) * mm,
                    (y + radius) * mm,
                    part.start,
                    part.sweep,
                )
            else:
                path = pdf.beginPath()
                x, y = part.points[0]
                path.moveTo(x * mm, y * mm)
                for x, y in part.points[1:]:
                    path.lineTo(x * mm, y * mm)
                if part.closed:
                    path.close()
                pdf.drawPath(path)
        pdf.restoreState()


def write_shapes(doc, msp, shapes):
    doc.appids.new(SYMBOL_APP)
    doc.linetypes.new(
        MECHANICAL,
        dxfattribs={"description": "Mechanical coupling", "pattern": [2.5, 1.5, -1]},
    )
    for shape in shapes:
        name = _name(shape)
        if name not in doc.blocks:
            block = doc.blocks.new(name)
            for part in shape.parts:
                _, points, (weight, linetype) = _key(part)
                attrs = {"layer": "0", "lineweight": weight, "linetype": linetype}
                if isinstance(part, Line):
                    block.add_line(*points, dxfattribs=attrs)
                elif isinstance(part, Circle):
                    block.add_circle(*points, dxfattribs=attrs)
                elif isinstance(part, Arc):
                    block.add_arc(*points, dxfattribs=attrs)
                else:
                    vertices, closed = points
                    block.add_lwpolyline(vertices, close=closed, dxfattribs=attrs)
        ref = msp.add_blockref(
            name,
            shape.origin,
            dxfattribs={
                "layer": SYMBOL_LAYER,
                "xscale": shape.scale,
                "yscale": shape.scale,
                "zscale": shape.scale,
                "rotation": shape.rotation,
            },
        )
        ref.set_xdata(
            SYMBOL_APP, [(1000, v) for v in (shape.symbol, shape.identity, shape.role)]
        )


def visible(doc, e):
    layer = doc.layers.get(e.dxf.layer)
    return not (
        layer.is_off()
        or layer.is_frozen()
        or not layer.dxf.get("plot", 1)
        or e.dxf.get("invisible", 0)
        or e.transparency > 0.75
        or layer.transparency > 0.75
    )


def _xyz(value):
    return round(value.x, 7), round(value.y, 7), round(value.z, 7)


def _actual_primitive(doc, e):
    if e.dxf.layer != "0" or not _symbol_style(doc, e):
        raise ValueError("DXF_SYMBOL_BLOCK_HIDDEN")
    if e.dxf.hasattr("extrusion") and _xyz(e.dxf.extrusion) != (0, 0, 1):
        raise ValueError("DXF_SYMBOL_BLOCK_EXTRUSION")

    def planar(value):
        x, y, z = _xyz(value)
        if z != 0:
            raise ValueError("DXF_SYMBOL_BLOCK_NONPLANAR")
        return x, y

    kind = e.dxftype()
    if kind == "LINE":
        geometry = planar(e.dxf.start), planar(e.dxf.end)
    elif kind in {"ARC", "CIRCLE"}:
        geometry = planar(e.dxf.center), round(e.dxf.radius, 7)
        if kind == "ARC":
            geometry += (round(e.dxf.start_angle, 7), round(e.dxf.end_angle, 7))
    elif kind == "LWPOLYLINE":
        if (
            e.dxf.elevation
            or e.dxf.const_width
            or e.dxf.flags not in (0, 1)
            or any(w1 or w2 or bulge for _, _, w1, w2, bulge in e)
        ):
            raise ValueError("DXF_SYMBOL_BLOCK_POLYLINE_STYLE")
        geometry = (
            tuple((round(x, 7), round(y, 7)) for x, y in e.get_points("xy")),
            e.closed,
        )
    else:
        raise ValueError("DXF_SYMBOL_BLOCK_UNEXPECTED_ENTITY")
    return kind, geometry, (e.dxf.lineweight, e.dxf.linetype)


def _rounded(value):
    if isinstance(value, tuple):
        return tuple(_rounded(v) for v in value)
    return round(value, 7) if isinstance(value, float) else value


def _symbol_style(doc, e):
    layer = doc.layers.get(e.dxf.layer)
    return (
        visible(doc, e)
        and e.dxf.color == 256
        and not e.dxf.hasattr("true_color")
        and layer.color == 7
        and not layer.dxf.hasattr("true_color")
        and e.transparency == 0
        and layer.transparency == 0
        and e.dxf.ltscale == 1
        and (not e.dxf.hasattr("thickness") or not e.dxf.thickness)
    )


def inspect_shapes(doc, refs, shapes, filename):
    if doc.units != 4:
        raise ValueError(f"DXF_SYMBOL_UNITS_MISMATCH {filename}")
    if doc.header["$LTSCALE"] != 1:
        raise ValueError(f"DXF_MECHANICAL_LINESTYLE_MISMATCH {filename}")
    expected = Counter(
        (
            _name(s),
            (*_rounded(s.origin), 0),
            s.rotation,
            _rounded((s.scale,) * 3),
            (s.symbol, s.identity, s.role),
        )
        for s in shapes
    )
    actual = Counter()
    for ref in refs:
        if (
            ref.dxf.layer != SYMBOL_LAYER
            or not _symbol_style(doc, ref)
            or not ref.has_xdata(SYMBOL_APP)
            or _xyz(ref.dxf.extrusion) != (0, 0, 1)
            or ref.dxf.row_count != 1
            or ref.dxf.column_count != 1
            or ref.attribs
        ):
            raise ValueError(f"DXF_SYMBOL_INSERT_MISMATCH {filename}")
        actual[
            (
                ref.dxf.name,
                _xyz(ref.dxf.insert),
                round(ref.dxf.rotation, 7),
                _rounded((ref.dxf.xscale, ref.dxf.yscale, ref.dxf.zscale)),
                tuple(x.value for x in ref.get_xdata(SYMBOL_APP) if x.code == 1000),
            )
        ] += 1
    if expected != actual:
        raise ValueError(f"DXF_SYMBOL_INSERT_MISMATCH {filename}")
    if tuple(doc.linetypes.get(MECHANICAL).simplified_line_pattern()) != (1.5, 1.0):
        raise ValueError(f"DXF_MECHANICAL_LINESTYLE_MISMATCH {filename}")
    expected_blocks = {_name(s): s for s in shapes}
    for name, shape in expected_blocks.items():
        block = doc.blocks.get(name)
        if block is None or _xyz(block.block.dxf.base_point) != (0, 0, 0):
            raise ValueError(f"DXF_SYMBOL_BLOCK_MISMATCH {filename}")
        if Counter(_actual_primitive(doc, e) for e in block) != Counter(
            _rounded(_key(part)) for part in shape.parts
        ):
            raise ValueError(f"DXF_SYMBOL_BLOCK_MISMATCH {filename}")
