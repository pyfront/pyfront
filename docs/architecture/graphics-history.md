# PyFront H3 Layer Management & Command History

**Modules:**
- [gfx_history.py](../../packages/python/pyfront/browser_runtime/client/gfx_history.py)
- [gfx_interaction.py](../../packages/python/pyfront/browser_runtime/client/gfx_interaction.py) (`LayerManager`)

---

## 1. Command-Based History (`HistoryManager`)

Instead of deep-copying entire scene graphs, `HistoryManager` stores compact forward/inverse commands:

- `GeometryCommand`: stores only affected node IDs and their small geometry dicts (`~1.55 KB/entry` measured across 200 edits on a 1,000-object scene).
- `StyleCommand`: patches visual styling (`fill`, `stroke`, `stroke_width`, `opacity`) and merges consecutive edits sharing `merge_key` inside `merge_window_s` (`0.75 s` default).
- `CallbackCommand`: reversible structural actions (node add/delete, grouping/ungrouping, z-order changes).
- `CompositeCommand` & `history.transaction(label)`: atomically groups multi-step mutations into a single Undo/Redo entry (and automatically rolls back on exception).
- Interactive drag, resize, and rotate gestures record **one** `GeometryCommand` on `pointerup` when net geometry changed, and `Escape` / `pointercancel` restores the initial snapshot with zero history push.

---

## 2. Unified `LayerManager`

Works identically across Canvas `Layer` instances and SVG `<g data-pf-layer="...">` layer groups:

- `create_layer(name)`, `rename_layer(...)`, `remove_layer(...)`, `reorder_layers(...)`
- `set_visible(...)`, `set_locked(...)`, `set_opacity(...)`
- `move_to_layer(node, target)`, `move_to_front(node)`, `move_to_back(node)`, `group(nodes)`, `ungroup(group)`
