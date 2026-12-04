// The Lucide icon of each navigation icon name (TopNav and BottomTabBar, TASK-015).
import { CalendarDays, Dumbbell, History, User, Zap } from '@lucide/svelte';
import type { NavIcon } from '../../nav.js';

export const NAV_ICONS = {
	zap: Zap,
	calendar: CalendarDays,
	dumbbell: Dumbbell,
	history: History,
	user: User
} as const satisfies Record<NavIcon, unknown>;
