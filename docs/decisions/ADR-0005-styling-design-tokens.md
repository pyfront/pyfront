# ADR-0005: Styling Architecture & Design Token System

**Status:** Accepted (Phase 0)\
**Date:** 2026-12-12

## Context
Developers using Python UI frameworks often struggle either with rigid, opinionated widget themes (Material/Quasar lookalikes that are painful to restyle) or unstyled primitives requiring heavy CSS/Tailwind toolchains. PyFront needs a polished default light/dark aesthetic that requires zero CSS build tooling for Python users while allowing clean customization.

## Options Evaluated
1. **Runtime Tailwind / JIT CSS Generator in Browser**
   - *Pros:* Arbitrary utility classes.
   - *Cons:* Ships a large JS parser/runtime to the browser or requires Node.js Tailwind CLI at user build time.
2. **Third-Party React/Vue UI Kit (MUI, Quasar, AntD)**
   - *Pros:* Many widgets immediately.
   - *Cons:* Heavy bundle size, strong visual lock-in, poor fit with SolidJS without wrapper overhead.
3. **CSS Custom Properties (Design Tokens) + Semantic Component CSS**
   - *Pros:* Zero runtime JS overhead, native browser cascade, instant theme switching (`data-pf-theme="light" | "dark"`), full accessibility control (focus rings, contrast, `prefers-reduced-motion`), and seamless overrides via CSS variables or custom stylesheets.
   - *Cons:* PyFront authors must maintain clean, accessible component CSS directly (incremental across phases).

## Decision
Build PyFront's styling system on **CSS Custom Properties (Design Tokens)** with a layered semantic stylesheet (`tokens.css` + `base.css` + `components.css`) bundled in the frontend runtime:

- **Token categories:** Colors (`--pf-bg`, `--pf-surface`, `--pf-surface-elevated`, `--pf-text`, `--pf-text-muted`, `--pf-accent`, `--pf-border`, `--pf-danger`, `--pf-success`), typography (`--pf-font-sans`, `--pf-font-mono`, `--pf-text-*`), spacing scale (`--pf-space-1`..`12`), radii (`--pf-radius-*`), shadows (`--pf-shadow-*`), and transitions.
- **Themes:** Built-in polished `light` and `dark` themes controlled via `data-pf-theme` on `<html>`, customizable via `pf.Theme(...)` or user CSS files.
- **Component Styling:** Layout props (`gap`, `padding`, `align`, `justify`, `width`, `max_width`, `variant`) map to clean CSS classes/custom properties; arbitrary `style={...}` and `class_name="..."` escape hatches remain available with CSS property sanitization on inline styles.

## Consequences
- Theme switching is instantaneous and purely client-side (`pf.toggle_theme()`).
- Base CSS footprint remains compact (target < 10 kB gzipped in Phase 1).
- Accessibility attributes (contrast ratios, `:focus-visible` outlines, reduced-motion media queries) are owned directly by PyFront without fighting third-party widget overrides.

## Re-evaluation Trigger
Re-evaluate offering an optional Tailwind CSS integration plugin in Phase 3+ for advanced users who explicitly opt into a Node-based frontend extension pipeline.
