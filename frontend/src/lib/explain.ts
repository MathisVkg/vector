// "Why this one" on the card back (pure state). The reason sentences show at once; the
// assistant's text replaces them when it arrives. Failures are silent: the reasons stay.

import type { ExplainRead } from './api/types.js';

export type ExplainStatus = 'idle' | 'loading' | 'ai' | 'template';

export interface ExplainState {
	status: ExplainStatus;
	text: string | null; // the assistant's text (status 'ai')
	model: string | null;
	showReasons: boolean; // "Show the reasons" toggle while an AI text is shown
}

export const initialExplain = (): ExplainState => ({
	status: 'idle',
	text: null,
	model: null,
	showReasons: false
});

/** True when the card should ask the server (first flip only). */
export function shouldLoad(s: ExplainState): boolean {
	return s.status === 'idle';
}

export function loading(s: ExplainState): ExplainState {
	return { ...s, status: 'loading' };
}

export function resolved(s: ExplainState, r: ExplainRead): ExplainState {
	if (r.source === 'llm' && r.text.trim()) {
		return { ...s, status: 'ai', text: r.text, model: r.model, showReasons: false };
	}
	return { ...s, status: 'template', text: null, model: null };
}

export function failed(s: ExplainState): ExplainState {
	return { ...s, status: 'template', text: null, model: null };
}

export function toggleReasons(s: ExplainState): ExplainState {
	return s.status === 'ai' ? { ...s, showReasons: !s.showReasons } : s;
}

export interface WhyView {
	/** 'ai' shows the assistant's text with the AI badge; 'reasons' the reason sentences. */
	mode: 'ai' | 'reasons';
	text: string | null;
	canToggle: boolean;
	busy: boolean;
}

export function whyView(s: ExplainState): WhyView {
	const ai = s.status === 'ai' && s.text !== null;
	return {
		mode: ai && !s.showReasons ? 'ai' : 'reasons',
		text: ai ? s.text : null,
		canToggle: ai,
		busy: s.status === 'loading'
	};
}
