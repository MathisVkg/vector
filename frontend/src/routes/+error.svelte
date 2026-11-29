<script lang="ts">
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { m } from '#lib/paraglide/messages.js';
</script>

<div class="card">
	{#if page.status === 404}
		<h1>{m.error_not_found_title()}</h1>
		<p>{page.error?.message || m.error_not_found()}</p>
	{:else}
		<h1>{m.error_title()}</h1>
		<p class="mono">{page.status} {page.error?.message}</p>
	{/if}
	<a href={resolve('/')}>{m.nav_status()}</a>
</div>
