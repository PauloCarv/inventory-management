# Performance checklist for Vue 3 components

Use this when verifying script candidates and when looking for issues the script cannot see. Each item says what to look for, why it costs something, the usual fix, and when to leave it alone.

## Render cost

**Heavy work in the template or in functions called from it.** `.filter/.sort/.reduce`, lookups, or a method like `getOrdersByStatus('x')` in `{{ }}` or `v-for` re-run on every render of that component, even when unrelated state changed. Fix: a `computed` (cached until its dependencies change). Leave alone: cheap formatters on a handful of cells.

**Computed that does more than derive.** Side effects (assignments, API calls, `console.log`) inside a computed run at unpredictable times and defeat caching. Fix: move the effect to a watcher or event handler.

**Watchers that mirror state.** `watch(a, () => { b.value = f(a.value) })` is a computed written the hard way and costs an extra render pass. Fix: `computed`. Leave alone: watchers that trigger real effects such as reloading data on a filter change, which is what this app's `watch([selectedPeriod, ...], loadData)` does.

**Deep watchers and deep reactivity on big data.** `deep: true` traverses the whole structure on every mutation. Fix: watch the specific field or a computed projection. For large arrays of API rows that are replaced wholesale (`items.value = response`), `shallowRef` skips proxying every row. Do not use it when code mutates rows in place (`item.status = ...`), because those mutations would stop triggering updates.

**Unstable or missing keys.** No `:key` or an index key makes Vue patch in place and mis-bind row state (open `<details>`, inputs) when rows are filtered or reordered. Fix: a stable id (`sku`, `id`, `order_number`). Index keys are fine for static lists.

**`v-for` with `v-if` on the same element.** In Vue 3 `v-if` is evaluated first and cannot read the loop variable. Fix: filter in a computed, or wrap with `<template v-for>`.

**Long lists rendered in full.** Hundreds of rows with several cells and `<details>` each is slow to mount and update. Cheapest fixes first: pagination or "show more", then `v-memo` for rows that rarely change, and only then a virtual scroller (a new dependency, so it needs the user's approval).

**`v-if` vs `v-show`.** Use `v-show` for something toggled often (cheap CSS toggle) and `v-if` for something rarely shown or expensive to mount.

**One component doing everything.** A 1,000-line component re-renders its whole template when any ref changes. Splitting independent sections into child components limits the re-render to the part that changed. Look for sections with their own data and their own filters.

## Data flow

**Sequential awaits that are independent.** `await a(); await b();` takes the sum of both latencies. Fix: `await Promise.all([a(), b()])`. Leave alone: when `b` needs the result of `a`.

**The same data fetched by several views.** If `/api/inventory` is loaded in three views on every navigation, consider a small composable that caches it. Beware of stale data: say how it is invalidated.

**Request storms from watchers.** A watcher on several filters that calls the API on each keystroke or each change. Fix: debounce, or watch one combined source so a multi-field change fires once.

**Stale responses.** Fast filter changes can let an older response overwrite a newer one. Fix: a request counter or token, or an `AbortController`.

## Lifecycle and leaks

`addEventListener`, `setInterval`, `setTimeout` chains and third-party instances created in `onMounted` need cleanup in `onUnmounted`. Listeners on `window` or `document` outlive the component and keep it in memory.

## Bundle and load time

**Eager route imports.** `import Dashboard from './views/Dashboard.vue'` in the router puts every page in the first bundle. Fix: `component: () => import('./views/Dashboard.vue')`.

**Modals imported eagerly.** A modal mounted only when opened can use `defineAsyncComponent(() => import('...'))`. Worth it when it is large or imports something heavy; a 150-line modal is not worth the extra loading state.

**Console output.** `console.log` in code called during render slows it and floods the console. Remove it or guard it behind a debug flag.

## What to verify with a tool instead of guessing

For anything where the cost is not obvious from the code, say how to measure: Vue devtools "Performance" and component render timings, the browser Performance panel, or `npm run build` output for chunk sizes. If you did not measure, mark the claim INFERRED.
