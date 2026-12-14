export type Item = {
	t: string; text: string; sim: number | null; file: string; t0: string; t1: string;
	r0?: string; r1?: string;
	a: number | null; b: number | null; mark?: 'me' | 'neg' | null; hidden?: boolean;
};
export type State = {
	date: string; today?: string; dates: string[]; hours: number[]; totalSec: number; segments: number;
	feed: Item[]; profile: boolean;
	last: { t: string; text: string } | null;
	phone: { chunks: number; lastAge: number | null; synced: boolean | null; beatAge: number | null; beatSrc: string | null; chunkAge: number | null; chunkLen: number; watcherAge?: number | null };
	pipeline: { done: number; pending: number; lastRun: number | null; tail: string[] };
	diskFreeGB: number | null;
	threshold?: number | null;
	rating?: { running: boolean; done: number; total: number; at: number } | null;
	profanity?: {
		total: number;
		classes: { key: string; label: string; examples: string; count: number }[];
		legend: { key: string; label: string; examples: string }[];
	} | null;
};
export type Insights = {
	status: 'none' | 'running' | 'ok' | 'error' | 'empty';
	date: string;
	model?: string | null;
	at?: number;
	data?: {
		summary: string;
		topics: string[];
		tasks: string[];
		promises: string[];
		decisions: string[];
		ideas: string[];
		people?: string[];
		places?: string[];
		money?: string[];
		health?: string[];
		open?: string[];
		curious?: string[];
		quote?: string;
		mood?: { label?: string; energy?: number | null };
		[key: string]: any;
	} | null;
	errors?: { status?: number; body?: string; error?: string }[];
};
export type Build = {
	id: number; date: string; started: number; finished: number | null;
	status: string; model: string | null; chunks: number | null; error: string | null;
};
export type Hit = { date: string; t: string; text: string };
export type Jump = { t: string; mode: 'exact' | 'hour'; n: number };
