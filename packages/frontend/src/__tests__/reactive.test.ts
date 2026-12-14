import { describe, expect, it } from "vitest";
import { evaluateExpr, executeClientAction } from "../reactive/evaluator";
import { SignalStore } from "../reactive/store";

describe("Safe AST evaluator and SignalStore", () => {
  it("evaluates literals, refs, arithmetic, comparisons, and concat without eval", () => {
    const store = new SignalStore();
    store.init({ count: 3, active: true });

    expect(
      evaluateExpr(
        {
          kind: "op",
          op: "+",
          args: [
            { kind: "ref", id: "count" },
            { kind: "lit", value: 2 },
          ],
        },
        store,
      ),
    ).toBe(5);

    expect(
      evaluateExpr(
        {
          kind: "concat",
          parts: [
            { kind: "lit", value: "Count=" },
            { kind: "ref", id: "count" },
          ],
        },
        store,
      ),
    ).toBe("Count=3");

    expect(
      evaluateExpr(
        {
          kind: "op",
          op: "if",
          args: [
            { kind: "ref", id: "active" },
            { kind: "lit", value: "yes" },
            { kind: "lit", value: "no" },
          ],
        },
        store,
      ),
    ).toBe("yes");
  });

  it("rejects unknown operators and expressions", () => {
    const store = new SignalStore();
    store.init({});

    expect(() =>
      evaluateExpr(
        { kind: "op", op: "eval", args: [{ kind: "lit", value: "alert(1)" }] },
        store,
      ),
    ).toThrow(/Unsupported reactive operator/);
  });

  it("executes client actions locally (set_signal, toggle_signal, batch, toggle_theme)", () => {
    const store = new SignalStore();
    store.init({ count: 0, open: false, text: "" });
    let themeToggles = 0;

    executeClientAction(
      {
        kind: "batch",
        actions: [
          {
            kind: "set_signal",
            id: "count",
            value: {
              kind: "op",
              op: "+",
              args: [
                { kind: "ref", id: "count" },
                { kind: "lit", value: 4 },
              ],
            },
          },
          { kind: "toggle_signal", id: "open" },
          { kind: "set_signal", id: "text", value: { kind: "event_value" } },
          { kind: "toggle_theme" },
        ],
      },
      store,
      () => {
        themeToggles += 1;
      },
      "hello",
    );

    expect(store.get("count")).toBe(4);
    expect(store.get("open")).toBe(true);
    expect(store.get("text")).toBe("hello");
    expect(themeToggles).toBe(1);
  });
});
