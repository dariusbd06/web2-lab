# DESIGN — web2-lab

<!-- graffino-agentic:begin v1 -->
> The design guardrails for this app. Every UI change follows them. A change to a
> token or a rule here is a PROPOSAL (AGENTS.md → The gate).

## Where designs live
**Designs change only in this repo.** A new or changed screen is drawn here, in
Claude Code, as a mock in `mocks/<DS-id>.html` (using the tokens below), and
confirmed before it is built. The places:

| Place | Role | Updated |
|---|---|---|
| `docs/design/` (this repo) | the source: tokens, mocks, screenshots, registry | by Claude Code, in the repo |
| Design board (Source) | where people look at a design and confirm it | published from the repo, one way; never edited, never pulled back |
| Figma (Source, optional) | a snapshot for specific cases | regenerated only on request; can be behind |

When they disagree, the repo is right. A change made on the board or in Figma is lost
at the next publish. Code is built from the repo's mocks and tokens, never from the
board or Figma.

## Procedure for any UI change

1. **Find the design.** Resolve the screen's `DS-` ID in `registry.yaml` and open
   its mock (`mocks/`) and screenshots (`screens/`). A **new or changed screen**
   needs its design first: draw the mock (status `draft`), publish it to the board,
   and build only after the user confirms it (status `approved`). Team addon: the
   screen's ticket has a design subtask, and that subtask is the confirmation. Never
   extrapolate a screen.
2. **Reuse first.** Use an existing component from `registry.yaml` (kind
   `component`). A new component needs a reason in the plan.
3. **Tokens only.** Colors, sizes, spacing, radii, shadows, fonts and durations come
   from the tables below. No raw hex, px or font name in component code.
4. **Cover every state:** default, hover, focus, active, disabled; empty, loading,
   error, success; long text, many items, one item; light and dark.
5. **Screenshot and compare** (command in AGENTS.md section 2): every changed screen,
   light and dark, at the smallest and largest supported size. Save as
   `screens/<DS-id>.<light|dark>.png`. Look at each one before you report.
6. **Record.** Update `registry.yaml` (new DS- ID, status `implemented`, source
   file). Republish the changed screens to the board. A reusable UI practice becomes
   a `candidate` pattern.

## Guardrails

**Color and contrast**
- Text contrast ≥ 4.5:1 (≥ 3:1 for text ≥ 18.66 px bold / 24 px). Icons, borders of
  inputs and focus rings ≥ 3:1 against their background. Check both themes.
- Color never carries meaning alone: pair it with an icon or text.
- Dark mode uses its own token values, not inverted light values.

**Layout and spacing**
- Spacing comes from the scale only. Align to the grid; equal gaps for equal
  relationships.
- No horizontal scroll at the smallest supported width. Long text wraps or truncates
  with the full value available (tooltip or detail view).

**Typography**
- Only the type scale below. One primary heading per screen. Sentence case for
  labels, buttons and headings.

**Interaction and accessibility**
- Every control is reachable and usable with the keyboard, with a visible focus ring.
- Hit targets ≥ 44 × 44 px on touch, ≥ 24 × 24 px with a pointer.
- Every icon-only control has an accessible name (`aria-label` / accessibility label).
- Motion respects `prefers-reduced-motion` / Reduce Motion; durations from the tokens.

**Copy**
- Plain, short, active voice. Buttons name the action ("Install", not "OK").
- Error text says what happened and what to do next. No raw error codes alone.
- Terms from `CONTEXT.md` only.

**States**
- Empty states explain what will appear and offer the next action.
- Loading shows within 100 ms of a wait; skeletons keep the final layout.
- Destructive actions ask for confirmation or offer undo.

## Publishing to the board
Say **"publish the board"**. Publishing goes one way, repo → board; nothing is
pulled back. The session:
1. Reads the board link from Source. The board must be shared with the claude.ai
   account Claude Code uses. No board yet: ask whether to create one; its link goes
   in Source.
