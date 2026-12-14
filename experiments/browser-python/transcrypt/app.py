# Transcrypt 3.9.5 Prototype (Python 3.9 syntax compiled ahead-of-time to JavaScript)
# Note: This does NOT run Python in the browser; Transcrypt compiles this module to JS.


class State:
    def __init__(self, initial):
        self._value = initial
        self._subs = []

    def get(self):
        return self._value

    def set(self, new_val):
        if self._value != new_val:
            self._value = new_val
            for cb in self._subs:
                cb(new_val)

    def subscribe(self, cb):
        self._subs.append(cb)
        cb(self._value)


def validate_name(val):
    clean = val.strip()
    if not clean:
        return "Name is required."
    if len(clean) < 3:
        return "Name must be at least 3 characters."
    return ""


stored = window.localStorage.getItem("pf_proto_count")
count = State(int(stored) if stored else 0)
name = State("")
validation_error = State("")
server_msg = State("Idle")
theme = State("light")
heavy_result = State("Not run")
session_id = "transcrypt-" + str(int(window.performance.now() * 1000))


def on_inc(ev=None):
    nxt = count.get() + 1
    count.set(nxt)
    window.localStorage.setItem("pf_proto_count", str(nxt))


def on_dec(ev=None):
    nxt = count.get() - 1
    count.set(nxt)
    window.localStorage.setItem("pf_proto_count", str(nxt))


def on_reset(ev=None):
    count.set(0)
    window.localStorage.setItem("pf_proto_count", "0")


def on_name_input(ev):
    val = ev.target.value
    name.set(val)
    validation_error.set(validate_name(val))


def on_toggle_theme(ev=None):
    nxt = "dark" if theme.get() == "light" else "light"
    theme.set(nxt)
    document.documentElement.setAttribute("data-theme", nxt)


def on_ask_server(ev=None):
    err = validate_name(name.get())
    validation_error.set(err)
    if err:
        server_msg.set("Blocked locally: " + err)
        return
    req = window.JSON.parse(
        '{"method":"POST","headers":{"Content-Type":"application/json","X-Demo-Session":'
        + JSON.stringify(session_id)
        + "}}"
    )
    req.body = '{"name":' + JSON.stringify(name.get()) + ',"count":' + str(count.get()) + "}"
    window.fetch("/api/greet", req).then(lambda r: r.json()).then(
        lambda data: server_msg.set(data["message"])
    )


def on_heavy(ev=None):
    t0 = window.performance.now()
    total = 0
    for i in range(250000):
        total += i * i
    elapsed = window.performance.now() - t0
    heavy_result.set("sum=" + str(total) + " in " + str(round(elapsed, 1)) + "ms")


def mount():
    t_start = window.performance.now()
    root = document.getElementById("app")
    root.innerHTML = ""

    card = document.createElement("div")
    card.className = "card"

    header_row = document.createElement("div")
    header_row.className = "row between"
    title = document.createElement("h1")
    title.textContent = "PyFront Prototype: Transcrypt 3.9.5 (Compiled to JS)"
    btn_theme = document.createElement("button")
    btn_theme.id = "btn-theme"
    btn_theme.className = "secondary"
    btn_theme.textContent = "Toggle Theme"
    btn_theme.addEventListener("click", on_toggle_theme)
    header_row.appendChild(title)
    header_row.appendChild(btn_theme)

    counter_el = document.createElement("p")
    counter_el.id = "counter-text"
    derived_el = document.createElement("p")
    derived_el.id = "derived-text"
    derived_el.className = "muted"

    cond_el = document.createElement("div")
    cond_el.id = "cond-badge"
    cond_el.className = "badge"
    cond_el.textContent = "Conditional unlocked: count >= 3"

    btn_row = document.createElement("div")
    btn_row.className = "row"
    for bid, label, fn in [
        ("btn-inc", "Increment", on_inc),
        ("btn-dec", "Decrement", on_dec),
        ("btn-reset", "Reset", on_reset),
        ("btn-heavy", "Heavy Compute", on_heavy),
    ]:
        b = document.createElement("button")
        b.id = bid
        b.textContent = label
        b.addEventListener("click", fn)
        btn_row.appendChild(b)

    heavy_el = document.createElement("p")
    heavy_el.id = "heavy-text"
    heavy_el.className = "muted"

    input_el = document.createElement("input")
    input_el.id = "name-input"
    input_el.placeholder = "Enter your name (min 3 chars)..."
    input_el.addEventListener("input", on_name_input)

    preview_el = document.createElement("p")
    preview_el.id = "preview-text"
    preview_el.className = "muted"

    error_el = document.createElement("p")
    error_el.id = "error-text"
    error_el.className = "error"

    server_row = document.createElement("div")
    server_row.className = "row"
    btn_server = document.createElement("button")
    btn_server.id = "btn-server"
    btn_server.textContent = "Ask Backend Python"
    btn_server.addEventListener("click", on_ask_server)
    server_row.appendChild(btn_server)

    server_el = document.createElement("p")
    server_el.id = "server-msg"

    for node in [
        header_row,
        counter_el,
        derived_el,
        cond_el,
        btn_row,
        heavy_el,
        input_el,
        preview_el,
        error_el,
        server_row,
        server_el,
    ]:
        card.appendChild(node)
    root.appendChild(card)

    def upd_counter(v):
        counter_el.textContent = "Count: " + str(v)

    def upd_derived(v):
        derived_el.textContent = "Double: " + str(v * 2)

    def upd_cond(v):
        cond_el.style.display = "inline-block" if v >= 3 else "none"

    def upd_preview(v):
        preview_el.textContent = "Preview: " + str(v)

    def upd_err(v):
        error_el.textContent = v

    def upd_srv(v):
        server_el.textContent = v

    def upd_heavy(v):
        heavy_el.textContent = v

    count.subscribe(upd_counter)
    count.subscribe(upd_derived)
    count.subscribe(upd_cond)
    name.subscribe(upd_preview)
    validation_error.subscribe(upd_err)
    server_msg.subscribe(upd_srv)
    heavy_result.subscribe(upd_heavy)
    validation_error.set(validate_name(name.get()))

    info = window.Object()
    info.runtime = "transcrypt"
    info.implementation = "javascript-transpiled"
    info.python_version = "3.9-subset-compiled"
    info.platform = "browser-js"
    info.execution_mode = "compiled_to_js"
    info.compat = window.JSON.parse(
        '{"dataclasses":false,"typing":false,"json":false,"re":true,'
        '"asyncio":false,"collections":false,"itertools":true,"functools":false,'
        '"datetime":false,"decimal":false,"urllib.parse":false,'
        '"dataclass_instance":false,"match_case":false,'
        '"closures_and_lambdas":true,"exception_traceback":false}'
    )
    window.__PROTO_INFO__ = info

    timings = window.Object()
    timings.navToBootMs = 0.0
    timings.bootToRenderMs = window.performance.now() - t_start
    timings.totalInitMs = timings.bootToRenderMs
    window.__PROTO_TIMINGS__ = timings
    window.__PROTO_READY__ = True


mount()
