// Generated from the backend's OpenAPI document by `npm run api-types`.
// Do not edit: CI fails when this file is stale.

export type Status = {
	version: string;
	time_zone: string;
};

export interface paths {
	"/api/status": {
		get: {
			path: never;
			query: never;
			body: never;
			response: Status;
		};
	};
}
