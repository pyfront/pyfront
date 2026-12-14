"""Phase H2 tests: Native SVG object model, path builder, security sanitizer, and Chromium E2E."""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path as FsPath
from typing import Any

import httpx
import pytest
import uvicorn

import pyfront as pf
from pyfront.browser_runtime.assets import resolve_pyodide_dir
from pyfront.browser_runtime.client.vdom import RuntimeRenderer
from pyfront.svg import (
    SVG,
    Circle,
    ClipPath,
    Desc,
    Ellipse,
    Filter,
    Line,
    LinearGradient,
    Mask,
    Path,
    Pattern,
    Polygon,
    Polyline,
    RadialGradient,
    Rect,
    SVGDefs,
    SVGEvent,
    SVGGroup,
    SVGTransform,
    Text,
    TextSpan,
    Title,
    validate_svg_path_d,
)


@contextmanager
def _running_asgi(asgi_app: Any) -> Iterator[str]:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = int(s.getsockname()[1])
    srv = uvicorn.Server(uvicorn.Config(asgi_app, host="127.0.0.1", port=port, log_level="warning"))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        try:
            if httpx.get(f"{base}/_pyfront/health", timeout=0.5).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.05)
    try:
        yield base
    finally:
        srv.should_exit = True
        t.join(timeout=5)


def test_svg_primitives_path_builder_and_transforms() -> None:
    p = (
        Path(fill="none", stroke="#8B5CF6", stroke_width=3)
        .move_to(10, 20)
        .line_to(50, 20)
        .hline_to(80)
        .vline_to(60)
        .bezier_to(90, 90, 120, 90, 140, 60)
        .smooth_bezier_to(160, 30, 180, 60)
        .quadratic_to(200, 90, 220, 60)
        .smooth_quadratic_to(250, 60)
        .arc_to(20, 20, 0, False, True, 290, 60)
        .move_to(5, 5, relative=True)
        .line_to(10, -5, relative=True)
        .close()
    )
    d = str(p.raw_attrs["d"])
    for token in ("M 10 20", "L 50 20", "H 80", "V 60", "C ", "S ", "Q ", "T ", "A ", "m 5 5", "Z"):
        assert token in d

    assert validate_svg_path_d("M0,0 L10 10 H20 V30 C40 40 50 50 60 60 Z")
    with pytest.raises(ValueError, match="start with a command"):
        validate_svg_path_d("10 20 L 30 40")
    with pytest.raises(ValueError, match="Malformed token"):
        validate_svg_path_d("M 10 20 X 30 40")
    with pytest.raises(ValueError, match="finite"):
        SVGTransform().translate(float("nan"), 1.0)

    tr = SVGTransform().translate(12, 24).rotate(45, 50, 50).scale(1.5, 2).skew_x(5).skew_y(-5)
    assert tr.to_str() == "translate(12, 24) rotate(45, 50, 50) scale(1.5, 2) skewX(5) skewY(-5)"
    tr_mat = SVGTransform().matrix(1, 0, 0, 1, 10, 20)
    assert tr_mat.to_str() == "matrix(1, 0, 0, 1, 10, 20)"


