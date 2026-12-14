import type { ClientAction, ExprNode, WrappedExpr } from "../protocol/types";
import type { SignalStore } from "./store";

export function isWrappedExpr(val: unknown): val is WrappedExpr {
  return (
    typeof val === "object" &&
    val !== null &&
    "__pf_expr__" in val &&
    typeof (val as WrappedExpr).__pf_expr__ === "object"
  );
}

export function evaluateExpr(
  node: ExprNode,
  store: SignalStore,
  eventValue?: unknown,
): unknown {
  switch (node.kind) {
    case "lit":
      return node.value;
    case "ref":
      return store.get(node.id);
    case "event_value":
      return eventValue;
    case "concat":
      return node.parts
        .map((part) => {
          const v = evaluateExpr(part, store, eventValue);
          return v === null || v === undefined ? "" : String(v);
        })
        .join("");
    case "op":
      return evaluateOp(node.op, node.args, store, eventValue);
    default:
      throw new Error(`Unsupported expression kind: ${(node as { kind?: unknown }).kind}`);
  }
}

function toNum(v: unknown): number {
  const n = Number(v);
  return Number.isNaN(n) ? 0 : n;
}

function evaluateOp(
  op: string,
  args: ExprNode[],
  store: SignalStore,
  eventValue?: unknown,
): unknown {
  switch (op) {
    case "+": {
      const a = evaluateExpr(args[0], store, eventValue);
      const b = evaluateExpr(args[1], store, eventValue);
      if (typeof a === "string" || typeof b === "string") {
        return `${a ?? ""}${b ?? ""}`;
      }
      return toNum(a) + toNum(b);
    }
    case "-":
      return toNum(evaluateExpr(args[0], store, eventValue)) - toNum(evaluateExpr(args[1], store, eventValue));
    case "*":
      return toNum(evaluateExpr(args[0], store, eventValue)) * toNum(evaluateExpr(args[1], store, eventValue));
    case "/": {
      const denom = toNum(evaluateExpr(args[1], store, eventValue));
      return denom === 0 ? 0 : toNum(evaluateExpr(args[0], store, eventValue)) / denom;
    }
    case "==":
      return evaluateExpr(args[0], store, eventValue) === evaluateExpr(args[1], store, eventValue);
    case "!=":
      return evaluateExpr(args[0], store, eventValue) !== evaluateExpr(args[1], store, eventValue);
    case "<":
      return toNum(evaluateExpr(args[0], store, eventValue)) < toNum(evaluateExpr(args[1], store, eventValue));
    case "<=":
      return toNum(evaluateExpr(args[0], store, eventValue)) <= toNum(evaluateExpr(args[1], store, eventValue));
    case ">":
      return toNum(evaluateExpr(args[0], store, eventValue)) > toNum(evaluateExpr(args[1], store, eventValue));
    case ">=":
      return toNum(evaluateExpr(args[0], store, eventValue)) >= toNum(evaluateExpr(args[1], store, eventValue));
    case "and":
      return Boolean(evaluateExpr(args[0], store, eventValue)) && Boolean(evaluateExpr(args[1], store, eventValue));
    case "or":
      return Boolean(evaluateExpr(args[0], store, eventValue)) || Boolean(evaluateExpr(args[1], store, eventValue));
    case "not":
      return !Boolean(evaluateExpr(args[0], store, eventValue));
    case "if":
      return Boolean(evaluateExpr(args[0], store, eventValue))
        ? evaluateExpr(args[1], store, eventValue)
        : evaluateExpr(args[2], store, eventValue);
    default:
      throw new Error(`Unsupported reactive operator: ${op}`);
  }
}

export function resolveProp<T = unknown>(
  raw: unknown,
  store: SignalStore,
  eventValue?: unknown,
): T {
  if (isWrappedExpr(raw)) {
    return evaluateExpr(raw.__pf_expr__, store, eventValue) as T;
  }
  return raw as T;
}

export function executeClientAction(
  action: ClientAction,
  store: SignalStore,
  onToggleTheme: () => void,
  eventValue?: unknown,
): void {
  switch (action.kind) {
    case "set_signal": {
      const next = evaluateExpr(action.value, store, eventValue);
      store.set(action.id, next);
      return;
    }
    case "toggle_signal":
      store.toggle(action.id);
      return;
    case "toggle_theme":
      onToggleTheme();
      return;
    case "batch":
      store.batch(() => {
        for (const sub of action.actions) {
          executeClientAction(sub, store, onToggleTheme, eventValue);
        }
      });
      return;
    default:
      throw new Error(`Unsupported client action: ${(action as { kind?: unknown }).kind}`);
  }
}
