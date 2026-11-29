/*
 * RME Fireface 802, UFX, 800 and 400 as engine backends: DSP mixer, settings and meters over
 * FireWire. See fireface_fw.h for the protocols.
 */
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>

#include <linux/firewire-cdev.h>
#include <linux/firewire-constants.h>

#include "backend.h"
#include "digiface_usb.h"   /* DFU_STATE_* */
#include "fireface_fw.h"

#define RME_OUI            0x000a35
#define FF802_UNIT_VERSION 0x000005   /* SND_FF_UNIT_VERSION_802 in the kernel driver */
#define UFX_UNIT_VERSION   0x000003   /* SND_FF_UNIT_VERSION_UFX in the kernel driver */

#define REG_CONFIG  0xffff00000014ull
#define REG_DSP     0xffff0000001cull
#define REG_STATUS  0x0000801c0000ull
#define REG_METERS  0xffffff000000ull

#define FW_DEVICES      "/sys/bus/firewire/devices"
#define TIMEOUT_MS      2500   /* past firewire-core's 2 s split timeout: its answer comes first */
#define TRIES           3      /* per request across bus resets, as the kernel's snd_fw_transaction */
#define RETRY_MS        20
#define LOG_EVERY_MS    60000  /* how often a failure that keeps repeating is logged */
#define METER_CHUNKS    5
#define METER_FULL      0x07fffff0
#define METER_TAG_OUT   0x11111111u
#define METER_TAG_PLAY  0x33333333u
#define METER_TAG_IN    0x66666666u
#define VIRT_CMD        0x40000000u
#define MIXER_STEP      0x40
#define OUT_CH_OFFSET   FF802_N_IN
#define VOL_MIN         (-650)
#define VOL_MAX         60
#define UNSENT          0xffffffffu

struct ff802 {
	struct fwdev fw;   /* first: see out_node() */
	unsigned long unit_version;

	uint32_t sent_gain[FF802_N_OUT][FF802_N_SRC];   /* encoded, or UNSENT */
	uint32_t sent_vol[FF802_N_OUT];
	uint32_t sent_cmd[OFM_N_DEV_CMD];
	uint32_t sent_config;
	int routes;
};

/* ---------- encoding (no I/O) ---------- */

uint16_t ff802_encode_gain(float lin)
{
	if (!(lin > 0.0f))
		return 0;
	long v = lround(lin * 4096.0);
	if (v > 0x2000)
		v = 0x2000;
	return (uint16_t)(0x8000 | v);
}

int16_t ff802_out_vol(float lin)
{
	if (!(lin > 0.0f))
		return VOL_MIN;
	long v = lround(200.0 * log10(lin));
	return (int16_t)(v < VOL_MIN ? VOL_MIN : v > VOL_MAX ? VOL_MAX : v);
}

uint32_t ff802_parity(uint32_t cmd)
{
	cmd &= 0x7fffffffu;
	return __builtin_popcount(cmd) % 2 ? cmd : cmd | 0x80000000u;
}

int ff802_shm_source(int src)
{
	return src < FF802_PLAY_SRC ? src : OFM_N_IN + (src - FF802_PLAY_SRC);
}

uint32_t ff802_mixer_cmd(int out, int src, uint16_t gain)
{
	return VIRT_CMD | ((uint32_t)(MIXER_STEP * out + src) << 16) | gain;
}

uint32_t ff802_vol_cmd(int out, int16_t vol)
{
	return ((uint32_t)(OUT_CH_OFFSET + out) << 24) | (uint16_t)vol;
}

uint32_t ff802_status_rate(uint32_t status)
{
	static const uint32_t rates[16] = {
		32000, 44100, 48000, 0, 64000, 88200, 96000, 0, 128000, 176400, 192000,
	};
	return rates[status >> 28];
}

