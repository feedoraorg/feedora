// SPDX-License-Identifier: AGPL-3.0-only

// The version in backend/pyproject.toml is the release tag's, such as
// 0.1.0-rc.1, but the server reports it as Python's packaging normalizes it,
// 0.1.0rc1. The bundle carries that form, so the two match until an update.
const PRE_RELEASES: Record<string, string> = {
	alpha: "a",
	beta: "b",
	rc: "rc",
};

export function packageVersion(tag: string): string {
	const match =
		/^((?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*))(?:-(alpha|beta|rc)\.(0|[1-9]\d*))?$/.exec(
			tag,
		);
	if (!match) {
		throw new Error(
			`version ${tag} is not X.Y.Z or X.Y.Z-alpha.N, -beta.N or -rc.N`,
		);
	}
	const [, release = "", label, number] = match;
	return label ? `${release}${PRE_RELEASES[label]}${number}` : release;
}

// An edge image's build passes its own version, X.Y.Z-edge.N, and the demo's
// the version its recorded server reports, that one or a release's as Python
// writes it. Any other build takes pyproject.toml's.
export function buildVersion(given: string | undefined, tag: string): string {
	if (!given) return packageVersion(tag);
	if (
		!/^(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)(?:-edge\.(?:0|[1-9]\d*)|(?:a|b|rc)(?:0|[1-9]\d*))?$/.test(
			given,
		)
	) {
		throw new Error(
			`FEEDORA_VERSION ${given} is not a version the server reports`,
		);
	}
	return given;
}
