/* MyeOS: asks the sensor DSP (Qualcomm's sensor core, service 400 over QRTR) which sensors it has for a data
 * type, and how long each takes to answer an attribute request, with its name and vendor. Read-only: it sends
 * a sensor lookup and attribute requests, and switches no sensor on.
 *
 *   ssc-lookup [data type ...]        (default: sar)     e.g. ssc-lookup sar proximity ambient_light accel
 *
 * Built on MyeOS Linux (gcc -static -O2 -o ssc-lookup ssc-lookup.c); the static binary also runs in MyeOS
 * Android from a root shell (adb push to /data/local/tmp). It is how the missing SAR sensor in MyeOS Android
 * was found: docs/MYEOS-ANDROID.md, "Android's SAR sensor". The messages are the sensor core's protobufs,
 * encoded by hand (only the fields used here): the lookup sensor's fixed SUID, message 512 (lookup request),
 * 768 (lookup event), 1 (attribute request) and 128 (attribute event); attribute 0 is the name, 1 the vendor. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <poll.h>
#include <unistd.h>
#include <sys/socket.h>

#ifndef AF_QIPCRTR
#define AF_QIPCRTR 42
#endif
struct sockaddr_qrtr { unsigned short sq_family; uint32_t sq_node; uint32_t sq_port; };
#define QRTR_PORT_CTRL 0xfffffffeu

static double now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec / 1e9; }

/* ---- protobuf ---- */
typedef struct { uint8_t b[2048]; size_t n; } buf;
static void put(buf *o, const void *p, size_t n) { memcpy(o->b + o->n, p, n); o->n += n; }
static void varint(buf *o, uint64_t v) { do { uint8_t c = v & 0x7f; v >>= 7; if (v) c |= 0x80; put(o, &c, 1); } while (v); }
static void key(buf *o, int f, int wt) { varint(o, (uint64_t)f << 3 | wt); }
static void f_bytes(buf *o, int f, const void *p, size_t n) { key(o, f, 2); varint(o, n); put(o, p, n); }
static void f_fixed64(buf *o, int f, uint64_t v) { key(o, f, 1); put(o, &v, 8); }
static void f_fixed32(buf *o, int f, uint32_t v) { key(o, f, 5); put(o, &v, 4); }
static void f_varint(buf *o, int f, uint64_t v) { key(o, f, 0); varint(o, v); }

typedef struct { int f, wt; uint64_t v; const uint8_t *p; size_t n; } field;
static int next(const uint8_t *b, size_t len, size_t *i, field *fd) {
	uint64_t k = 0; int s = 0;
	if (*i >= len) return 0;
	do { k |= (uint64_t)(b[*i] & 0x7f) << s; s += 7; } while (b[(*i)++] & 0x80 && *i < len);
	fd->f = k >> 3; fd->wt = k & 7; fd->p = NULL; fd->n = 0; fd->v = 0;
	switch (fd->wt) {
	case 0: s = 0; do { fd->v |= (uint64_t)(b[*i] & 0x7f) << s; s += 7; } while (b[(*i)++] & 0x80); break;
	case 1: memcpy(&fd->v, b + *i, 8); *i += 8; break;
	case 5: memcpy(&fd->v, b + *i, 4); *i += 4; break;
	case 2: { uint64_t l = 0; s = 0; do { l |= (uint64_t)(b[*i] & 0x7f) << s; s += 7; } while (b[(*i)++] & 0x80);
		fd->p = b + *i; fd->n = l; *i += l; break; }
	default: return 0;
	}
	return 1;
}

typedef struct { uint64_t lo, hi; } suid;
static const suid LOOKUP = { 0xABABABABABABABABull, 0xABABABABABABABABull };

static int sock; static struct sockaddr_qrtr ssc; static uint16_t txn;

static void send_req(suid s, uint32_t msg_id, const buf *payload) {
	buf su = {0}, susp = {0}, req = {0}, msg = {0}, q = {0};
	f_fixed64(&su, 1, s.lo); f_fixed64(&su, 2, s.hi);
	f_varint(&susp, 1, 1); f_varint(&susp, 2, 1);                 /* APSS, no wakeup */
	f_bytes(&req, 2, payload->b, payload->n);
	f_bytes(&msg, 1, su.b, su.n); f_fixed32(&msg, 2, msg_id); f_bytes(&msg, 3, susp.b, susp.n); f_bytes(&msg, 4, req.b, req.n);
	uint8_t hdr[7]; uint16_t body = 3 + 2 + msg.n + 3 + 1, t = ++txn, id = 0x20;
	hdr[0] = 0; memcpy(hdr + 1, &t, 2); memcpy(hdr + 3, &id, 2); memcpy(hdr + 5, &body, 2);
	put(&q, hdr, 7);
	uint8_t ty = 1; uint16_t l1 = msg.n + 2, l2 = msg.n; put(&q, &ty, 1); put(&q, &l1, 2); put(&q, &l2, 2); put(&q, msg.b, msg.n);
	uint8_t ty2 = 0x10, one = 1; uint16_t l3 = 1; put(&q, &ty2, 1); put(&q, &l3, 2); put(&q, &one, 1);
	sendto(sock, q.b, q.n, 0, (struct sockaddr *)&ssc, sizeof ssc);
}

