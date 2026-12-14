import { For, Show as SolidShow, createMemo, type JSX } from "solid-js";
import type { PyFrontClient } from "../protocol/client";
import type { ActionBinding, SerializedChild, SerializedElement } from "../protocol/types";
import { executeClientAction, isWrappedExpr, resolveProp } from "../reactive/evaluator";
import type { SignalStore } from "../reactive/store";
import { isSerializedElement, type TreeStore } from "./treeStore";

export interface RenderContext {
  signals: SignalStore;
  tree: TreeStore;
  client: PyFrontClient;
  onToggleTheme: () => void;
}

const UNSAFE_CSS_RE = /(javascript:|expression\s*\(|behavior\s*:|@import|<\/style)/i;

function sanitizeStyle(raw: unknown): JSX.CSSProperties | undefined {
  if (!raw || typeof raw !== "object") return undefined;
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(raw as Record<string, unknown>)) {
    const val = String(v);
    if (!UNSAFE_CSS_RE.test(val)) {
      out[k] = val;
    }
  }
  return out as JSX.CSSProperties;
}

function dispatchAction(
  binding: ActionBinding | undefined,
  ctx: RenderContext,
  eventInfo: { name: string; target_id: string; value: unknown },
): void {
  if (!binding) return;
  const list = Array.isArray(binding) ? binding : [binding];
  for (const item of list) {
    if (item.kind === "server") {
      const snapshot = ctx.signals.snapshot(item.read);
      ctx.client.sendEvent(item.handler_id, eventInfo, snapshot);
    } else {
      executeClientAction(item, ctx.signals, ctx.onToggleTheme, eventInfo.value);
    }
  }
}

function renderChild(child: SerializedChild, ctx: RenderContext): JSX.Element {
  if (isSerializedElement(child)) {
    return <NodeView nodeId={child.id} ctx={ctx} />;
  }
  if (isWrappedExpr(child)) {
    return <>{String(resolveProp(child, ctx.signals) ?? "")}</>;
  }
  return <>{String(child)}</>;
}

function renderChildren(node: () => SerializedElement, ctx: RenderContext): JSX.Element {
  return <For each={node().children}>{(child) => renderChild(child, ctx)}</For>;
}

