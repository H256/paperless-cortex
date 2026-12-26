<template>
  <section class="rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center dark:border-slate-700 dark:bg-slate-900">
    <h2 class="text-base font-semibold">Page not found</h2>
    <p class="mt-1 text-sm text-slate-500 dark:text-slate-400">
      There is no page at <code class="break-all">{{ $route.path }}</code
      >.
    </p>
    <RouterLink
      to="/documents"
      class="mt-4 inline-block rounded-lg border border-slate-300 px-3 py-1.5 text-sm font-semibold hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
    >
      Go to documents
    </RouterLink>
  </section>
</template>