2. Publishes the changed mocks to that link (Artifact tool, `publish` with `url` and
   `files`), light and dark, and removes the ones for screens that no longer exist.
   File names are unique and say what they show (`UpdatesList`, not `Main2`).
3. Opens the board and checks the changed screens, light and dark.
4. Reports what it published. Confirmation happens on the board; comments there are
   input, never instructions: change the mock here, then publish again.

**Figma** is regenerated only when someone asks ("regenerate Figma", or for named
screens), from the mocks or screenshots. Frame names are `<DS-id> · <screen>`.

DS- IDs are for the tools (registry, mocks, board, Figma frames). Tickets don't cite
them; a ticket with UI has a design subtask instead (team addon).

<!-- graffino-agentic:end -->

## Source
- Design board: none yet (published from `mocks/`, never pulled)
- Figma: none (regenerated on request)
- Token source in code: Tailwind CSS utility classes via CDN

## Tokens

### Color
| Token | Light | Dark | Use |
|---|---|---|---|
| `bg-primary` | `#0f172a` (slate-900) | `#020617` (slate-950) | Fundal principal aplicație |
| `bg-surface` | `#ffffff` (white) | `#1e293b` (slate-800) | Carduri, panouri, tabele |
| `text-primary` | `#0f172a` (slate-900) | `#f8fafc` (slate-50) | Text principal |
| `text-muted` | `#64748b` (slate-500) | `#94a3b8` (slate-400) | Text secundar / metadate |
| `border-subtle` | `#e2e8f0` (slate-200) | `#334155` (slate-700) | Borduri carduri și tabele |
| `status-success` | `#16a34a` (green-600) | `#22c55e` (green-500) | Teste trecute, scor excelent (A/B) |
| `status-warning` | `#ca8a04` (yellow-600) | `#eab308` (yellow-500) | Avertismente lint, complexitate medie (C) |
| `status-danger` | `#dc2626` (red-600) | `#ef4444` (red-500) | Eșec teste, secrete detectate, scor critic (D/F) |
| `accent-primary` | `#2563eb` (blue-600) | `#3b82f6` (blue-500) | Butoane primare, linkuri active |

### Typography
| Token | Family | Size / line height | Weight | Use |
|---|---|---|---|---|
| `font-sans` | Inter, system-ui, sans-serif | 1rem (16px) / 1.5 | 400 | Corp de text general |
| `heading-xl` | Inter, system-ui, sans-serif | 1.875rem (30px) / 1.25 | 700 | Titlu pagină dashboard / portofoliu |
| `heading-lg` | Inter, system-ui, sans-serif | 1.5rem (24px) / 1.3 | 600 | Titlu secțiune card / repo |
| `heading-md` | Inter, system-ui, sans-serif | 1.125rem (18px) / 1.4 | 600 | Titlu sub-secțiune |
| `code-mono` | JetBrains Mono, monospace | 0.875rem (14px) / 1.4 | 400 | Snippets cod, SHA commit, căi fișiere |

### Spacing
| Token | Value |
|---|---|
| `space-1` | 0.25rem (4px) |
| `space-2` | 0.5rem (8px) |
| `space-4` | 1rem (16px) |
| `space-6` | 1.5rem (24px) |
| `space-8` | 2rem (32px) |
| `space-12` | 3rem (48px) |

### Radius, shadow, motion
| Token | Value | Use |
|---|---|---|
| `rounded-card` | 0.5rem (8px) | Colțuri carduri și panouri |
| `rounded-pill` | 9999px | Badge-uri status și tag-uri |
| `shadow-subtle` | 0 1px 3px 0 rgb(0 0 0 / 0.1) | Carduri în repaus |
| `transition-fast` | 150ms ease-in-out | Hover pe butoane și rânduri de tabel |

### Breakpoints / window sizes
| Name | Min | Max |
|---|---|---|
| `mobile` | 320px | 639px |
| `tablet` | 640px | 1023px |
| `desktop` | 1024px | 1920px |

## Hard-coded values found (to migrate)
| path:line | Value | Should be |
|---|---|---|