def test_svg_surgical_reactive_patches_defs_and_bubbling() -> None:
    radius = pf.state(30)
    label_txt = pf.state("Initial")
    grad = LinearGradient(stops=[(0.0, "#8B5CF6"), (1.0, "#22C55E")], id="g-main")
    rgrad = RadialGradient(stops=[(0.0, "#FFFFFF"), (1.0, "#0F172A")], id="g-rad")
    clip = ClipPath(Rect(x=0, y=0, width=100, height=100), id="clip-box")
    pat = Pattern(Circle(cx=4, cy=4, r=2, fill="#94A3B8"), width=8, height=8, id="pat-dots")
    msk = Mask(Rect(x=0, y=0, width=100, height=100, fill="#FFFFFF"), id="mask-box")
    flt = Filter(blur=4.0, drop_shadow=(2, 4, 6, "rgba(0,0,0,0.4)"), id="flt-glow")

    events_seen: list[str] = []
    stop_bubbling = pf.state(False)

    def _on_circle_click(ev: SVGEvent) -> None:
        events_seen.append(f"circle:{ev.target is c}:{ev.current_target is c}")
        if stop_bubbling.peek():
            ev.stop_propagation()

    def _on_group_click(ev: SVGEvent) -> None:
        events_seen.append(f"group:{ev.target is c}:{ev.current_target is grp}")

    c = Circle(cx=50, cy=50, r=radius, fill=grad, on_click=_on_circle_click, id="c1")
    lbl = Text(label_txt, TextSpan("!", fill="#FACC15"), x=10, y=20, id="txt1")
    grp = SVGGroup(c, lbl, on_click=_on_group_click, id="grp1")
    doc = SVG(
        Title("Diagram"),
        Desc("Reactive vector scene"),
        SVGDefs(rgrad, clip, pat, msk, flt),
        grp,
        Rect(x=5, y=5, width=20, height=20, fill=rgrad, clip_path=clip, filter=flt),
        Ellipse(cx=80, cy=40, rx=15, ry=8),
        Line(x1=0, y1=0, x2=100, y2=100, stroke="#FFF"),
        Polyline(points=[(0, 10), (20, 30), (40, 10)]),
        Polygon(points=[(10, 10), (30, 10), (20, 30)], fill=pat, mask=msk),
        width=400,
        height=300,
    )

    batches: list[list[dict[str, Any]]] = []
    renderer = RuntimeRenderer(emit_batch=batches.append)
    renderer.mount(pf.Column(doc))
    batches.clear()

    # Attribute change emits targeted svg_set_attr, NEVER replace_node
    radius.set(55)
    assert len(batches) == 1
    assert batches[0] == [
        {
            "op": "svg_set_attr",
            "svg_id": doc._mounted_root_id,
            "target_id": "c1",
            "attr": "r",
            "value": 55,
        }
    ]
    batches.clear()

    # Text update emits svg_set_text
    label_txt.set("Updated")
    assert len(batches) == 1
    assert batches[0] == [
        {
            "op": "svg_set_text",
            "svg_id": doc._mounted_root_id,
            "target_id": "txt1",
            "value": "Updated",
        }
    ]
    batches.clear()

    # Live child insert & remove
    extra = Rect(x=1, y=1, width=10, height=10, id="r-extra")
    grp.add(extra)
    assert batches[0][0]["op"] == "svg_insert"
    assert batches[0][0]["parent_id"] == "grp1"
    batches.clear()

    grp.remove(extra)
    assert batches[0] == [
        {
            "op": "svg_remove",
            "svg_id": doc._mounted_root_id,
            "target_id": "r-extra",
        }
    ]

    # Event bubbling & stop_propagation
    doc.handle_raw_event(
        {
            "name": "click",
            "target_id": "c1",
            "chain": ["c1", "grp1", doc.id],
            "svg_x": 50.0,
            "svg_y": 50.0,
        }
    )
    assert events_seen == ["circle:True:True", "group:True:True"]

    events_seen.clear()
    stop_bubbling.set(True)
    doc.handle_raw_event(
        {
            "name": "click",
            "target_id": "c1",
            "chain": ["c1", "grp1", doc.id],
            "svg_x": 50.0,
            "svg_y": 50.0,
        }
    )
    assert events_seen == ["circle:True:True"]
    renderer.dispose()
    assert len(renderer._svg_targets) == 0