/* waits for an event with msg_id from sensor s; copies its payload into out */
static int wait_event(suid s, uint32_t want, double secs, uint8_t *out, size_t *outn) {
	static uint8_t d[65536];
	double end = now() + secs;
	while (now() < end) {
		struct pollfd p = { sock, POLLIN, 0 };
		if (poll(&p, 1, (int)((end - now()) * 1000) + 1) <= 0) break;
		ssize_t n = recv(sock, d, sizeof d, 0);
		if (n < 7 || d[0] != 4) continue;
		uint16_t mid; memcpy(&mid, d + 3, 2);
		if (mid != 0x21 && mid != 0x22) continue;
		size_t i = 7; const uint8_t *pl = NULL; size_t pln = 0;
		while (i + 3 <= (size_t)n) { uint8_t ty = d[i]; uint16_t l; memcpy(&l, d + i + 1, 2);
			if (ty == 2) { pl = d + i + 5; pln = l - 2; } i += 3 + l; }
		if (!pl) continue;
		suid es = {0}; size_t j = 0; field f;
		while (next(pl, pln, &j, &f)) {
			if (f.f == 1 && f.wt == 2) { size_t k = 0; field g; while (next(f.p, f.n, &k, &g)) { if (g.f == 1) es.lo = g.v; if (g.f == 2) es.hi = g.v; } }
			if (f.f == 2 && f.wt == 2 && es.lo == s.lo && es.hi == s.hi) {
				size_t k = 0; field g; uint32_t id = 0; const uint8_t *ep = NULL; size_t en = 0;
				while (next(f.p, f.n, &k, &g)) { if (g.f == 1) id = (uint32_t)g.v; if (g.f == 3) { ep = g.p; en = g.n; } }
				if (id == want && ep) { memcpy(out, ep, en); *outn = en; return 1; }
			}
		}
	}
	return 0;
}

static void attr_str(const uint8_t *p, size_t n, char *out, size_t outn) {   /* first string of an attribute value */
	size_t i = 0; field f; out[0] = 0;
	while (next(p, n, &i, &f)) if (f.f == 1 && f.wt == 2) { size_t k = 0; field g;
		while (next(f.p, f.n, &k, &g)) if (g.f == 2 && g.wt == 2) { size_t m = g.n < outn - 1 ? g.n : outn - 1;
			memcpy(out, g.p, m); out[m] = 0; if (m && !out[m - 1]) out[m - 1] = 0; return; } }
}

int main(int argc, char **argv) {
	sock = socket(AF_QIPCRTR, SOCK_DGRAM, 0);
	if (sock < 0) { perror("socket"); return 1; }
	struct sockaddr_qrtr me; socklen_t sl = sizeof me; getsockname(sock, (struct sockaddr *)&me, &sl);
	struct sockaddr_qrtr ns = { AF_QIPCRTR, me.sq_node, QRTR_PORT_CTRL };
	uint32_t lk[5] = { 10, 400, 0, 0, 0 };
	sendto(sock, lk, sizeof lk, 0, (struct sockaddr *)&ns, sizeof ns);
	ssc.sq_family = 0;
	for (;;) {
		uint32_t r[5]; struct pollfd p = { sock, POLLIN, 0 };
		if (poll(&p, 1, 2000) <= 0) break;
		if (recv(sock, r, sizeof r, 0) < 20) continue;
		if (r[0] == 4 && r[1] == 0) break;
		if (r[0] == 4 && r[1] == 400 && !ssc.sq_family) { ssc.sq_family = AF_QIPCRTR; ssc.sq_node = r[3]; ssc.sq_port = r[4]; }
	}
	if (!ssc.sq_family) { fprintf(stderr, "no sensor service (400) found\n"); return 1; }
	printf("sensor service at node %u port %u\n", ssc.sq_node, ssc.sq_port);

	for (int a = 1; a < argc || a == 1; a++) {
		const char *dt = argc > 1 ? argv[a] : "sar";
		buf q = {0}; f_bytes(&q, 1, dt, strlen(dt)); f_varint(&q, 2, 0); f_varint(&q, 3, 0);
		double t0 = now(); send_req(LOOKUP, 512, &q);
		static uint8_t ev[65536]; size_t en = 0; suid list[16]; int nl = 0;
		if (wait_event(LOOKUP, 768, 3, ev, &en)) {
			size_t i = 0; field f;
			while (next(ev, en, &i, &f)) if (f.f == 2 && f.wt == 2 && nl < 16) { size_t k = 0; field g; suid s = {0};
				while (next(f.p, f.n, &k, &g)) { if (g.f == 1) s.lo = g.v; if (g.f == 2) s.hi = g.v; } list[nl++] = s; }
		}
		printf("\n%s: %d sensor(s), answer in %.3f s\n", dt, nl, now() - t0);
		for (int s = 0; s < nl; s++) {
			buf r = {0}; f_varint(&r, 1, 0);
			double t1 = now(); send_req(list[s], 1, &r);
			if (!wait_event(list[s], 128, 5, ev, &en)) { printf("  sensor %d: no attributes within 5 s\n", s + 1); continue; }
			char name[64] = "", vendor[64] = ""; size_t i = 0; field f;
			while (next(ev, en, &i, &f)) if (f.f == 1 && f.wt == 2) { size_t k = 0; field g; int id = -1; const uint8_t *vp = NULL; size_t vn = 0;
				while (next(f.p, f.n, &k, &g)) { if (g.f == 1) id = (int)g.v; if (g.f == 2) { vp = g.p; vn = g.n; } }
				if (id == 0 && vp) attr_str(vp, vn, name, sizeof name);
				if (id == 1 && vp) attr_str(vp, vn, vendor, sizeof vendor); }
			printf("  sensor %d: %s (%s), attributes in %.3f s\n", s + 1, name, vendor, now() - t1);
		}
		if (argc <= 1) break;
	}
	return 0;
}