static uint32_t le32(const uint8_t *p)
{
	return p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

uint32_t ff802_decode_meter_chunk(const uint8_t *chunk, struct ofm_shm *s)
{
	uint32_t tag = le32(chunk + FF802_METER_CHUNK - 4);
	float *dst;
	int n;

	switch (tag) {
	case METER_TAG_IN:
		dst = s->peak_src;
		n = FF802_N_IN;
		break;
	case METER_TAG_PLAY:
		dst = s->peak_src + OFM_N_IN;
		n = FF802_N_OUT;
		break;
	case METER_TAG_OUT:
		dst = s->peak_out;
		n = FF802_N_OUT;
		break;
	default:
		return tag;
	}
	for (int i = 0; i < n; i++) {
		uint32_t v = le32(chunk + 256 + 4 * i) & METER_FULL;
		raise_peak(&dst[i], (float)v / (float)METER_FULL);
	}
	return tag;
}

/* ---------- FireWire transactions ---------- */

static int cdev_generation(struct fwdev *f)
{
	struct fw_cdev_event_bus_reset reset = { 0 };
	struct fw_cdev_get_info info = {
		.version = 4,
		.bus_reset = (uintptr_t)&reset,
	};
	if (ioctl(f->fd, FW_CDEV_IOC_GET_INFO, &info) < 0)
		return -errno;
	f->generation = reset.generation;
	return 0;
}

static int cdev_transact(struct fwdev *f, int tcode, uint64_t offset, void *data, size_t len,
			 size_t *got)
{
	struct fw_cdev_send_request req = {
		.tcode = (uint32_t)tcode,
		.length = (uint32_t)len,
		.offset = offset,
		.closure = ++f->closure,
		.data = (uintptr_t)data,
		.generation = f->generation,
	};
	if (ioctl(f->fd, FW_CDEV_IOC_SEND_REQUEST, &req) < 0)
		return -errno;

	for (;;) {
		struct pollfd p = { .fd = f->fd, .events = POLLIN };
		int r = poll(&p, 1, TIMEOUT_MS);
		if (r == 0)
			return -ETIMEDOUT;
		if (r < 0) {
			if (errno == EINTR)
				continue;
			return -errno;
		}
		if (p.revents & (POLLHUP | POLLERR))
			return -ENODEV;

		uint64_t buf[(sizeof(struct fw_cdev_event_response) + 2048) / 8];
		ssize_t n = read(f->fd, buf, sizeof(buf));
		if (n < 0) {
			if (errno == EINTR || errno == EAGAIN)
				continue;
			return -errno;
		}
		union fw_cdev_event *e = (union fw_cdev_event *)buf;
		if (e->common.type == FW_CDEV_EVENT_BUS_RESET) {
			f->generation = e->bus_reset.generation;
			continue;
		}
		if (e->common.type != FW_CDEV_EVENT_RESPONSE || e->response.closure != req.closure)
			continue;
		if (e->response.rcode == RCODE_COMPLETE &&
		    (tcode == TCODE_READ_QUADLET_REQUEST || tcode == TCODE_READ_BLOCK_REQUEST)) {
			*got = e->response.length < len ? e->response.length : len;
			memcpy(data, e->response.data, *got);
		}
		return (int)e->response.rcode;
	}
}

void fw_failure_text(int tcode, uint64_t offset, int result, char *buf, size_t len)
{
	static const char *const rcodes[] = {   /* as the kernel's fw_rcode_string() */
		[RCODE_CONFLICT_ERROR] = "conflict error", [RCODE_DATA_ERROR] = "data error",
		[RCODE_TYPE_ERROR] = "type error", [RCODE_ADDRESS_ERROR] = "address error",
		[RCODE_SEND_ERROR] = "send error", [RCODE_CANCELLED] = "timeout",
		[RCODE_BUSY] = "busy", [RCODE_GENERATION] = "bus reset", [RCODE_NO_ACK] = "no ack",
	};
	const char *kind = tcode == TCODE_WRITE_QUADLET_REQUEST ? "write" :
			   tcode == TCODE_WRITE_BLOCK_REQUEST ? "block write" :
			   tcode == TCODE_READ_QUADLET_REQUEST ? "read" : "block read";
	const char *why = result == -EPROTO ? "short answer" :
			  result < 0 ? strerror(-result) :
			  result <= RCODE_NO_ACK && rcodes[result] ? rcodes[result] : "unknown";
	int n = snprintf(buf, len, "FireWire %s at 0x%012llx failed: %s", kind,
			 (unsigned long long)offset, why);
	if (result > 0 && n > 0 && (size_t)n < len)
		snprintf(buf + n, len - (size_t)n, " (rcode 0x%x)", (unsigned)result);
}

static int64_t clock_ms(void)
{
	struct timespec t;
	clock_gettime(CLOCK_MONOTONIC, &t);
	return t.tv_sec * 1000LL + t.tv_nsec / 1000000;
}

/* The engine retries a failing device every second and the meters are read 30 times a second:
 * a failure that repeats is logged the first time and then once in LOG_EVERY_MS. */
static void log_failure(int tcode, uint64_t offset, int result)
{
	static int last_tcode, last_result;
	static uint64_t last_offset;
	static int64_t logged_ms;
	bool again = tcode == last_tcode && offset == last_offset && result == last_result;
	int64_t now = clock_ms();
	char text[160];

	if (again && now - logged_ms < LOG_EVERY_MS)
		return;
	last_tcode = tcode;
	last_offset = offset;
	last_result = result;
	logged_ms = now;
	fw_failure_text(tcode, offset, result, text, sizeof(text));
	fprintf(stderr, "openface-mixer: %s%s\n", text, again ? " (still failing)" : "");
}

static int fw_request(struct fwdev *f, int tcode, uint64_t offset, void *data, size_t len)
{
	bool is_read = tcode == TCODE_READ_QUADLET_REQUEST || tcode == TCODE_READ_BLOCK_REQUEST;
	int r = 0;

	for (int try = 0; try < TRIES; try++) {
		size_t got = 0;
		if (try) {
			/* a bus reset happened in between: only the new generation is valid, and
			 * firewire-core may need a moment to update the node */
			usleep(RETRY_MS * 1000);
			if ((r = fw_bus.generation(f)) < 0)
				break;
		}
		r = fw_bus.transact(f, tcode, offset, data, len, &got);
		if (r == RCODE_COMPLETE && is_read && got < len)
			r = -EPROTO;   /* the rest would be decoded from leftover memory */
		if (r != RCODE_GENERATION)
			break;
	}
	if (r == RCODE_COMPLETE)
		return 0;
	log_failure(tcode, offset, r);
	return r < 0 ? r : -EIO;
}

/* A sync sends for FW_SLICE_MS and leaves the rest to the next tick, so a full resend (about
 * 3,700 writes on an 802) never holds up the heartbeat and the meters. */
static void slice_start(struct fwdev *f)
{
	f->slice_end = fw_bus.now_ms() + FW_SLICE_MS;
}

static bool in_slice(struct fwdev *f)
{
	if (f->slice_end && fw_bus.now_ms() >= f->slice_end)
		f->slice_end = 0;
	return f->slice_end != 0;
}

static void put_le32(uint8_t *p, uint32_t v)
{
	p[0] = (uint8_t)v;
	p[1] = (uint8_t)(v >> 8);
	p[2] = (uint8_t)(v >> 16);
	p[3] = (uint8_t)(v >> 24);
}

static int write_quadlet(struct fwdev *f, uint64_t offset, uint32_t value)
{
	uint8_t b[4];
	put_le32(b, value);
	return fw_request(f, TCODE_WRITE_QUADLET_REQUEST, offset, b, 4);
}

/* Writes n quadlets as one block (the Fireface 800 takes its registers as block writes). */
static int write_block(struct fwdev *f, uint64_t offset, const uint32_t *values, int n)
{
	uint8_t b[256];
	for (int i = 0; i < n; i++)
		put_le32(b + 4 * i, values[i]);
	return fw_request(f, TCODE_WRITE_BLOCK_REQUEST, offset, b, 4 * (size_t)n);
}

static int read_quadlet(struct fwdev *f, uint64_t offset, uint32_t *value)
{
	uint8_t b[4];
	int r = fw_request(f, TCODE_READ_QUADLET_REQUEST, offset, b, 4);
	if (r == 0)
		*value = le32(b);
	return r;
}

static int dsp_cmd(struct ff802 *f, uint32_t cmd)
{
	return write_quadlet(&f->fw, REG_DSP, ff802_parity(cmd));
}

/* ---------- finding the device ---------- */

static int read_hex(const char *dir, const char *name, unsigned long *v)
{
	char path[512], buf[32];
	snprintf(path, sizeof(path), "%s/%s", dir, name);
	FILE *fp = fopen(path, "r");
	if (fp == NULL)
		return -1;
	int ok = fgets(buf, sizeof(buf), fp) != NULL;
	fclose(fp);
	if (!ok)
		return -1;
	*v = strtoul(buf, NULL, 16);
	return 0;
}

/* Finds the node ("fw1") of the unit ("fw1.0") with this unit version. */
static int find_node(unsigned long unit_version, char *node, size_t len)
{
	DIR *d = opendir(FW_DEVICES);
	if (d == NULL)
		return -1;
	struct dirent *e;
	int found = -1;
	while (found < 0 && (e = readdir(d)) != NULL) {
		const char *dot = strchr(e->d_name, '.');
		if (strncmp(e->d_name, "fw", 2) != 0 || dot == NULL)
			continue;
		char dir[512];
		unsigned long spec, ver;
		snprintf(dir, sizeof(dir), "%s/%s", FW_DEVICES, e->d_name);
		if (read_hex(dir, "specifier_id", &spec) == 0 && read_hex(dir, "version", &ver) == 0 &&
		    spec == RME_OUI && ver == unit_version) {
			snprintf(node, len, "%.*s", (int)(dot - e->d_name), e->d_name);
			found = 0;
		}
	}
	closedir(d);
	return found;
}

/* Finds the unit with this version, notes its PipeWire node name and opens its node. */
static int cdev_open(struct fwdev *f, unsigned long unit_version)
{
	char node[64], path[600], guid[24] = "";

	if (find_node(unit_version, node, sizeof(node)) < 0)
		return DFU_STATE_NO_DEVICE;
	/* udev names the ALSA card "firewire-<guid>" after the node's guid attribute, and PipeWire
	 * its nodes after that; RME's vendor prefix alone would also match a second unit */
	snprintf(path, sizeof(path), "%s/%s/guid", FW_DEVICES, node);
	FILE *fp = fopen(path, "r");
	if (fp != NULL) {
		if (fgets(guid, sizeof(guid), fp) == NULL)
			guid[0] = '\0';
		fclose(fp);
	}
	guid[strcspn(guid, "\n")] = '\0';
	f->out_node[0] = '\0';
	if (guid[0])
		snprintf(f->out_node, sizeof(f->out_node), "alsa_output.firewire-%s", guid);

	snprintf(path, sizeof(path), "/dev/%s", node);
	int fd = open(path, O_RDWR | O_CLOEXEC);
	if (fd < 0)
		return errno == EACCES || errno == EPERM ? DFU_STATE_NO_ACCESS : DFU_STATE_ERROR;
	f->fd = fd;
	if (cdev_generation(f) < 0) {
		close(fd);
		f->fd = -1;
		return DFU_STATE_ERROR;
	}
	return DFU_STATE_ACTIVE;
}

struct fw_bus fw_bus = { cdev_open, cdev_transact, cdev_generation, clock_ms };

static int fw_open(struct fwdev *f, unsigned long unit_version)
{
	return f->fd >= 0 ? DFU_STATE_ACTIVE : fw_bus.open(f, unit_version);
}

static void fw_close(struct fwdev *f)
{
	if (f->fd >= 0)
		close(f->fd);
	f->fd = -1;
}

/* The unit's PipeWire playback node (both backends' handles start with their fwdev). */
static const char *out_node(void *h)
{
	const struct fwdev *f = h;
	return f->out_node[0] ? f->out_node : NULL;
}

/* ---------- Fireface 802 backend ---------- */

static void forget_sent(struct ff802 *f)
{
	memset(f->sent_gain, 0xff, sizeof(f->sent_gain));
	memset(f->sent_vol, 0xff, sizeof(f->sent_vol));
	memset(f->sent_cmd, 0, sizeof(f->sent_cmd));
	f->sent_config = 0;
	f->routes = 0;
}

static void *create_model(unsigned long unit_version)
{
	struct ff802 *f = calloc(1, sizeof(*f));
	if (f == NULL)
		return NULL;
	f->fw.fd = -1;
	f->unit_version = unit_version;
	forget_sent(f);
	return f;
}

static void *create(void)
{
	return create_model(FF802_UNIT_VERSION);
}

static void *create_ufx(void)
{
	return create_model(UFX_UNIT_VERSION);
}

static void close_dev(void *h)
{
	struct ff802 *f = h;
	fw_close(&f->fw);
	forget_sent(f);
}

static void destroy(void *h)
{
	close_dev(h);
	free(h);
}

static bool is_open(void *h)
{
	return ((struct ff802 *)h)->fw.fd >= 0;
}

static int open_dev(void *h)
{
	struct ff802 *f = h;
	bool was_open = f->fw.fd >= 0;
	int r = fw_open(&f->fw, f->unit_version);
	if (!was_open && r == DFU_STATE_ACTIVE)
		forget_sent(f);
	return r;
}

static int status(void *h, struct ofm_shm *s, bool *reset)
{
	struct ff802 *f = h;
	uint32_t st = 0;
	int r = read_quadlet(&f->fw, REG_STATUS, &st);
	if (r < 0)
		return r;
	s->dev_status = st;
	s->rate = ff802_status_rate(st);
	/* the 802 keeps its DSP state across bus resets; a power cycle drops the node instead */
	*reset = false;
	return 0;
}

static int sync_mix(void *h, struct ofm_shm *s, bool full)
{
	struct ff802 *f = h;
	int r, routes = 0;

	if (full)
		forget_sent(f);
	slice_start(&f->fw);

	/* the configuration (clock source, options) only once the GUI has one to send */
	if (s->dev_config && s->dev_config != f->sent_config) {
		if ((r = write_quadlet(&f->fw, REG_CONFIG, s->dev_config)) < 0)
			return r;
		f->sent_config = s->dev_config;
	}

	for (int i = 0; i < OFM_N_DEV_CMD; i++) {
		uint32_t c = s->dev_cmd[i];
		if (c == 0 || c == f->sent_cmd[i] || !in_slice(&f->fw))
			continue;
		if ((r = dsp_cmd(f, c)) < 0)
			return r;
		f->sent_cmd[i] = c;
	}

	for (int o = 0; o < FF802_N_OUT; o++) {
		/* a muted output gets no signal at all: the volume only goes down to -65 dB */
		bool muted = !(s->out_gain[o] > 0.0f);
		for (int k = 0; k < FF802_N_SRC; k++) {
			uint32_t g = muted ? 0 : ff802_encode_gain(s->gain[o][ff802_shm_source(k)]);
			if (g)
				routes++;
			if (g == f->sent_gain[o][k] || !in_slice(&f->fw))
				continue;
			if ((r = dsp_cmd(f, ff802_mixer_cmd(o, k, (uint16_t)g))) < 0)
				return r;
			f->sent_gain[o][k] = g;
		}
		uint32_t v = (uint16_t)ff802_out_vol(s->out_gain[o]);
		if (v != f->sent_vol[o] && in_slice(&f->fw)) {
			if ((r = dsp_cmd(f, ff802_vol_cmd(o, (int16_t)v))) < 0)
				return r;
			f->sent_vol[o] = v;
		}
	}
	f->routes = routes;
	return 0;   /* what the slice had no time for goes out on the next ticks */
}

static int routes(void *h)
{
	return ((struct ff802 *)h)->routes;
}

static int meters(void *h, struct ofm_shm *s)
{
	struct ff802 *f = h;
	uint8_t chunk[FF802_METER_CHUNK];
	for (int i = 0; i < METER_CHUNKS; i++) {
		int r = fw_request(&f->fw, TCODE_READ_BLOCK_REQUEST, REG_METERS, chunk, sizeof(chunk));
		if (r < 0)
			return r;
		ff802_decode_meter_chunk(chunk, s);
	}
	return 0;
}

const struct ofm_backend ofm_backend_ff802 = {
	.key = "ff802",
	.name = "Fireface 802",
	.out_node = out_node,
	.meter_us = 30000,
	.meter_idle_us = 1000000,
	.create = create,
	.destroy = destroy,
	.open = open_dev,
	.close = close_dev,
	.is_open = is_open,
	.status = status,
	.sync = sync_mix,
	.routes = routes,
	.meters = meters,
};

const struct ofm_backend ofm_backend_ufxfw = {
	.key = "ufxfw",
	.name = "Fireface UFX FireWire",
	.out_node = out_node,
	.meter_us = 30000,
	.meter_idle_us = 1000000,
	.create = create_ufx,
	.destroy = destroy,
	.open = open_dev,
	.close = close_dev,
	.is_open = is_open,
	.status = status,
	.sync = sync_mix,
	.routes = routes,
	.meters = meters,
};

/* ---------- Fireface 800 and 400 backends ---------- */

#define FORMER_MIXER   0x000080080000ull
#define FORMER_METER   0x000080100000ull
#define FORMER_STATUS  0x0000801c0000ull
#define FORMER_LEVEL_MAX 0x7fffff00u
#define AMP_OUT_CH     4
#define AMP_OUT_MUTE   0x3f

const struct ff_former_model ff800_model = {
	.unit_version = 0x000001, .n_ch = 28, .avail = 32,
	.output = 0x000080081f80ull, .config = 0x0000fc88f014ull,
};
const struct ff_former_model ff400_model = {
	.unit_version = 0x000002, .n_ch = 18, .avail = 18,
	.output = 0x000080080f80ull, .config = 0x000080100514ull, .amp = 0x0000801c0180ull,
};

struct former {
	struct fwdev fw;   /* first: see out_node() */
	const struct ff_former_model *m;

	/* what was sent, all ones (no register value) while unsent */
	uint32_t sent_mix[FORMER_MAX_CH][FORMER_MAX_BLOCK];
	uint32_t sent_vol[FORMER_MAX_CH];
	uint32_t sent_config[FORMER_N_CONFIG + FORMER_N_AMP_IN];
	int routes;
};

uint32_t former_encode_gain(float lin)
{
	if (!(lin > 0.0f))
		return 0;
	long v = lround(lin * (double)FORMER_GAIN_ZERO);
	return (uint32_t)(v > FORMER_GAIN_MAX ? FORMER_GAIN_MAX : v);
}

int former_mixer_block(const struct ff_former_model *m, const struct ofm_shm *s, int out,
		       uint32_t *block)
{
	int routes = 0;
	memset(block, 0, sizeof(uint32_t) * 2 * (size_t)m->avail);
	for (int k = 0; k < m->n_ch; k++) {
		block[k] = former_encode_gain(s->gain[out][k]);
		block[m->avail + k] = former_encode_gain(s->gain[out][OFM_N_IN + k]);
	}
	for (int i = 0; i < 2 * m->avail; i++)
		routes += block[i] != 0;
	return routes;
}

uint32_t former_status_rate(uint32_t status1)
{
	switch (status1 & 0x1e) {
	case 0x02: return 32000;
	case 0x00: return 44100;
	case 0x06: return 48000;
	case 0x0a: return 64000;
	case 0x08: return 88200;
	case 0x0e: return 96000;
	case 0x12: return 128000;
	case 0x10: return 176400;
	case 0x16: return 192000;
	}
	return 0;
}

size_t former_meter_len(const struct ff_former_model *m)
{
	return 12 * 3 * (size_t)m->n_ch;
}

static float former_level(const uint8_t *q)
{
	return (float)(le32(q) & FORMER_LEVEL_MAX) / (float)FORMER_LEVEL_MAX;
}

void former_decode_meters(const struct ff_former_model *m, const uint8_t *raw, struct ofm_shm *s)
{
	/* skip the octuples; then physical inputs, playback, physical outputs */
	const uint8_t *q = raw + 8 * 3 * (size_t)m->n_ch;
	for (int i = 0; i < m->n_ch; i++, q += 4)
		raise_peak(&s->peak_src[i], former_level(q));
	for (int i = 0; i < m->n_ch; i++, q += 4)
		raise_peak(&s->peak_src[OFM_N_IN + i], former_level(q));
	for (int i = 0; i < m->n_ch; i++, q += 4)
		raise_peak(&s->peak_out[i], former_level(q));
}

uint8_t former_amp_out(uint32_t vol)
{
	/* snd-firewire-ctl-services: linear over the volume range, 0x3f at silence */
	if (vol > FORMER_GAIN_MAX)
		vol = FORMER_GAIN_MAX;
	return (uint8_t)((uint64_t)AMP_OUT_MUTE * (FORMER_GAIN_MAX - vol) / FORMER_GAIN_MAX);
}

static void former_forget(struct former *f)
{
	memset(f->sent_mix, 0xff, sizeof(f->sent_mix));
	memset(f->sent_vol, 0xff, sizeof(f->sent_vol));
	memset(f->sent_config, 0xff, sizeof(f->sent_config));
}

static void *former_create(const struct ff_former_model *m)
{
	struct former *f = calloc(1, sizeof(*f));
	if (f == NULL)
		return NULL;
	f->m = m;
	f->fw.fd = -1;
	former_forget(f);
	return f;
}

static void *ff800_create(void)
{
	return former_create(&ff800_model);
}

static void *ff400_create(void)
{
	return former_create(&ff400_model);
}

static void former_close(void *h)
{
	struct former *f = h;
	fw_close(&f->fw);
	former_forget(f);
	f->routes = 0;
}

static void former_destroy(void *h)
{
	former_close(h);
	free(h);
}

static bool former_is_open(void *h)
{
	return ((struct former *)h)->fw.fd >= 0;
}

static int former_open(void *h)
{
	struct former *f = h;
	return fw_open(&f->fw, f->m->unit_version);
}

static int former_status(void *h, struct ofm_shm *s, bool *reset)
{
	struct former *f = h;
	uint8_t raw[8];
	int r = fw_request(&f->fw, TCODE_READ_BLOCK_REQUEST, FORMER_STATUS, raw, sizeof(raw));
	if (r < 0)
		return r;
	s->dev_status = le32(raw);
	s->dev_status2 = le32(raw + 4);
	s->rate = former_status_rate(s->dev_status2);
	*reset = false;
	return 0;
}

static int former_sync(void *h, struct ofm_shm *s, bool full)
{
	struct former *f = h;
	const struct ff_former_model *m = f->m;
	int r, routes = 0;

	if (full)
		former_forget(f);
	slice_start(&f->fw);

	/* configuration: write-only, so it is sent only once the GUI has one to send */
	if (s->dev_config &&
	    memcmp(s->dev_cmd, f->sent_config, FORMER_N_CONFIG * sizeof(uint32_t)) != 0) {
		if ((r = write_block(&f->fw, m->config, s->dev_cmd, FORMER_N_CONFIG)) < 0)
			return r;
		memcpy(f->sent_config, s->dev_cmd, FORMER_N_CONFIG * sizeof(uint32_t));
	}
	/* the 400's input gains */
	for (int i = FORMER_N_CONFIG; m->amp && s->dev_config &&
	     i < FORMER_N_CONFIG + FORMER_N_AMP_IN; i++) {
		uint32_t c = s->dev_cmd[i];
		if (!(c & FORMER_AMP_VALID) || c == f->sent_config[i])
			continue;
		if ((r = write_quadlet(&f->fw, m->amp, c & ~FORMER_AMP_VALID)) < 0)
			return r;
		f->sent_config[i] = c;
	}

	for (int o = 0; o < m->n_ch; o++) {
		uint32_t block[FORMER_MAX_BLOCK];
		size_t len = sizeof(uint32_t) * 2 * (size_t)m->avail;
		routes += former_mixer_block(m, s, o, block);
		if (memcmp(block, f->sent_mix[o], len) != 0 && in_slice(&f->fw)) {
			r = write_block(&f->fw, FORMER_MIXER + len * (uint64_t)o, block, 2 * m->avail);
			if (r < 0)
				return r;
			memcpy(f->sent_mix[o], block, len);
		}
		/* the output volume goes down to silence, so mute is just volume 0 */
		uint32_t v = former_encode_gain(s->out_gain[o]);
		if (v != f->sent_vol[o] && in_slice(&f->fw)) {
			if ((r = write_block(&f->fw, m->output + 4 * (uint64_t)o, &v, 1)) < 0)
				return r;
			/* the 400 sets its analog output amplifiers to match */
			if (m->amp && (r = write_quadlet(&f->fw, m->amp,
						(uint32_t)(AMP_OUT_CH + o) << 16 | former_amp_out(v))) < 0)
				return r;
			f->sent_vol[o] = v;
		}
	}
	f->routes = routes;
	return 0;   /* what the slice had no time for goes out on the next ticks */
}

static int former_routes(void *h)
{
	return ((struct former *)h)->routes;
}

static int former_meters(void *h, struct ofm_shm *s)
{
	struct former *f = h;
	uint8_t raw[12 * 3 * FORMER_MAX_CH];
	size_t len = former_meter_len(f->m);
	int r = fw_request(&f->fw, TCODE_READ_BLOCK_REQUEST, FORMER_METER, raw, len);
	if (r == 0)
		former_decode_meters(f->m, raw, s);
	return r;
}

#define FORMER_BACKEND(k, n, create_fn)				\
	{							\
		.key = k,					\
		.name = n,					\
		.out_node = out_node,				\
		.meter_us = 30000,				\
		.meter_idle_us = 1000000,			\
		.create = create_fn,				\
		.destroy = former_destroy,			\
		.open = former_open,				\
		.close = former_close,				\
		.is_open = former_is_open,			\
		.status = former_status,			\
		.sync = former_sync,				\
		.routes = former_routes,			\
		.meters = former_meters,			\
	}

const struct ofm_backend ofm_backend_ff800 = FORMER_BACKEND("ff800", "Fireface 800", ff800_create);
const struct ofm_backend ofm_backend_ff400 = FORMER_BACKEND("ff400", "Fireface 400", ff400_create);
