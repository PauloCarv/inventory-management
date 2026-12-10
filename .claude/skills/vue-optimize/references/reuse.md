# Finding and sizing reuse opportunities

Reuse recommendations are where reviews most often go wrong: a bad abstraction costs more than the duplication it removes. Be concrete about what would be shared, and say what would not.

## Where the evidence comes from

The script's "component families" and "diverging styles" sections show which components repeat the same CSS. Its "duplicated functions" section shows verbatim copies. After that, read two or three members of a family side by side. Template structure often repeats even when the CSS does not (overlay, header with close button, body, footer actions).

## Choosing the right shape

| What repeats | Extract to | Notes |
|---|---|---|
| Markup plus behaviour (open/close, overlay click, Escape key, Teleport, transition) | A **base component** with slots | Slots for header, body, footer. Props only for things that really vary (title, width). |
| Stateful logic (loading/error/fetch, form state, filters) | A **composable** in `client/src/composables/` | Return refs and functions. Follow `useFilters` and `useI18n`: plain functions, no new dependency. |
| Pure functions (formatters, mappers, status-to-class) | A **util** in `client/src/utils/` | `currency.js` is the model. Check `useI18n` first, it may already own the translation helpers. |
| Only styling (overlay, buttons, badges, cards) | **Shared CSS** (global rules in `App.vue`, which the project uses for shared styles) | The right answer when the markup differs but the look must match. |

## Rules of thumb

- **Rule of three.** Two similar things are a coincidence, three are a pattern. Below three, recommend extraction only if the copies are already drifting apart, which the "diverging styles" and "same name, different body" sections reveal.
- **Count the differences.** If making the shared version fit all users needs more than about four props or flags, the abstraction is wrong. Prefer slots, or share a smaller piece.
- **Drift is the real cost.** Copies that have diverged by accident (one modal closes on overlay click, another does not; one formatter handles `null`) are bugs in waiting. Name the specific divergence in the report. It is the strongest argument for extraction.
- **Count what it removes.** State how many files and roughly how many lines of template, script and CSS disappear. If it is under a few dozen lines, it is probably not worth a recommendation.
- **Keep behaviour identical.** A refactor that also changes looks or behaviour is two changes. Recommend extraction first, behaviour fixes after.

## Sketching the API

For each proposed shared piece, write the interface and a usage example in the report, so the user can judge it without opening the code:

```
BaseModal  (replaces the overlay/header/close/footer shell in 6 modals)
  props:  isOpen, title, size ('sm' | 'md' | 'lg')
  slots:  default (body), footer
  emits:  close
```

Also list what each current user would pass, and anything that does not fit (for example a modal with a wizard flow) so it is explicitly left out.

## Migration order

Suggest the safest sequence: build the shared piece, migrate the simplest user first, confirm the build and the page, then migrate the rest one at a time. Migration of each `.vue` file goes through `vue-expert`.

## When to say "leave it"

Say so in the report when duplication is incidental (similar-looking tables with different columns and behaviour), when the shared version would need many flags, or when the code is stable and rarely touched. Naming what you chose not to abstract is part of a good report.
