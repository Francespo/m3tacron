/**
 * Typed client for the public recommender API (m3ta-rec/v1).
 * POST requests are never cached; every call accepts an AbortSignal so the UI
 * can cancel stale requests when filters or the selected pilot change.
 */
import { API_BASE } from '$lib/api';
import type {
	CompleteRequest,
	CompleteResponse,
	ListsRequest,
	ListsResponse,
	LoadoutRequest,
	LoadoutResponse,
	RecommenderConfigResponse,
} from '$lib/build/types';

export class RecommenderApiError extends Error {
	status: number;
	code: string;

	constructor(message: string, status: number, code = 'request_failed') {
		super(message);
		this.name = 'RecommenderApiError';
		this.status = status;
		this.code = code;
	}
}

export function isAbortError(error: unknown): boolean {
	return (
		(error instanceof DOMException && error.name === 'AbortError') ||
		(error instanceof Error && error.name === 'AbortError')
	);
}

async function errorFromResponse(response: Response): Promise<RecommenderApiError> {
	let code = 'request_failed';
	let message = `Request failed (${response.status})`;
	try {
		const body = (await response.json()) as { detail?: unknown };
		const detail = body?.detail;
		if (typeof detail === 'string') {
			message = detail;
		} else if (detail && typeof detail === 'object' && !Array.isArray(detail)) {
			const rec = detail as { code?: unknown; message?: unknown };
			if (typeof rec.code === 'string' && rec.code) code = rec.code;
			if (typeof rec.message === 'string' && rec.message) message = rec.message;
		} else if (Array.isArray(detail) && detail.length) {
			const first = detail[0] as { msg?: unknown; loc?: unknown };
			message = typeof first?.msg === 'string' ? first.msg : message;
		}
	} catch {
		// Keep the generic message when the error body is not JSON.
	}
	return new RecommenderApiError(message, response.status, code);
}

async function postJson<T>(path: string, payload: unknown, signal?: AbortSignal): Promise<T> {
	const response = await fetch(`${API_BASE}/recommender/${path}`, {
		method: 'POST',
		headers: { 'content-type': 'application/json' },
		body: JSON.stringify(payload),
		signal,
	});
	if (!response.ok) throw await errorFromResponse(response);
	return (await response.json()) as T;
}

async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
	const response = await fetch(`${API_BASE}/recommender/${path}`, { signal });
	if (!response.ok) throw await errorFromResponse(response);
	return (await response.json()) as T;
}

export function fetchRecommenderConfig(signal?: AbortSignal): Promise<RecommenderConfigResponse> {
	return getJson<RecommenderConfigResponse>('config', signal);
}

export function fetchLoadoutProposals(
	request: LoadoutRequest,
	signal?: AbortSignal,
): Promise<LoadoutResponse> {
	return postJson<LoadoutResponse>('loadouts', request, signal);
}

export function fetchReadyLists(request: ListsRequest, signal?: AbortSignal): Promise<ListsResponse> {
	return postJson<ListsResponse>('lists', request, signal);
}

export function completeSquad(
	request: CompleteRequest,
	signal?: AbortSignal,
): Promise<CompleteResponse> {
	return postJson<CompleteResponse>('complete', request, signal);
}
