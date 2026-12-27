// SPDX-License-Identifier: AGPL-3.0-only

// The part of rolldown's chunking context the groups use.
export type ModuleGraph = {
	getModuleInfo(id: string): { importedIds: readonly string[] } | null;
};

const NODE_MODULES = /[\\/]node_modules[\\/]/;

// The modules an entry loads at once: its static imports, followed through
// every module but `stop`, whose own chunk loads separately. Dynamic imports
// load on demand, so they are not followed.
export function staticImports(
	graph: ModuleGraph,
	entry: string,
	stop: string,
): Set<string> {
	const modules = new Set([entry]);
	for (const id of modules) {
		for (const imported of graph.getModuleInfo(id)?.importedIds ?? []) {
			if (imported !== stop) modules.add(imported);
		}
	}
	return modules;
}

// A codeSplitting group name: "app" for the app's own modules that `entry`
// loads at once, found once per chunking pass. The group's dependencies come
// along with them, which takes in the library parts they use and leaves out
// the rest of a library's barrel file.
export function entryModules(entry: string, stop: string) {
	const found = new WeakMap<ModuleGraph, Set<string>>();
	return (id: string, graph: ModuleGraph): string | null => {
		if (NODE_MODULES.test(id)) return null;
		let modules = found.get(graph);
		if (!modules) {
			modules = staticImports(graph, entry, stop);
			found.set(graph, modules);
		}
		return modules.has(id) ? "app" : null;
	};
}
