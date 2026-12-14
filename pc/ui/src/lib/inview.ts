/** Calls fn while the node is near the viewport; re-checks whenever `key` changes. */
export function inview(node: HTMLElement, p: { fn: () => void; key?: unknown }) {
	let cur = p;
	const io = new IntersectionObserver(
		(es) => {
			if (es.some((e) => e.isIntersecting)) cur.fn();
		},
		{ rootMargin: '700px 0px' }
	);
	io.observe(node);
	return {
		update(next: { fn: () => void; key?: unknown }) {
			cur = next;
			io.unobserve(node);
			io.observe(node);
		},
		destroy() {
			io.disconnect();
		}
	};
}
