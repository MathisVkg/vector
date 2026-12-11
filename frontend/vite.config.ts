import { paraglideVitePlugin } from '@inlang/paraglide-js';
import { loadEnv } from 'vite';
import { defineConfig } from 'vitest/config';
import adapter from '@sveltejs/adapter-static';
import { sveltekit } from '@sveltejs/kit/vite';

export default defineConfig(({ mode }) => {
	// Backend that `pnpm dev` proxies /api to (the /api prefix is stripped, like Caddy does).
	const env = loadEnv(mode, process.cwd(), 'VECTOR_');
	const apiTarget = env.VECTOR_API_URL || 'http://127.0.0.1:8000';

	return {
		plugins: [
			sveltekit({
				compilerOptions: {
					// Force runes mode for the project, except for libraries. Can be removed in svelte 6.
					runes: ({ filename }) =>
						filename.split(/[/\\]/).includes('node_modules') ? undefined : true
				},
				// SPA: no page is prerendered; Caddy serves index.html for every unknown path.
				adapter: adapter({ fallback: 'index.html' }),
				// TASK-020: SvelteKit's one inline start-up script gets a sha256 hash in a CSP meta
				// tag; Caddy sends the rest of the policy as a header (frontend/Caddyfile).
				csp: { mode: 'hash', directives: { 'script-src': ['self'] } }
			}),

			paraglideVitePlugin({
				project: './project.inlang',
				outdir: './src/lib/paraglide',
				emitTsDeclarations: true,
				strategy: ['baseLocale']
			})
		],
		server: {
			proxy: {
				'/api': {
					target: apiTarget,
					changeOrigin: true,
					rewrite: (path) => path.replace(/^\/api/, '')
				}
			}
		},
		test: {
			expect: { requireAssertions: true },
			// Tests are local only (see CLAUDE.md §2): ../.local/tests/frontend
			dir: '..',
			include: ['.local/tests/frontend/**/*.test.ts'],
			environment: 'node'
		}
	};
});
