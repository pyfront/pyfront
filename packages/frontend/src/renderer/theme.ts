export type ThemeMode = "light" | "dark";

const THEME_STORAGE_KEY = "pyfront-theme";

export function applyInitialTheme(
  serverTheme: ThemeMode,
  tokens: Record<string, string>,
): ThemeMode {
  let mode: ThemeMode = serverTheme;
  try {
    const stored = window.localStorage.getItem(THEME_STORAGE_KEY);
    if (stored === "light" || stored === "dark") {
      mode = stored;
    }
  } catch {
    // Ignore storage access errors in restricted frames.
  }
  document.documentElement.dataset.pfTheme = mode;
  for (const [k, v] of Object.entries(tokens)) {
    if (k.startsWith("--")) {
      document.documentElement.style.setProperty(k, v);
    }
  }
  return mode;
}

export function toggleThemeMode(): ThemeMode {
  const current = document.documentElement.dataset.pfTheme === "dark" ? "dark" : "light";
  const next: ThemeMode = current === "dark" ? "light" : "dark";
  document.documentElement.dataset.pfTheme = next;
  try {
    window.localStorage.setItem(THEME_STORAGE_KEY, next);
  } catch {
    // Ignore storage errors.
  }
  return next;
}
