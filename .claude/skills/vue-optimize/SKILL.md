---
name: vue-optimize
description: Analyze Vue 3 component structure and recommend performance and code-reuse improvements, as an evidence-backed, prioritised report (no code changes). Use this skill whenever the user asks to review, audit, optimize, refactor, slim down or "clean up" Vue components, views or the client/ frontend; asks why a page is slow, re-renders too much or ships too much JS; asks what is duplicated or could be shared between components (modals, tables, formatters, CSS); or asks which components should be split, extracted into composables, or lazy-loaded. Trigger even when they only name one .vue file or just say "any improvements for the frontend?".
---

# Vue component optimization review

Produce a short, prioritised report of performance and reuse improvements for Vue components, grounded in evidence from the code. The default output is a report only: the user decides what to apply, and any `.vue` edit that follows goes through the `vue-expert` subagent (project rule).

A good report is selective. A list of 40 lint-style nits buries the 3 changes that matter, so rank by impact and drop what is not worth the user's time.

## 1. Scope

Take the target from the request: one file, a folder, or the whole frontend. Default to `client/src`. If the user names a symptom ("Dashboard feels slow"), keep the whole-tree scan for the reuse section but spend your reading time on that file.

## 2. Collect facts with the script

Run it from the repo root so paths in the output are clickable:

```bash
python3 .claude/skills/vue-optimize/scripts/analyze_vue.py client/src          # markdown
python3 .claude/skills/vue-optimize/scripts/analyze_vue.py client/src --json   # structured
```

It is stdlib-only Python and regex-based, so treat everything it prints as a **candidate**, not a verdict. It reports:

- per file: size split (template/script/style), missing or index `:key`, `v-for` + `v-if`, array/object work inside the template, `console.log`, deep watchers, sequential `await`s, unmatched `addEventListener`/`setInterval`, eager modal imports, `ref([])` holding API data, function calls in interpolations
- project level: route views imported eagerly in the router
- across files: identical CSS rules grouped into component families, selectors that exist in 3+ files with diverging styles, function bodies duplicated verbatim, same-named functions with different bodies

If it prints nothing useful for the target (for example a single small file), say so and continue with step 3 by reading the file.

## 3. Verify before you recommend

Open the code behind every candidate you intend to report. The script cannot tell these apart, and reporting them erodes trust in the whole report:

- a cheap formatter called in a template (`formatCurrency`) versus one that loops, filters or looks things up
- `:key="index"` on a static list that is never reordered or filtered
- `ref([])` that is mutated in place (shallowRef would break it)
- consecutive `await`s where the second call needs the first result
- a `console.log` in a rarely used click handler versus one inside a function the template calls on every render
- identical CSS that is deliberately scoped per component and unlikely to change together

Then look for what only reading finds. Read `references/performance.md` for the checklist of render-cost, data-flow and bundle issues, and `references/reuse.md` for deciding between a component, composable, util or shared CSS, and for sizing an abstraction. Typical items the script cannot see: watchers that mirror state (should be computed), the same API data fetched by several views, a computed with side effects, large `v-if` branches that are really separate components, long tables rendered in full.

## 4. Prioritise

Score each finding by user-visible impact, your confidence, and effort. Keep roughly the top 10. Merge related findings: eight modals repeating overlay CSS is one finding ("extract a base modal"), not eight. Group everything you checked and dismissed into a "not worth changing" list, so the user does not re-investigate it.

Label claims honestly, using the workspace convention: **VERIFIED** (you read the code or ran something), **INFERRED** (follows from the code, not measured), **NOT TESTED**. Do not state performance gains as numbers unless you measured them. "Should reduce re-renders" is fine, "30% faster" is not.

## 5. Report format

Use this structure:

```markdown
# Vue optimization report: <scope>

## Summary
2-4 sentences: what the biggest wins are and the overall state.

## Recommendations (highest impact first)
### 1. <short title>   [Performance | Reuse]   Effort: S/M/L   Risk: low/med/high
- **Evidence:** `path/File.vue:123` and what is there now (VERIFIED/INFERRED)
- **Why it matters:** the concrete cost to the user or the maintainer
- **Change:** what to do, specific enough to hand to vue-expert
- **Check:** how to confirm it worked (build, a test, devtools profile, bundle size)

## Reuse opportunities
For each proposed shared piece: name, what it replaces (files), and a sketch of its API
(props, slots, emits, or composable inputs/outputs). Say what would NOT be shared and why.

## Checked and left alone
Candidates from the scan that are fine, one line each with the reason.

## Suggested order
Which changes to do first and which are independent.
```

## Project conventions to respect

These shape what a good recommendation looks like in this repo (see the project `CLAUDE.md`):

- Components use Vue 3 `export default { setup() }` with the Composition API. Do not recommend a style migration such as `<script setup>`, or any new dependency (state libraries, virtual scrollers, UI kits), unless the gain is large and you flag it for a decision.
- Shared state lives in singleton composables (`useFilters`, `useI18n`, `useAuth`). New shared logic belongs in `client/src/composables/` or `client/src/utils/`.
- Design system: slate/gray palette, custom SVG charts, no emojis. Shared styling should stay consistent with it.
- Any proposed change to a `.vue` file is implemented by `vue-expert`, and the build (`cd client && npm run build`) must pass afterwards. Mention this in the report's verification step.
