import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/components.css";

import { ErrorBoundary, Show, createSignal } from "solid-js";
import { render } from "solid-js/web";
import { PyFrontClient, type ClientMetrics } from "./protocol/client";
import type { BootstrapPayload } from "./protocol/types";
import { SignalStore } from "./reactive/store";
import { NodeView, type RenderContext } from "./renderer/NodeRenderer";
import { applyInitialTheme, toggleThemeMode } from "./renderer/theme";
import { TreeStore } from "./renderer/treeStore";

declare global {
  interface Window {
    __PYFRONT_DEBUG__?: {
      sessionId: string;
      metrics: ClientMetrics;
      getSignal: (id: string) => unknown;
    };
  }
}

async function mountApp(): Promise<void> {
  const rootEl = document.getElementById("pf-root");
  if (!rootEl) return;

  const bootstrapMeta = document.querySelector<HTMLMetaElement>('meta[name="pf-bootstrap"]');
  const bootstrapBase = bootstrapMeta?.content || "/_pyfront/bootstrap";
  const path = `${window.location.pathname}${window.location.search}`;

  const resp = await fetch(`${bootstrapBase}?path=${encodeURIComponent(path)}`, {
    headers: { Accept: "application/json" },
  });
  if (!resp.ok) {
    rootEl.textContent = `Failed to load PyFront application (HTTP ${resp.status}).`;
    return;
  }

  const data = (await resp.json()) as BootstrapPayload;
  if (data.title) {
    document.title = data.title;
  }

  applyInitialTheme(data.theme, data.theme_tokens || {});

  const signals = new SignalStore();
  signals.init(data.signals);

  const tree = new TreeStore();
  tree.init(data.tree);

  const [errorBanner, setErrorBanner] = createSignal<string | null>(null);

  const client = new PyFrontClient({
    sessionId: data.session_id,
    sessionToken: data.session_token,
    onPatch: (ops) => {
      setErrorBanner(null);
      tree.applyPatches(ops, signals);
    },
    onError: (code, message) => {
      setErrorBanner(`${code}: ${message}`);
    },
  });

  client.connect();

  const ctx: RenderContext = {
    signals,
    tree,
    client,
    onToggleTheme: () => {
      toggleThemeMode();
    },
  };

  window.__PYFRONT_DEBUG__ = {
    sessionId: data.session_id,
    metrics: client.metrics,
    getSignal: (id: string) => signals.get(id),
  };

  render(
    () => (
      <ErrorBoundary
        fallback={(err) => (
          <div class="pf-error-banner" role="alert">
            Runtime error: {String(err)}
          </div>
        )}
      >
        <Show when={errorBanner()}>
          {(msg) => (
            <div class="pf-error-banner" role="alert">
              {msg()}
            </div>
          )}
        </Show>
        <NodeView nodeId={tree.rootId} ctx={ctx} />
      </ErrorBoundary>
    ),
    rootEl,
  );
}

void mountApp();
