// Generated from the backend's OpenAPI document by `npm run api-types`.
// Do not edit: CI fails when this file is stale.

export type ItemPage = {
	items: ItemRow[];
	next_cursor: string | null;
};

export type ItemRow = {
	id: number;
	title: string;
	url: string;
	sources: RowSource[];
	first_seen_at: string;
	read: boolean;
	starred: boolean;
	label: "title_only" | "pdf" | null;
};

export type Login = {
	username: string;
	password: string;
};

export type RowSource = {
	id: number;
	title: string;
};

export type Setup = {
	code: string;
	username: string;
	password: string;
};

export type Status = {
	version: string;
	time_zone: string;
};

export type View = "stream" | "source" | "starred";

export interface paths {
	"/api/auth/setup": {
		post: {
			path: never;
			query: never;
			body: Setup;
			response: null;
		};
	};
	"/api/auth/login": {
		post: {
			path: never;
			query: never;
			body: Login;
			response: null;
		};
	};
	"/api/auth/logout": {
		post: {
			path: never;
			query: never;
			body: never;
			response: null;
		};
	};
	"/api/auth/logout-all": {
		post: {
			path: never;
			query: never;
			body: never;
			response: null;
		};
	};
	"/api/status": {
		get: {
			path: never;
			query: never;
			body: never;
			response: Status;
		};
	};
	"/api/items": {
		get: {
			path: never;
			query: {
				view?: View;
				id?: number | null;
				unread?: boolean;
				cursor?: string | null;
			};
			body: never;
			response: ItemPage;
		};
	};
}
