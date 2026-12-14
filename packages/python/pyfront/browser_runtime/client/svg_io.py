"""Standalone SVG XML serializer & strict bounded security sanitizer/importer."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import TYPE_CHECKING, Any
from xml.sax.saxutils import escape, quoteattr

if TYPE_CHECKING:
    from .svg import SVG, SVGNode

SVG_NS = "http://www.w3.org/2000/svg"
_DOCTYPE_RE = re.compile(r"<!\s*(DOCTYPE|ENTITY)\b", re.IGNORECASE)
_PI_UNSAFE_RE = re.compile(r"<\?\s*xml-stylesheet\b", re.IGNORECASE)
_UNSAFE_URL_RE = re.compile(
    r"^\s*(javascript:|vbscript:|data:\s*text/html|https?:|//)", re.IGNORECASE
)
_UNSAFE_CSS_RE = re.compile(
    r"(javascript:|expression\s*\(|behavior\s*:|@import|</style|url\s*\(\s*['\"]?\s*https?:)",
    re.IGNORECASE,
)

ALLOWED_IMPORT_TAGS = frozenset(
    {
        "svg",
        "g",
        "defs",
        "title",
        "desc",
        "rect",
        "circle",
        "ellipse",
        "line",
        "polyline",
        "polygon",
        "path",
        "text",
        "tspan",
        "linearGradient",
        "radialGradient",
        "stop",
        "clipPath",
        "pattern",
        "mask",
        "filter",
        "feGaussianBlur",
        "feDropShadow",
        "feColorMatrix",
        "feComponentTransfer",
        "feFuncA",
        "feOffset",
        "feBlend",
        "image",
    }
)

FORBIDDEN_IMPORT_TAGS = frozenset(
    {"script", "foreignObject", "iframe", "object", "embed", "animateScript"}
)

ALLOWED_IMPORT_ATTRS = frozenset(
    {
        "id",
        "width",
        "height",
        "viewBox",
        "preserveAspectRatio",
        "x",
        "y",
        "x1",
        "y1",
        "x2",
        "y2",
        "cx",
        "cy",
        "r",
        "rx",
        "ry",
        "fx",
        "fy",
        "dx",
        "dy",
        "points",
        "d",
        "fill",
        "fill-opacity",
        "fill-rule",
        "stroke",
        "stroke-width",
        "stroke-opacity",
        "stroke-linecap",
        "stroke-linejoin",
        "stroke-dasharray",
        "stroke-dashoffset",
        "vector-effect",
        "opacity",
        "visibility",
        "transform",
        "clip-path",
        "mask",
        "filter",
        "class",
        "style",
        "font-size",
        "font-family",
        "font-weight",
        "text-anchor",
        "dominant-baseline",
        "offset",
        "stop-color",
        "stop-opacity",
        "gradientUnits",
        "gradientTransform",
        "patternUnits",
        "clipPathUnits",
        "maskUnits",
        "stdDeviation",
        "flood-color",
        "flood-opacity",
        "type",
        "values",
        "role",
        "aria-label",
        "tabindex",
        "href",
        "xmlns",
    }
)


def _strip_ns(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _validate_imported_attr(name: str, val: str) -> tuple[str, str]:
    clean_name = _strip_ns(name)
    if clean_name.lower().startswith("on"):
        raise ValueError(f"Unsafe inline SVG event attribute forbidden: {clean_name!r}")
    if clean_name not in ALLOWED_IMPORT_ATTRS:
        raise ValueError(f"Unsupported or unsafe SVG attribute: {clean_name!r}")
    if clean_name == "href" and _UNSAFE_URL_RE.search(val):
        raise ValueError(f"Unsafe SVG href URL rejected: {val!r}")
    if clean_name == "style" and _UNSAFE_CSS_RE.search(val):
        raise ValueError(f"Unsafe SVG inline CSS rejected: {val!r}")
    if clean_name in ("fill", "stroke", "clip-path", "mask", "filter") and "http" in val.lower():
        raise ValueError(f"External URL references in SVG attributes are forbidden: {val!r}")
    return clean_name, val


def _serialize_tree(node_dict: dict[str, Any], *, indent: int = 0) -> str:
    pad = "  " * indent
    tag = str(node_dict["tag"])
    attrs: dict[str, Any] = dict(node_dict.get("attrs", {}))
    if tag == "svg" and "xmlns" not in attrs:
        attrs = {"xmlns": SVG_NS, **attrs}
    style_obj = node_dict.get("style")
    if isinstance(style_obj, dict) and style_obj:
        attrs["style"] = "; ".join(f"{k}: {v}" for k, v in style_obj.items())

    attr_parts: list[str] = []
    for k, v in attrs.items():
        if v is None or v is False:
            continue
        if v is True:
            attr_parts.append(f"{k}={quoteattr('')}")
        else:
            attr_parts.append(f"{k}={quoteattr(str(v))}")
    attr_str = (" " + " ".join(attr_parts)) if attr_parts else ""

    text = node_dict.get("text")
    children = node_dict.get("children") or []
    if not children and (text is None or text == ""):
        return f"{pad}<{tag}{attr_str} />"
    if not children:
        return f"{pad}<{tag}{attr_str}>{escape(str(text))}</{tag}>"

    lines = [f"{pad}<{tag}{attr_str}>"]
    if text:
        lines.append(f"{pad}  {escape(str(text))}")
    for ch in children:
        lines.append(_serialize_tree(ch, indent=indent + 1))
    lines.append(f"{pad}</{tag}>")
    return "\n".join(lines)


def svg_to_string(svg_doc: SVG) -> str:
    """Serialize an `SVG` document cleanly into standalone XML (`xmlns='http://www.w3.org/2000/svg'`)."""
    tree_dict = svg_doc.to_dict(include_xmlns=True)
    return _serialize_tree(tree_dict)


def _parse_style_str(raw: str) -> dict[str, str | int | float]:
    out: dict[str, str | int | float] = {}
    for decl in raw.split(";"):
        if ":" not in decl:
            continue
        k, v = decl.split(":", 1)
        ks, vs = k.strip(), v.strip()
        if ks and vs:
            out[ks] = vs
    return out


def _convert_xml_node(el: ET.Element, counter: list[int], max_elements: int) -> SVGNode:
    from .svg import (
        Circle,
        Desc,
        Ellipse,
        Line,
        LinearGradient,
        Path,
        Polygon,
        Polyline,
        RadialGradient,
        Rect,
        SVGClipPath,
        SVGDefs,
        SVGElement,
        SVGGroup,
        SVGStop,
        Text,
        TextSpan,
        Title,
    )

    counter[0] += 1
    if counter[0] > max_elements:
        raise ValueError(f"Imported SVG exceeds max allowed element count ({max_elements}).")

    tag = _strip_ns(el.tag)
    if tag in FORBIDDEN_IMPORT_TAGS or tag not in ALLOWED_IMPORT_TAGS:
        raise ValueError(f"Unsupported or forbidden SVG element in import: <{tag}>")

    clean_attrs: dict[str, Any] = {}
    style_dict: dict[str, str | int | float] | None = None
    for k, v in el.attrib.items():
        ak, av = _validate_imported_attr(k, v)
        if ak == "style":
            style_dict = _parse_style_str(av)
        else:
            clean_attrs[ak] = av

    children = [_convert_xml_node(ch, counter, max_elements) for ch in el]
    node_id = clean_attrs.pop("id", None)
    text_val = (el.text or "").strip() if el.text else ""

    common: dict[str, Any] = {}
    if node_id:
        common["id"] = node_id
    if style_dict:
        common["style"] = style_dict

    if tag == "g":
        return SVGGroup(*children, attrs=clean_attrs, **common)
    if tag == "defs":
        return SVGDefs(*children, id=node_id)
    if tag == "title":
        return Title(text_val, id=node_id)
    if tag == "desc":
        return Desc(text_val, id=node_id)
    if tag == "rect":
        return Rect(
            x=float(clean_attrs.pop("x", 0)),
            y=float(clean_attrs.pop("y", 0)),
            width=float(clean_attrs.pop("width", 0)),
            height=float(clean_attrs.pop("height", 0)),
            attrs=clean_attrs,
            **common,
        )
    if tag == "circle":
        return Circle(
            cx=float(clean_attrs.pop("cx", 0)),
            cy=float(clean_attrs.pop("cy", 0)),
            r=float(clean_attrs.pop("r", 0)),
            attrs=clean_attrs,
            **common,
        )
    if tag == "ellipse":
        return Ellipse(
            cx=float(clean_attrs.pop("cx", 0)),
            cy=float(clean_attrs.pop("cy", 0)),
            rx=float(clean_attrs.pop("rx", 0)),
            ry=float(clean_attrs.pop("ry", 0)),
            attrs=clean_attrs,
            **common,
        )
    if tag == "line":
        return Line(
            x1=float(clean_attrs.pop("x1", 0)),
            y1=float(clean_attrs.pop("y1", 0)),
            x2=float(clean_attrs.pop("x2", 0)),
            y2=float(clean_attrs.pop("y2", 0)),
            attrs=clean_attrs,
            **common,
        )
    if tag == "polyline":
        pts_raw = clean_attrs.pop("points", "")
        return Polyline(points=pts_raw, attrs=clean_attrs, **common)
    if tag == "polygon":
        pts_raw = clean_attrs.pop("points", "")
        return Polygon(points=pts_raw, attrs=clean_attrs, **common)
    if tag == "path":
        d_val = clean_attrs.pop("d", "")
        return Path(d=d_val, attrs=clean_attrs, **common)
    if tag == "text":
        return Text(
            text_val,
            *children,
            x=clean_attrs.pop("x", 0),
            y=clean_attrs.pop("y", 0),
            attrs=clean_attrs,
            **common,
        )
    if tag == "tspan":
        return TextSpan(text_val, attrs=clean_attrs, **common)
    if tag == "linearGradient":
        stops = [
            (
                ch.raw_attrs.get("offset", "0%"),
                ch.raw_attrs.get("stop-color", "#000"),
                ch.raw_attrs.get("stop-opacity"),
            )
            for ch in children
            if isinstance(ch, SVGStop)
        ]
        return LinearGradient(id=node_id, stops=stops, attrs=clean_attrs)
    if tag == "radialGradient":
        stops = [
            (
                ch.raw_attrs.get("offset", "0%"),
                ch.raw_attrs.get("stop-color", "#000"),
                ch.raw_attrs.get("stop-opacity"),
            )
            for ch in children
            if isinstance(ch, SVGStop)
        ]
        return RadialGradient(id=node_id, stops=stops, attrs=clean_attrs)
    if tag == "stop":
        return SVGStop(attrs=clean_attrs, id=node_id)
    if tag == "clipPath":
        return SVGClipPath(*children, id=node_id, attrs=clean_attrs)
    return SVGElement(tag, *children, text=text_val or None, attrs=clean_attrs, **common)


def import_svg(
    raw_svg: str,
    *,
    max_bytes: int = 1_048_576,
    max_elements: int = 10_000,
) -> SVG:
    """Safely parse and sanitize an untrusted SVG XML string into a PyFront `SVG` document."""
    from .svg import SVG

    encoded = raw_svg.encode("utf-8")
    if len(encoded) > max_bytes:
        raise ValueError(f"SVG input exceeds max allowed size ({max_bytes} bytes).")
    if _DOCTYPE_RE.search(raw_svg) or _PI_UNSAFE_RE.search(raw_svg):
        raise ValueError(
            "DOCTYPE, ENTITY, and external stylesheet processing instructions are forbidden."
        )

    try:
        root_el = ET.fromstring(raw_svg)
    except ET.ParseError as exc:
        raise ValueError(f"Malformed SVG XML: {exc}") from exc

    if _strip_ns(root_el.tag) != "svg":
        raise ValueError(f"Expected root <svg> element, got <{_strip_ns(root_el.tag)}>.")

    clean_attrs: dict[str, Any] = {}
    for k, v in root_el.attrib.items():
        ak, av = _validate_imported_attr(k, v)
        if ak != "xmlns":
            clean_attrs[ak] = av

    counter = [1]
    children = [_convert_xml_node(ch, counter, max_elements) for ch in root_el]

    w = clean_attrs.pop("width", None)
    h = clean_attrs.pop("height", None)
    vb = clean_attrs.pop("viewBox", None)
    par = clean_attrs.pop("preserveAspectRatio", "xMidYMid meet")
    svg_id = clean_attrs.pop("id", None)
    doc = SVG(*children, id=svg_id, width=w, height=h, view_box=vb, preserve_aspect_ratio=par)
    doc.extra_attrs.update(clean_attrs)
    return doc
