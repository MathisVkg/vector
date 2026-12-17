<script lang="ts">
	// TASK-024: a logged-in user opening an invite or reset link: one card instead of a silent
	// redirect. "Log out and continue" logs out and opens the same link again (its token is in
	// the fragment, which the reload keeps).
	import { api, clearCaches } from '../api/client.js';
	import { m } from '../paraglide/messages.js';
	import Button from './ui/Button.svelte';

	let { name }: { name: string } = $props();
	let busy = $state(false);

	async function logoutAndContinue() {
		busy = true;
		try {
			await api.logout();
		} catch {
			// already logged out: the reload shows the link's page
		}
		clearCaches();
		location.reload();
	}
</script>

<div class="logged-in" data-logged-in>
	<p>{m.link_logged_in({ name })}</p>
	<div>
		<Button variant="primary" onclick={logoutAndContinue} disabled={busy}>
			{m.link_logout_continue()}
		</Button>
	</div>
</div>

<style>
	.logged-in {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}

	p {
		margin: 0;
	}
</style>
