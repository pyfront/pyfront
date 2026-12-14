import { batch as solidBatch, createSignal, type Accessor, type Setter } from "solid-js";

interface SignalEntry {
  get: Accessor<unknown>;
  set: Setter<unknown>;
}

export class SignalStore {
  private entries = new Map<string, SignalEntry>();

  init(initial: Record<string, unknown>): void {
    this.entries.clear();
    for (const [id, value] of Object.entries(initial)) {
      const [get, set] = createSignal<unknown>(value);
      this.entries.set(id, { get, set });
    }
  }

  private ensure(id: string): SignalEntry {
    let entry = this.entries.get(id);
    if (!entry) {
      const [get, set] = createSignal<unknown>(undefined);
      entry = { get, set };
      this.entries.set(id, entry);
    }
    return entry;
  }

  get(id: string): unknown {
    return this.ensure(id).get();
  }

  set(id: string, value: unknown): void {
    this.ensure(id).set(() => value);
  }

  toggle(id: string): void {
    const entry = this.ensure(id);
    entry.set((prev) => !Boolean(prev));
  }

  snapshot(keys?: string[]): Record<string, unknown> {
    const out: Record<string, unknown> = {};
    if (keys && keys.length > 0) {
      for (const k of keys) {
        out[k] = this.get(k);
      }
      return out;
    }
    for (const [k, entry] of this.entries.entries()) {
      out[k] = entry.get();
    }
    return out;
  }

  batch(fn: () => void): void {
    solidBatch(fn);
  }
}
