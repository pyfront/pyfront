export type ExprNode =
  | { kind: "lit"; value: unknown }
  | { kind: "ref"; id: string }
  | { kind: "event_value" }
  | { kind: "concat"; parts: ExprNode[] }
  | { kind: "op"; op: string; args: ExprNode[] };

export interface WrappedExpr {
  __pf_expr__: ExprNode;
}

export type ClientAction =
  | { kind: "set_signal"; id: string; value: ExprNode }
  | { kind: "toggle_signal"; id: string }
  | { kind: "toggle_theme" }
  | { kind: "batch"; actions: ClientAction[] };

export interface ServerActionDescriptor {
  kind: "server";
  handler_id: string;
  read: string[];
}

export type ActionBinding =
  | ClientAction
  | ServerActionDescriptor
  | Array<ClientAction | ServerActionDescriptor>;

export type SerializedChild = SerializedElement | WrappedExpr | string;

export interface SerializedElement {
  id: string;
  type: string;
  props: Record<string, unknown>;
  events: Record<string, ActionBinding>;
  children: SerializedChild[];
  slots?: Record<string, SerializedElement>;
}

export interface BootstrapPayload {
  v: 1;
  session_id: string;
  session_token: string;
  path: string;
  title: string;
  theme: "light" | "dark";
  theme_tokens: Record<string, string>;
  signals: Record<string, unknown>;
  tree: SerializedElement;
}

export type PatchOp =
  | { op: "set_signal"; id: string; value: unknown }
  | { op: "set_prop"; node_id: string; prop: string; value: unknown }
  | { op: "set_text"; node_id: string; value: string }
  | { op: "replace_node"; node_id: string; node: SerializedElement }
  | { op: "insert_child"; parent_id: string; index: number; node: SerializedElement }
  | { op: "remove_child"; node_id: string };

export type ServerMessage =
  | { v: 1; type: "patch"; request_id?: string; ops: PatchOp[] }
  | { v: 1; type: "error"; request_id?: string; code: string; message: string; recoverable: boolean }
  | { v: 1; type: "pong"; ts?: number };
