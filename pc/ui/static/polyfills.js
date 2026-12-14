// Chrome on the phone is 83 (Android 11, never updated: the phone lives
// offline). The SvelteKit bundle assumes newer APIs, so the page stayed black.
// These are the few missing pieces, loaded before any module.

(function () {
	if (!Array.prototype.at) {
		Array.prototype.at = function (i) {
			i = Math.trunc(i) || 0;
			if (i < 0) i += this.length;
			return this[i];
		};
	}
	if (!String.prototype.at) {
		String.prototype.at = function (i) {
			i = Math.trunc(i) || 0;
			if (i < 0) i += this.length;
			return this[i];
		};
	}
	if (!String.prototype.replaceAll) {
		String.prototype.replaceAll = function (search, repl) {
			if (search instanceof RegExp) {
				var flags = search.flags.indexOf('g') === -1 ? search.flags + 'g' : search.flags;
				return this.replace(new RegExp(search.source, flags), repl);
			}
			return this.split(String(search)).join(String(repl));
		};
	}
	if (!Object.hasOwn) {
		Object.hasOwn = function (obj, key) {
			return Object.prototype.hasOwnProperty.call(obj, key);
		};
	}
	if (!globalThis.structuredClone) {
		globalThis.structuredClone = function (value) {
			return value === undefined ? undefined : JSON.parse(JSON.stringify(value));
		};
	}
	if (!Promise.any) {
		Promise.any = function (list) {
			return new Promise(function (resolve, reject) {
				var errors = [];
				var left = list.length;
				list.forEach(function (p, i) {
					Promise.resolve(p).then(resolve, function (e) {
						errors[i] = e;
						if (--left === 0) reject(new AggregateError(errors, 'All promises were rejected'));
					});
				});
			});
		};
	}
})();
