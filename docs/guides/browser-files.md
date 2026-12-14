# Working with Browser Files, Uploads & Observers

PyFront exposes browser File, Clipboard, Storage, and DOM Observer APIs directly in Python without requiring custom JavaScript.

## Selecting, Previewing, and Uploading Files

```python
async def handle_pick():
    files = await pf.browser.files.pick(
        multiple=False,
        accept=[".txt", "image/*"],
        max_size_bytes=5 * 1024 * 1024,
    )
    if not files:
        return
    file = files[0]
    raw = await file.read_bytes()          # Transferred via Transferable ArrayBuffer
    url = await file.preview_url()         # Tracked blob: URL
    result = await file.upload(
        on_progress=lambda loaded, total, pct: status.set(f"{pct:.0f}%")
    )
    file.revoke_preview(url)
```

Handle uploads on the server with `@app.upload`:

```python
@app.upload
async def accept_file(filename: str, content: bytes, sha256: str, session):
    return {"filename": filename, "bytes": len(content), "sha256": sha256}
```

## Triggering Downloads & Drag-and-Drop

- `pf.browser.files.download_bytes("report.bin", raw_bytes)`
- `pf.browser.files.download_text("notes.txt", "hello")`
- Pass `on_drop=handler` on `pf.Container`, `pf.Card`, or `pf.Column`, then convert `ev.files` with `pf.browser.files.validate(...)`.

## Scoped Resize & Intersection Observers

```python
pf.browser.observe_resize("chart-box", lambda dims: width.set(dims["width"]))
```

Observers automatically detach when their owning component unmounts.
