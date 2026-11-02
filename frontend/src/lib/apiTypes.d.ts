// Generated from the backend's OpenAPI document by `npm run api-types`.
// Do not edit: CI fails when this file is stale.

export type Login = {
	username: string;
	password: string;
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
}
