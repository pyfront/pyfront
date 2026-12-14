import { createSignal, type Accessor, type Setter } from "solid-js";
import type { PatchOp, SerializedChild, SerializedElement } from "../protocol/types";
import type { SignalStore } from "../reactive/store";

interface NodeEntry {
  get: Accessor<SerializedElement>;
  set: Setter<SerializedElement>;
}

export class TreeStore {
  private nodes = new Map<string, NodeEntry>();
  private parentOf = new Map<string, string>();
  public rootId = "";

  init(root: SerializedElement): void {
    this.nodes.clear();
    this.parentOf.clear();
    this.rootId = root.id;
    this.registerSubtree(root, null);
  }

  private registerSubtree(node: SerializedElement, parentId: string | null): void {
    if (parentId !== null) {
      this.parentOf.set(node.id, parentId);
    }
    const existing = this.nodes.get(node.id);
    if (existing) {
      existing.set(() => node);
    } else {
      const [get, set] = createSignal<SerializedElement>(node);
      this.nodes.set(node.id, { get, set });
    }
    for (const child of node.children) {
      if (isSerializedElement(child)) {
        this.registerSubtree(child, node.id);
      }
    }
    if (node.slots) {
      for (const slotNode of Object.values(node.slots)) {
        this.registerSubtree(slotNode, node.id);
      }
    }
  }

  getNode(id: string): Accessor<SerializedElement> | undefined {
    return this.nodes.get(id)?.get;
  }

  applyPatches(ops: PatchOp[], signalStore: SignalStore): void {
    signalStore.batch(() => {
      for (const op of ops) {
        this.applySingle(op, signalStore);
      }
    });
  }

  private applySingle(op: PatchOp, signalStore: SignalStore): void {
    switch (op.op) {
      case "set_signal":
        signalStore.set(op.id, op.value);
        return;
      case "set_prop": {
        const entry = this.nodes.get(op.node_id);
        if (!entry) return;
        entry.set((prev) => ({
          ...prev,
          props: { ...prev.props, [op.prop]: op.value },
        }));
        return;
      }
      case "set_text": {
        const entry = this.nodes.get(op.node_id);
        if (!entry) return;
        entry.set((prev) => ({
          ...prev,
          children: [op.value],
        }));
        return;
      }
      case "replace_node": {
        const parentId = this.parentOf.get(op.node_id) ?? null;
        this.registerSubtree(op.node, parentId);
        if (parentId && op.node.id !== op.node_id) {
          const parent = this.nodes.get(parentId);
          parent?.set((prev) => ({
            ...prev,
            children: prev.children.map((c) =>
              isSerializedElement(c) && c.id === op.node_id ? op.node : c,
            ),
          }));
        }
        return;
      }
      case "insert_child": {
        const parent = this.nodes.get(op.parent_id);
        if (!parent) return;
        this.registerSubtree(op.node, op.parent_id);
        parent.set((prev) => {
          const nextChildren = [...prev.children];
          const idx = Math.max(0, Math.min(op.index, nextChildren.length));
          nextChildren.splice(idx, 0, op.node);
          return { ...prev, children: nextChildren };
        });
        return;
      }
      case "remove_child": {
        const parentId = this.parentOf.get(op.node_id);
        if (!parentId) return;
        const parent = this.nodes.get(parentId);
        parent?.set((prev) => ({
          ...prev,
          children: prev.children.filter(
            (c) => !(isSerializedElement(c) && c.id === op.node_id),
          ),
        }));
        this.nodes.delete(op.node_id);
        this.parentOf.delete(op.node_id);
        return;
      }
    }
  }
}

export function isSerializedElement(val: SerializedChild): val is SerializedElement {
  return typeof val === "object" && val !== null && "type" in val && "id" in val;
}