def test_svg_xml_export_import_and_security_sanitizer() -> None:
    doc = SVG(
        Title("Vector Badge"),
        LinearGradient(stops=[(0, "#6366F1"), (1, "#EC4899")], id="lg1"),
        SVGGroup(
            Circle(cx=60, cy=60, r=40, fill="url(#lg1)", stroke="#111827"),
            Path().move_to(20, 20).line_to(100, 100).close(),
            Text("OK", x=55, y=65, fill="#FFFFFF"),
            transform="translate(10, 10)",
        ),
        width=200,
        height=160,
        view_box="0 0 200 160",
    )
    xml = doc.to_svg()
    assert 'xmlns="http://www.w3.org/2000/svg"' in xml
    assert "<linearGradient" in xml
    assert "<circle" in xml
    assert "<path" in xml

    parsed = SVG.from_svg(xml)
    assert parsed.raw_attrs["viewBox"] == "0 0 200 160"
    assert len(parsed.defs.children) == 1
    assert any(isinstance(c, SVGGroup) for c in parsed.children)

    with pytest.raises(ValueError, match="forbidden"):
        Rect(x=0, y=0, width=10, height=10, attrs={"onload": "alert(1)"})

    bad_payloads = [
        '<!DOCTYPE svg [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><svg/>',
        '<?xml-stylesheet href="https://evil.test/x.xsl"?><svg/>',
        "<svg><script>alert(1)</script></svg>",
        "<svg><foreignObject><div>hi</div></foreignObject></svg>",
        '<svg><rect x="0" y="0" width="10" height="10" onclick="alert(1)"/></svg>',
        '<svg><a href="javascript:alert(1)"><rect width="10" height="10"/></a></svg>',
        '<svg><image href="https://evil.example/a.png" width="10" height="10"/></svg>',
        '<svg><rect style="fill: url(https://evil.example/x)" width="10" height="10"/></svg>',
    ]
    for bad in bad_payloads:
        with pytest.raises(ValueError):
            SVG.from_svg(bad)

    with pytest.raises(ValueError, match="max allowed size"):
        SVG.from_svg("<svg/>", max_bytes=4)
    many_rects = "<svg>" + "".join('<rect width="1" height="1"/>' for _ in range(12)) + "</svg>"
    with pytest.raises(ValueError, match="exceeds max allowed element count"):
        SVG.from_svg(many_rects, max_elements=10)


