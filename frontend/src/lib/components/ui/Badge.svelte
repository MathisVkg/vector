<script lang="ts">
	// Small uppercase tag. tone: neutral | accent | warn | danger.
	import type { Snippet } from 'svelte';

	let {
		tone = 'neutral',
		children
	}: { tone?: 'neutral' | 'accent' | 'warn' | 'danger'; children: Snippet } = $props();
</script>

<span class="badge {tone === 'neutral' ? '' : tone}">{@render children()}</span>
