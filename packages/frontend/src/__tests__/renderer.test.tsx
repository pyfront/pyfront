import { describe, expect, it } from "vitest";
import { render } from "solid-js/web";
import { SignalStore } from "../reactive/store";
import { NodeView, type RenderContext } from "../renderer/NodeRenderer";
import { TreeStore } from "../renderer/treeStore";
import type { PyFrontClient } from "../protocol/client";

describe("TreeStore and NodeRenderer", () => {
  it("renders serialized element tree and applies targeted patches locally", () => {
    const signals = new SignalStore();
    signals.init({ count: 1, visible: false });

    const tree = new TreeStore();
    tree.init({
      id: "pf-0",
      type: "Page",
      props: {},
      events: {},
      children: [
        {
          id: "pf-0.0",
          type: "Text",
          props: { test_id: "counter-text" },
          events: {},
          children: [
            "Clicks: ",
            { __pf_expr__: { kind: "ref", id: "count" } },
          ],
        },
        {
          id: "pf-0.1",
          type: "Button",
          props: { test_id: "inc-btn" },
          events: {
            click: {
              kind: "set_signal",
              id: "count",
              value: {
                kind: "op",
                op: "+",
                args: [
                  { kind: "ref", id: "count" },
                  { kind: "lit", value: 1 },
                ],
              },
            },
          },
          children: ["+1"],
        },
        {
          id: "pf-0.2",
          type: "Show",
          props: { when: { __pf_expr__: { kind: "ref", id: "visible" } } },
          events: {},
          children: [
            {
              id: "pf-0.2.0",
              type: "Text",
              props: { test_id: "secret-panel" },
              events: {},
              children: ["Revealed"],
            },
          ],
        },
      ],
    });

    const fakeClient = {
      sendEvent: () => {
        throw new Error("Should not call server for local actions");
      },
    } as unknown as PyFrontClient;

    const ctx: RenderContext = {
      signals,
      tree,
      client: fakeClient,
      onToggleTheme: () => {},
    };

    const container = document.createElement("div");
    document.body.appendChild(container);
    const dispose = render(() => <NodeView nodeId="pf-0" ctx={ctx} />, container);

    const counterEl = container.querySelector('[data-testid="counter-text"]');
    const btnEl = container.querySelector<HTMLButtonElement>('[data-testid="inc-btn"]');

    expect(counterEl?.textContent).toBe("Clicks: 1");
    expect(container.querySelector('[data-testid="secret-panel"]')).toBeNull();

    btnEl?.click();
    expect(counterEl?.textContent).toBe("Clicks: 2");

    tree.applyPatches([{ op: "set_signal", id: "visible", value: true }], signals);
    expect(container.querySelector('[data-testid="secret-panel"]')?.textContent).toBe("Revealed");

    tree.applyPatches([{ op: "set_text", node_id: "pf-0.2.0", value: "Patched!" }], signals);
    expect(container.querySelector('[data-testid="secret-panel"]')?.textContent).toBe("Patched!");

    dispose();
    container.remove();
  });
});