export function NodeView(props: { nodeId: string; ctx: RenderContext }): JSX.Element {
  const accessor = props.ctx.tree.getNode(props.nodeId);
  if (!accessor) return null;

  const node = accessor;
  const p = (key: string, fallback?: unknown) =>
    resolveProp(node().props[key] ?? fallback, props.ctx.signals);
  const baseClass = (defaultCls: string) => {
    const custom = node().props.class_name;
    return custom ? `${defaultCls} ${String(custom)}` : defaultCls;
  };
  const testId = () => {
    const t = node().props.test_id;
    return t ? String(t) : undefined;
  };
  const customStyle = () => sanitizeStyle(node().props.style);

  const kind = () => node().type;

  return (
    <>
      {(() => {
        switch (kind()) {
          case "Page": {
            const maxW = () => String(p("max_width", "1120px"));
            const pad = () => String(p("padding", "lg"));
            return (
              <main
                class={baseClass(`pf-page pf-pad-${pad()}`)}
                style={{ "--pf-page-max-width": maxW(), ...customStyle() } as JSX.CSSProperties}
                data-testid={testId()}
                data-pf-id={node().id}
              >
                <div class="pf-page-inner">{renderChildren(node, props.ctx)}</div>
              </main>
            );
          }
          case "Container": {
            const maxW = () => String(p("max_width", "1120px"));
            const pad = () => String(p("padding", "md"));
            return (
              <div
                class={baseClass(`pf-container pf-pad-${pad()}`)}
                style={{ "max-width": maxW(), ...customStyle() }}
                data-testid={testId()}
                data-pf-id={node().id}
              >
                {renderChildren(node, props.ctx)}
              </div>
            );
          }
          case "Card": {
            const pad = () => String(p("padding", "lg"));
            const gap = () => String(p("gap", "md"));
            const variant = () => String(p("variant", "default"));
            return (
              <section
                class={baseClass(`pf-card pf-card-${variant()} pf-pad-${pad()} pf-gap-${gap()}`)}
                style={customStyle()}
                data-testid={testId()}
                data-pf-id={node().id}
              >
                {renderChildren(node, props.ctx)}
              </section>
            );
          }
          case "Column": {
            const gap = () => String(p("gap", "md"));
            const align = () => String(p("align", "stretch"));
            const justify = () => String(p("justify", "start"));
            return (
              <div
                class={baseClass(
                  `pf-col pf-gap-${gap()} pf-align-${align()} pf-justify-${justify()}`,
                )}
                style={customStyle()}
                data-testid={testId()}
                data-pf-id={node().id}
              >
                {renderChildren(node, props.ctx)}
              </div>
            );
          }
          case "Row": {
            const gap = () => String(p("gap", "md"));
            const align = () => String(p("align", "center"));
            const justify = () => String(p("justify", "start"));
            const wrap = () => Boolean(p("wrap", true));
            return (
              <div
                class={baseClass(
                  `pf-row pf-gap-${gap()} pf-align-${align()} pf-justify-${justify()} ${
                    wrap() ? "pf-wrap" : "pf-nowrap"
                  }`,
                )}
                style={customStyle()}
                data-testid={testId()}
                data-pf-id={node().id}
              >
                {renderChildren(node, props.ctx)}
              </div>
            );
          }
          case "Stack": {
            const dir = () => (p("direction", "vertical") === "horizontal" ? "row" : "col");
            const gap = () => String(p("gap", "md"));
            const align = () => String(p("align", "stretch"));
            const justify = () => String(p("justify", "start"));
            return (
              <div
                class={baseClass(
                  `pf-${dir()} pf-gap-${gap()} pf-align-${align()} pf-justify-${justify()}`,
                )}
                style={customStyle()}
                data-testid={testId()}
                data-pf-id={node().id}
              >
                {renderChildren(node, props.ctx)}
              </div>
            );
          }
          case "Heading": {
            const level = () => Number(p("level", 1));
            const childrenEl = () => renderChildren(node, props.ctx);
            const cls = () => baseClass(`pf-heading pf-h${level()}`);
            return (
              <>
                {(() => {
                  switch (level()) {
                    case 1:
                      return <h1 class={cls()} style={customStyle()} data-testid={testId()} data-pf-id={node().id}>{childrenEl()}</h1>;
                    case 2:
                      return <h2 class={cls()} style={customStyle()} data-testid={testId()} data-pf-id={node().id}>{childrenEl()}</h2>;
                    case 3:
                      return <h3 class={cls()} style={customStyle()} data-testid={testId()} data-pf-id={node().id}>{childrenEl()}</h3>;
                    case 4:
                      return <h4 class={cls()} style={customStyle()} data-testid={testId()} data-pf-id={node().id}>{childrenEl()}</h4>;
                    case 5:
                      return <h5 class={cls()} style={customStyle()} data-testid={testId()} data-pf-id={node().id}>{childrenEl()}</h5>;
                    default:
                      return <h6 class={cls()} style={customStyle()} data-testid={testId()} data-pf-id={node().id}>{childrenEl()}</h6>;
                  }
                })()}
              </>
            );
          }
          case "Text": {
            const muted = () => Boolean(p("muted", false));
            const size = () => String(p("size", "md"));
            const tag = () => String(p("as", "p"));
            const cls = () =>
              baseClass(`pf-text pf-text-${size()}${muted() ? " pf-text-muted" : ""}`);
            const content = () => renderChildren(node, props.ctx);
            if (tag() === "span") {
              return <span class={cls()} style={customStyle()} data-testid={testId()} data-pf-id={node().id}>{content()}</span>;
            }
            if (tag() === "code") {
              return <code class={cls()} style={customStyle()} data-testid={testId()} data-pf-id={node().id}>{content()}</code>;
            }
            return <p class={cls()} style={customStyle()} data-testid={testId()} data-pf-id={node().id}>{content()}</p>;
          }
          case "Button": {
            const variant = () => String(p("variant", "primary"));
            const disabled = () => Boolean(p("disabled", false));
            const ariaLabel = () => {
              const v = p("aria_label");
              return v ? String(v) : undefined;
            };
            return (
              <button
                type="button"
                class={baseClass(`pf-btn pf-btn-${variant()}`)}
                disabled={disabled()}
                aria-label={ariaLabel()}
                style={customStyle()}
                data-testid={testId()}
                data-pf-id={node().id}
                onClick={() =>
                  dispatchAction(node().events.click, props.ctx, {
                    name: "click",
                    target_id: node().id,
                    value: null,
                  })
                }
              >
                {renderChildren(node, props.ctx)}
              </button>
            );
          }
          case "Input": {
            const inputId = `${node().id}-input`;
            const errorId = `${node().id}-error`;
            const label = () => {
              const v = p("label");
              return v ? String(v) : "";
            };
            const placeholder = () => String(p("placeholder", ""));
            const inputType = () => String(p("input_type", "text"));
            const val = createMemo(() => String(p("value", "") ?? ""));
            const disabled = () => Boolean(p("disabled", false));
            const errMsg = () => {
              const e = p("error");
              return e ? String(e) : "";
            };
            return (
              <div class={baseClass("pf-field")} style={customStyle()} data-pf-id={node().id}>
                <SolidShow when={label().length > 0}>
                  <label class="pf-label" for={inputId}>
                    {label()}
                  </label>
                </SolidShow>
                <input
                  id={inputId}
                  class={`pf-input${errMsg() ? " pf-input-error" : ""}`}
                  type={inputType()}
                  placeholder={placeholder()}
                  value={val()}
                  disabled={disabled()}
                  aria-invalid={errMsg() ? "true" : undefined}
                  aria-describedby={errMsg() ? errorId : undefined}
                  data-testid={testId()}
                  onInput={(ev) =>
                    dispatchAction(node().events.input, props.ctx, {
                      name: "input",
                      target_id: node().id,
                      value: ev.currentTarget.value,
                    })
                  }
                  onChange={(ev) =>
                    dispatchAction(node().events.change, props.ctx, {
                      name: "change",
                      target_id: node().id,
                      value: ev.currentTarget.value,
                    })
                  }
                />
                <SolidShow when={errMsg().length > 0}>
                  <p id={errorId} class="pf-field-error" role="alert">
                    {errMsg()}
                  </p>
                </SolidShow>
              </div>
            );
          }
          case "Show": {
            const whenCond = () => Boolean(p("when", false));
            const fallbackNode = () => node().slots?.fallback;
            return (
              <SolidShow
                when={whenCond()}
                fallback={
                  fallbackNode() ? <NodeView nodeId={fallbackNode()!.id} ctx={props.ctx} /> : undefined
                }
              >
                {renderChildren(node, props.ctx)}
              </SolidShow>
            );
          }
          default:
            return (
              <div class="pf-unknown" data-pf-type={kind()} data-pf-id={node().id}>
                {renderChildren(node, props.ctx)}
              </div>
            );
        }
      })()}
    </>
  );
}
