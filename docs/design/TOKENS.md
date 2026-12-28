# Design Tokens

## Naming

Runtime code uses semantic names. Galaxy Local Engine uses high-contrast dark graphite and light-gray native desktop palettes with one restrained blue action accent; status colors are semantic only. The native EXE is the canonical product surface.

## Color

Canonical native Desktop palette mapping (runtime key, dark, light, existing runtime alias).

Default mode: `dark`. Light-gray is the supported alternative; the user’s saved choice takes effect on reopening the workbench. Both are first-class surfaces, not separate layouts.

| Runtime semantic key | Dark | Light | Existing runtime alias |
| --- | --- | --- | --- |
| `bg` | `#0E1116` | `#E8ECF1` | `BG` |
| `surface` | `#141922` | `#F8FAFC` | `PANEL` |
| `surface_raised` | `#1A2130` | `#F0F3F7` | `PANEL_2` |
| `surface_elevated` | `#202A3A` | `#FFFFFF` | `PANEL_3` |
| `border` | `#334052` | `#778598` | `BORDER` |
| `border_subtle` | `#273241` | `#D1D9E4` | `BORDER_SOFT` |
| `text_primary` | `#F7F9FC` | `#172233` | `TEXT` |
| `text_secondary` | `#C2CAD6` | `#38475A` | `MUTED` |
| `text_subtle` | `#8F9AAA` | `#58687A` | `SUBTLE` |
| `accent` | `#4F7DFF` | `#285BC1` | `ACCENT` |
| `accent_hover` | `#6C94FF` | `#214DA8` | `ACCENT_HOVER` |
| `info` | `#7AB8E8` | `#245D91` | `CYAN` |
| `success` | `#65BE92` | `#1D7751` | `SUCCESS` |
| `warning` | `#D9A85F` | `#805710` | `WARNING` |
| `danger` | `#E27676` | `#AD3C46` | `DANGER` |
| `danger_hover` | `#EB8989` | `#963039` | `DANGER_HOVER` |
| `focus` | `#8EACFF` | `#2557C5` | `FOCUS` |
| `danger_contrast` | `#2A1013` | `#FFFFFF` | — |
| `secondary_hover` | `#273244` | `#E3EAF4` | — |
| `on_accent` | `#FFFFFF` | `#FFFFFF` | — |
| `button_primary` | `#285BC1` | `#285BC1` | — |
| `button_primary_hover` | `#3468C9` | `#214DA8` | — |
| `button_danger` | `#49252C` | `#FDE9EC` | — |
| `button_danger_hover` | `#5B2B33` | `#F7DDE1` | — |
| `button_danger_text` | `#F2B1B7` | `#992D3B` | — |
| `button_disabled` | `#1A2130` | `#E6EBF1` | — |
| `scroll_thumb` | `#64758A` | `#708198` | — |
| `scroll_thumb_hover` | `#8699AF` | `#596A83` | — |
| `button_primary_text` | `#F7F9FC` | `#FFFFFF` | — |
| `checkmark` | `#F7F9FC` | `#FFFFFF` | — |
| `media_preview` | `#111827` | `#111827` | — |
| `media_preview_text` | `#8F9AAA` | `#AFC1D6` | — |
| `selection_fill` | `#202A3A` | `#285BC1` | — |
| `selection_text` | `#F7F9FC` | `#FFFFFF` | — |

Rules:
- Primary text/body contrast takes priority over brand color.
- Accent is reserved for current/focused/primary action; do not spread blue across passive decoration.
- Do not encode state using color alone; pair with label, icon or status text.
- No neon glow, glassmorphism, ornamental gradients, or purple/cyan “AI dashboard” treatment in the native utility.
- New literal colors require adding a semantic token first.

## Spacing

Use a 4 px base unit: 4, 8, 12, 16, 20, 24, 32 and 40 px. Avoid arbitrary values unless a native widget geometry constraint requires them. The workbench uses spacing and hierarchy instead of grids of repeated cards.

## Radius

Tk controls do not consistently support radius. `radius.none = 0`, `radius.sm = 4`, `radius.md = 6`, `radius.lg = 8`, `radius.pill = 999`. Native Tk surfaces prefer borders, spacing and tonal layering over simulated rounded cards.

## Shadow

`shadow.none` is the default. `shadow.low` is reserved for floating menus/tooltips and `shadow.dialog` for modal separation. Main application panels do not use glow or decorative drop shadows.

## Type

Default family: `Segoe UI`, with platform fallback when unavailable. V1.7 raises the older native scale and preserves Windows DPI scaling, so the app remains readable at 100%, 125%, 150% and 200% display scale.

| Token | Desktop size | Typical use |
| --- | ---: | --- |
| `type.caption` | 9 | metadata/status helper |
| `type.body.sm` | 10 | compact controls/table rows |
| `type.body` | 11 | standard body/control |
| `type.title.sm` | 13 | section title |
| `type.title` | 18 | page/current-task title |
| `type.brand` | 21 | application identity |
| `type.display` | 24 | rare large emphasis |

Weights are regular and bold. Avoid decorative tracked uppercase labels and unnecessary intermediate weights.

## Control sizing

- Base vertical button padding: `button_pad_y = 8` px; compact `button_compact_pad_y = 6` px. Increase padding using the measured line height through `target_padding`; these are base values, not fixed hitbox sizes.
- Minimum practical interaction target: `target_min = 44` px; primary controls target `target_comfortable = 46` px where native geometry permits it.
- Keyboard focus uses a dedicated `focus_ring_width = 2` px visible focus ring; hover/press feedback is not conveyed by motion alone.
- Text/select controls remain keyboard/mouse usable and readable under Windows DPI scaling.
- Icon-only actions require an accessible label/tooltip and a practical hit target.

## Motion

- `motion.fast = 100ms`
- `motion.normal = 150ms`
- `motion.slow = 220ms`
- use ease-out for entrances/state confirmation and ease-in-out for reversible transitions.
- native buttons use short hover/press changes and repeated utility interactions stay visually quiet.
- reduced-motion users still receive static state cues.

Motion is never required for progress correctness; progress and state stay readable without animation.