@pytest.mark.browser
def test_h2_svg_chromium_e2e(tmp_path: FsPath) -> None:
    if resolve_pyodide_dir() is None:
        pytest.skip("Pyodide runtime assets missing.")
    pw = pytest.importorskip("playwright.sync_api")

    app_file = tmp_path / "svg_e2e_app.py"
    app_file.write_text(
        """
import pyfront as pf
from pyfront.svg import (
    SVG,
    Circle,
    ClipPath,
    Filter,
    LinearGradient,
    Path,
    Pattern,
    Rect,
    SVGDefs,
    SVGEvent,
    SVGGroup,
    SVGTransform,
    Text,
    TextSpan,
)

app = pf.App(title="H2 SVG E2E", debug=True)


@app.page("/")
def home():
    show_svg = pf.state(True)
    radius = pf.state(42)
    fill_color = pf.state("#8B5CF6")
    angle = pf.state(0)
    caption = pf.state("Ready")
    bubble_log = pf.state("none")
    stop_prop = pf.state(False)

    grad = LinearGradient(stops=[(0.0, "#8B5CF6"), (1.0, "#22C55E")], id="e2e-grad")
    pat = Pattern(Circle(cx=5, cy=5, r=2, fill="#475569"), width=10, height=10, id="e2e-dots")
    clip = ClipPath(Rect(x=220, y=40, width=140, height=120, rx=16), id="e2e-clip")
    glow = Filter(drop_shadow=(0, 3, 6, "rgba(0,0,0,0.45)"), id="e2e-glow")

    group_tx = pf.computed(lambda: SVGTransform().translate(120, 120).rotate(angle.value))

    def on_circle_click(ev: SVGEvent) -> None:
        bubble_log.set(f"circle({ev.svg_x:.1f},{ev.svg_y:.1f})")
        if stop_prop.peek():
            ev.stop_propagation()

    def on_group_click(ev: SVGEvent) -> None:
        bubble_log.set(f"{bubble_log.peek()}->group")

    shape_group = SVGGroup(
        Circle(
            cx=0,
            cy=0,
            r=radius,
            fill=fill_color,
            stroke="#FFFFFF",
            stroke_width=3,
            filter=glow,
            id="hero-circle",
            on_click=on_circle_click,
        ),
        Path(stroke="#F59E0B", stroke_width=4, fill="none")
        .move_to(-35, 50)
        .bezier_to(-10, 15, 10, 85, 35, 50),
        transform=group_tx,
        id="hero-group",
        on_click=on_group_click,
    )

    extra_group = SVGGroup(id="extra-layer")

    svg_doc = SVG(
        SVGDefs(grad, pat, clip, glow),
        Rect(x=0, y=0, width=480, height=280, fill=pat),
        Rect(x=220, y=40, width=140, height=120, rx=16, fill=grad, clip_path=clip, id="grad-card"),
        shape_group,
        extra_group,
        Text(
            caption,
            TextSpan(" [SVG]", fill="#38BDF8"),
            x=24,
            y=252,
            font_size=20,
            fill="#F8FAFC",
            id="svg-caption",
        ),
        width=480,
        height=280,
        view_box="0 0 480 280",
        title="PyFront Vector Scene",
        description="Interactive native SVG test",
        aria_label="Hero Vector Canvas",
        test_id="h2-svg-wrap",
        id="h2-svg-root",
    )

    async def do_export_svg(_ev=None):
        await svg_doc.export_svg("scene-e2e.svg")

    async def do_export_png(_ev=None):
        await svg_doc.export_png("scene-e2e.png")

    return pf.Column(
        pf.Heading("H2 SVG Foundation", test_id="h2-title"),
        pf.Row(
            pf.Button(
                "Mutate Attrs",
                on_click=lambda _e=None: (
                    radius.set(64),
                    fill_color.set("#EC4899"),
                    angle.set(25),
                    caption.set("Mutated"),
                ),
            ),
            pf.Button(
                "Toggle StopProp",
                on_click=lambda _e=None: stop_prop.set(not stop_prop.peek()),
            ),
            pf.Button(
                "Add Dynamic Badge",
                on_click=lambda _e=None: extra_group.add(
                    Rect(x=390, y=20, width=60, height=30, rx=6, fill="#22C55E", id="dyn-rect")
                ),
            ),
            pf.Button(
                "Remove Dynamic Badge",
                on_click=lambda _e=None: extra_group.clear(),
            ),
            pf.Button("Export SVG", on_click=do_export_svg),
            pf.Button("Export PNG", on_click=do_export_png),
            pf.Button("Toggle Mount", on_click=lambda _e=None: show_svg.set(not show_svg.peek())),
        ),
        pf.Text(lambda: f"BubbleLog: {bubble_log.value}", test_id="bubble-log"),
        pf.Show(svg_doc, when=show_svg),
    )
""",
        encoding="utf-8",
    )

    import importlib.util
    import sys

    spec = importlib.util.spec_from_file_location("h2_svg_e2e_mod", app_file)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["h2_svg_e2e_mod"] = mod
    spec.loader.exec_module(mod)

    try:
        with _running_asgi(mod.app.asgi_app) as base_url, pw.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            ctx = browser.new_context(accept_downloads=True)
            page = ctx.new_page()
            errors: list[str] = []
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(str(e)))

            api_calls_after_ready: list[str] = []
            ready_flag = False

            def _track_req(req: Any) -> None:
                if ready_flag and not req.url.startswith(("data:", "blob:")):
                    api_calls_after_ready.append(req.url)

            page.on("request", _track_req)
            page.goto(base_url, wait_until="domcontentloaded")
            try:
                page.wait_for_function(
                    "() => window.__PYFRONT_RUNTIME__?.lifecycle === 'ready'",
                    timeout=40000,
                )
            except Exception:
                rt = page.evaluate("() => window.__PYFRONT_RUNTIME__")
                body_txt = page.evaluate("() => document.body.innerText")
                raise AssertionError(
                    f"Runtime failed to become ready: rt={rt}, errors={errors}, body={body_txt!r}"
                ) from None
            try:
                page.wait_for_selector("svg.pf-svg #hero-circle", timeout=15000)
            except Exception:
                dom_html = page.evaluate(
                    "() => document.querySelector('#pf-root')?.innerHTML || ''"
                )
                raise AssertionError(
                    f"SVG hero-circle missing: errors={errors}, html={dom_html[:1500]!r}"
                ) from None
            ready_flag = True

            # Verify genuine SVG DOM namespace, <defs>, title/desc, and store exact element ref
            info = page.evaluate("""() => {
                const svg = document.querySelector('svg.pf-svg');
                const circle = svg.querySelector('#hero-circle');
                window.__heroCircleRef = circle;
                return {
                    svgNs: svg.namespaceURI,
                    circleNs: circle.namespaceURI,
                    hasGrad: Boolean(svg.querySelector('defs linearGradient#e2e-grad')),
                    hasClip: Boolean(svg.querySelector('defs clipPath#e2e-clip')),
                    hasPat: Boolean(svg.querySelector('defs pattern#e2e-dots')),
                    hasFilter: Boolean(svg.querySelector('defs filter#e2e-glow')),
                    title: svg.querySelector('title')?.textContent,
                    role: svg.getAttribute('role'),
                    ariaLabel: svg.getAttribute('aria-label'),
                    rBefore: circle.getAttribute('r'),
                };
            }""")
            assert info["svgNs"] == "http://www.w3.org/2000/svg"
            assert info["circleNs"] == "http://www.w3.org/2000/svg"
            assert info["hasGrad"] and info["hasClip"] and info["hasPat"] and info["hasFilter"]
            assert info["title"] == "PyFront Vector Scene"
            assert info["role"] == "img"
            assert info["ariaLabel"] == "Hero Vector Canvas"
            assert info["rBefore"] == "42"

            # Mutate reactive attributes and verify SURGICAL patch (identical DOM element instance)
            page.get_by_role("button", name="Mutate Attrs").click()
            page.wait_for_function(
                "() => document.querySelector('#hero-circle')?.getAttribute('r') === '64'",
                timeout=5000,
            )
            after = page.evaluate("""() => ({
                sameElementRef: window.__heroCircleRef === document.querySelector('#hero-circle'),
                fill: document.querySelector('#hero-circle')?.getAttribute('fill'),
                transform: document.querySelector('#hero-group')?.getAttribute('transform'),
                captionText: document.querySelector('#svg-caption')?.firstChild?.textContent,
                tspanText: document.querySelector('#svg-caption tspan')?.textContent,
            })""")
            assert after["sameElementRef"] is True
            assert after["fill"] == "#EC4899"
            assert "rotate(25)" in str(after["transform"])
            assert after["captionText"] == "Mutated"
            assert after["tspanText"] == " [SVG]"

            # Verify bubbling & stop_propagation inside Pyodide worker
            page.locator("#hero-circle").click()
            page.wait_for_function(
                "() => document.body.innerText.includes('->group')",
                timeout=5000,
            )
            page.get_by_role("button", name="Toggle StopProp").click()
            page.locator("#hero-circle").click()
            page.wait_for_function(
                "() => !document.body.innerText.includes('->group')",
                timeout=5000,
            )

            # Live dynamic element insert & remove
            page.get_by_role("button", name="Add Dynamic Badge").click()
            page.wait_for_selector("svg.pf-svg #dyn-rect", timeout=5000)
            page.get_by_role("button", name="Remove Dynamic Badge").click()
            page.wait_for_function(
                "() => !document.querySelector('svg.pf-svg #dyn-rect')",
                timeout=5000,
            )

            # SVG XML download & PNG raster download
            with page.expect_download() as dl_svg:
                page.get_by_role("button", name="Export SVG").click()
            svg_text = FsPath(dl_svg.value.path()).read_text(encoding="utf-8")
            assert svg_text.startswith("<svg ")
            assert 'xmlns="http://www.w3.org/2000/svg"' in svg_text
            assert 'r="64"' in svg_text

            with page.expect_download() as dl_png:
                page.get_by_role("button", name="Export PNG").click()
            png_bytes = FsPath(dl_png.value.path()).read_bytes()
            assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n"

            # Verify zero backend HTTP requests were triggered by all local SVG interactions
            assert api_calls_after_ready == []

            # Unmount cleanup
            page.get_by_role("button", name="Toggle Mount").click()
            page.wait_for_function(
                "() => !document.querySelector('svg.pf-svg')",
                timeout=5000,
            )
            assert errors == []
            ctx.close()
            browser.close()
    finally:
        sys.modules.pop("h2_svg_e2e_mod", None)
