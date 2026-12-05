/*
 * openface-mixer-engine - keeps an RME interface's DSP mixer in line with the GUI's mix.
 *
 * The mix (a gain matrix plus output faders, and device settings) lives in shared memory (see
 * shm_layout.h), written by the GUI. A 20 ms main-loop timer loads it into the interface's own
 * DSP mixer, sending only what changed, so monitoring happens inside the interface with no
 * added latency, as with TotalMix. The device's level meters come back the same way, read at
 * full rate only while a GUI looks at them (it counts up gui_heartbeat as it reads). The
 * device is a backend (backend.h): the Digiface USB over USB (digiface_usb.c), the Fireface 802,
 * UFX, 800 or 400 over FireWire (fireface_fw.c), the Fireface 802, UCX II, UFX, UFX II, UFX III or UFX+
 * over USB in Class Compliant mode (fireface_usb.c), or an HDSPe RayDAT, AIO, AIO Pro or AES PCIe
 * card through its kernel driver (hdspe.c).
 *
 * The engine creates one virtual PipeWire playback sink with ports for selected output pairs,
 * linked to the corresponding interface playback channels. It runs one process per device (a lock on the shared
 * memory file), and the interface keeps mixing with the last mix when it exits. It exits with 3
 * when another engine has the device.
 *
 * Options:
 *   --device KEY    digiface (default), ff802, ufxfw, ff802usb, ucx2, ufx, ufx2, ufx3, ufxplus, ff800,
 *                   ff400, raydat, aio, aiopro or aes
 *   --no-sink       do not create PipeWire nodes
 *   --no-autolink   legacy test option; do not link PipeWire nodes
 */
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <math.h>
#include <pthread.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#include <pipewire/pipewire.h>
#include <pipewire/filter.h>
#include <pipewire/impl.h>
#include <spa/utils/dict.h>

#include "backend.h"
#include "digiface_usb.h"
#include "matrix_file.h"
#include "shm_layout.h"

#define N_IN    OFM_N_IN
#define N_PLAY  OFM_N_PLAY
#define N_SRC   OFM_N_SRC
#define N_OUT   OFM_N_OUT

#define NODES_FILE      "sinks.conf"   /* the desktop sinks and sources, see nodes_parse() */
#define MAX_NODES       64
#define MAX_SINK_PAIRS  32
#define MAX_DESKTOP_SOURCES 32
#define MAX_SINK_CHANNELS (MAX_SINK_PAIRS * 2)
#define MAX_CHANNEL_NAME 128
#define MAX_ROUTING_CHANNELS (MAX_SINK_CHANNELS * 2 + MAX_DESKTOP_SOURCES * 2)

#define HW_TICK_MS       20  /* how often GUI changes are sent to the hardware mixer */
#define HW_STATUS_TICKS  25  /* read device status every 500 ms */
#define HW_RETRY_TICKS   50  /* look for the device every second */
#define HW_LOG_EVERY     60  /* a device that keeps failing is logged once in this many rounds */
#define HW_STABLE_TICKS  500 /* and counts as working again once it has stayed open for 10 s */
#define HW_WATCH_TICKS   25  /* the meters count as watched for 500 ms after a GUI last read them */
#define PW_SETTLE_TICKS   3  /* batch registry changes over 60 ms */
#define PW_SETTLE_LIMIT  10  /* reconcile within 200 ms even during continuous graph changes */

#define LOCK_TRIES       20  /* an engine on its way out gets a second to let go of the device */
#define EXIT_RUNNING     3   /* another engine has the device; the service units tell systemd
                              * not to try again (RestartPreventExitStatus) */

#define MAX_OBJ 2048

enum desktop_layout {
	DESKTOP_AUTO,
	DESKTOP_STEREO,
	DESKTOP_QUAD,
	DESKTOP_51,
	DESKTOP_60_FRONT,
	DESKTOP_71,
	DESKTOP_CUBE,
};

struct obj {
	uint32_t id;
	int type; /* 1 node, 2 port, 3 link */
	char name[160];     /* node.name or port.name */
	char card[64];      /* nodes: ALSA card name, if any */
	uint32_t node_id;   /* ports */
	int dir_out;        /* ports: 1 = output */
	uint32_t out_port, in_port; /* links */
};

/* A desktop sink or source: a loopback with one end the desktop sees (node.name, an Audio/Sink
 * or Audio/Source). link=false leaves it virtual and does not connect it to hardware ports. */
struct pw_node_cfg {
	bool source;
	bool link;              /* false: make a sink's ports, but don't route them to the interface */
	bool aggregate;         /* all selected desktop output pairs share one Audio/Sink node */
	bool playback_enabled;
	enum desktop_layout layout;
	char name[64], device_name[64];
	char desc[96];          /* node.description: what the desktop's sound settings show */
	int8_t chan[3][2];      /* left and right PCM channel at 1x, 2x and 4x speed; -1: none
	                         * (right of a mono source; both where the interface lacks it) */
	unsigned int n_channels;
	char channel_names[MAX_SINK_CHANNELS][MAX_CHANNEL_NAME];
	int8_t desktop_chan[3][MAX_SINK_CHANNELS];
};

struct pw_node {
	struct pw_node_cfg cfg;
	struct pw_impl_module *module;   /* the loopback, while it is there */
	struct spa_hook module_listener;
	bool linked;
};

struct link_req {
	struct spa_list link;
	struct pw_proxy *proxy;
	struct spa_hook listener;
	uint32_t out_port, in_port;
	struct data *d;
};

struct data;

struct routing_channel {
	char input[160], output[160];
	char source_name[64];
	int8_t pcm[3];
	int gain_slot;
	bool capture;
};

struct routing_plan {
	unsigned int count;
	struct routing_channel channels[MAX_ROUTING_CHANNELS];
};

struct routing {
	struct pw_filter *filter;
	struct spa_hook listener;
	struct pw_impl_module *source_module;
	struct spa_hook source_listener;
	char name[80], device_name[64], source_name[80];
	struct routing_plan plan;
	void *inputs[MAX_ROUTING_CHANNELS];
	void *outputs[MAX_ROUTING_CHANNELS];
	struct ofm_shm *shm;
	bool error;
};

struct capture_level {
	char name[64];
	unsigned int slot;
	float gain;
};

/* What the engine asks of PipeWire: connect and disconnect, make and remove a sink or source.
 * tests/test_engine_loop.c puts stand-ins here. */
struct pw_ops {
	int (*up)(struct data *d);
	void (*down)(struct data *d);
	void (*load)(struct data *d, struct pw_node *n);
	void (*unload)(struct data *d, struct pw_node *n);
	void (*routing_sync)(struct data *d);
	void (*routing_drop)(struct data *d);
};

struct data {
	struct pw_main_loop *loop;
	struct pw_context *context;
	const struct pw_ops *pw;
	struct pw_core *core;   /* NULL while not connected to PipeWire */
	struct spa_hook core_listener;
	bool pw_lost;         /* the connection to PipeWire is gone: dropped at the next tick */
	bool pw_said;         /* that PipeWire is not there was logged */
	bool pw_hw_open;       /* hardware availability last applied to PipeWire */
	unsigned int pw_tried;  /* hw_ticks at the last try to connect */
	struct pw_registry *registry;
	struct spa_hook registry_listener;
	struct pw_node *nodes[MAX_NODES];
	int n_nodes;
	struct routing *routing; /* first duplex device, for legacy link helpers */
	struct routing *routings[MAX_NODES];
	int n_routings;
	struct capture_level capture_levels[MAX_SINK_PAIRS];
	unsigned int n_capture_levels;
	bool capture_levels_bad;
	int speed;            /* 0, 1, 2: single, double or quad speed, as last reported */
	uint32_t pw_reload;   /* the GUI's pw_reload as last seen */
	bool no_sink;

	struct ofm_shm *shm;

	const struct ofm_backend *be;
	void *hw;
	struct spa_source *hw_timer;
	unsigned int hw_ticks;
	bool hw_need_full;    /* rewrite every node, e.g. after the device was reset */
	unsigned int hw_fails;  /* times the device was lost since it last kept working */
	unsigned int hw_opened; /* hw_ticks when it was opened */

	/* hardware meters are read on their own thread; usb_lock keeps device I/O on the main loop
	 * and the meter reads apart. Between reads the thread waits on meter_wake: the backend's
	 * meter interval while a GUI reads the meters (its heartbeat moves), the idle one otherwise */
	pthread_mutex_t usb_lock;
	pthread_cond_t meter_wake;
	pthread_t meter_thread;
	bool meter_thread_started;
	bool meter_quit;
	uint32_t gui_heartbeat;  /* the GUI's heartbeat as last seen */
	unsigned int gui_seen;   /* hw_ticks when it last moved */
	bool watched;

	int no_autolink;
	int exit_sync;
	struct obj objs[MAX_OBJ];
	int n_objs;
	bool objs_full;       /* said once */
	bool graph_dirty;
	unsigned int graph_quiet_ticks, graph_pending_ticks;
	struct spa_list links;
};

/* ---------- shared memory ---------- */

static bool is_digiface(const struct data *d)
{
	return d->be == &ofm_backend_digiface;
}

/* The Digiface's files sit in the config directory itself, other devices' in a subdirectory. */
static void config_path(const struct data *d, const char *file, char *buf, size_t len)
{
	const char *xdg = getenv("XDG_CONFIG_HOME");
	const char *sub = is_digiface(d) ? "" : d->be->key;
	const char *sep = is_digiface(d) ? "" : "/";
	if (xdg && *xdg)
		snprintf(buf, len, "%s/openface-mixer/%s%s%s", xdg, sub, sep, file);
	else
		snprintf(buf, len, "%s/.config/openface-mixer/%s%s%s",
			 getenv("HOME") ? getenv("HOME") : "/tmp", sub, sep, file);
}

static void capture_gain_store(struct ofm_shm *shm, unsigned int slot, float gain)
{
	uint32_t bits;
	memcpy(&bits, &gain, sizeof(bits));
	atomic_store_explicit(&shm->capture_gain[slot], bits, memory_order_relaxed);
}

static float capture_gain_load(const struct ofm_shm *shm, int slot)
{
	if (slot == -1)
		return 1.0f;
	if (slot < 0 || slot >= N_IN * 2)
		return 0.0f;
	uint32_t bits = atomic_load_explicit(&shm->capture_gain[slot], memory_order_relaxed);
	float gain;
	memcpy(&gain, &bits, sizeof(gain));
	return gain >= 0.0f && gain <= 2.0f ? gain : 0.0f;
}

static void capture_levels_load(struct data *d, bool initial)
{
	char path[512], line[256];
	config_path(d, "capture-levels.conf", path, sizeof(path));
	d->n_capture_levels = 0;
	d->capture_levels_bad = false;
	if (initial)
		for (unsigned int i = 0; i < N_IN * 2; i++)
			capture_gain_store(d->shm, i, 1.0f);
	FILE *f = fopen(path, "r");
	if (!f) {
		if (errno != ENOENT) {
			fprintf(stderr, "openface-mixer: cannot read %s: %m\n", path);
			d->capture_levels_bad = true;
		}
		return;
	}
	while (fgets(line, sizeof(line), f)) {
		if (line[0] == '#' || line[strspn(line, " \t\r\n")] == '\0')
			continue;
		struct capture_level level;
		int end = 0;
		if (d->n_capture_levels == MAX_SINK_PAIRS ||
		    sscanf(line, "%63s %u %f %n", level.name, &level.slot, &level.gain, &end) != 3 ||
		    line[end] != '\0' || level.slot >= N_IN * 2 ||
		    !isfinite(level.gain) || level.gain < 0.0f || level.gain > 2.0f) {
			d->capture_levels_bad = true;
			break;
		}
		for (unsigned int i = 0; i < d->n_capture_levels; i++)
			if (strcmp(d->capture_levels[i].name, level.name) == 0 ||
			    d->capture_levels[i].slot == level.slot)
				d->capture_levels_bad = true;
		if (d->capture_levels_bad)
			break;
		d->capture_levels[d->n_capture_levels++] = level;
	}
	if (ferror(f))
		d->capture_levels_bad = true;
	fclose(f);
	if (d->capture_levels_bad) {
		fprintf(stderr, "openface-mixer: %s is damaged; desktop capture is silenced\n", path);
		d->n_capture_levels = 0;
	} else if (initial) {
		for (unsigned int i = 0; i < d->n_capture_levels; i++)
			capture_gain_store(d->shm, d->capture_levels[i].slot, d->capture_levels[i].gain);
	}
}

static int capture_level_slot(const struct data *d, const char *name)
{
	if (d->capture_levels_bad)
		return -2;
	char legacy_name[64];
	int legacy_len = strncmp(name, "ofm_", 4) == 0 ?
		snprintf(legacy_name, sizeof(legacy_name), "openface_mixer%s", name + 3) : -1;
	for (unsigned int i = 0; i < d->n_capture_levels; i++)
		if (strcmp(d->capture_levels[i].name, name) == 0 ||
		    (legacy_len > 0 && (size_t)legacy_len < sizeof(legacy_name) &&
		     strcmp(d->capture_levels[i].name, legacy_name) == 0))
			return (int)d->capture_levels[i].slot;
	return -1;
}

/* Returns 0, -EBUSY if another engine runs for the device, or another error < 0. */
static int shm_setup(struct data *d)
{
	char name[64];
	if (is_digiface(d))
		snprintf(name, sizeof(name), "/openface-mixer-%u", (unsigned)getuid());
	else
		snprintf(name, sizeof(name), "/openface-mixer-%s-%u", d->be->key, (unsigned)getuid());
	int fd = shm_open(name, O_CREAT | O_RDWR, 0600);
	if (fd < 0) {
		perror("shm_open");
		return -1;
	}
	/* One engine per device: a lock on the segment, held through the descriptor for as long
	 * as this process lives. The kernel drops it however the process ends, so an engine
	 * that was killed leaves nothing behind. */
	for (int tries = LOCK_TRIES; flock(fd, LOCK_EX | LOCK_NB) < 0;) {
		bool busy = errno == EWOULDBLOCK;
		if (busy && --tries > 0) {
			usleep(50000);
			continue;
		}
		if (busy)
			fprintf(stderr, "openface-mixer: an engine for the %s is already running; "
				"this one stops\n", d->be->name);
		else
			perror("flock");
		close(fd);
		return busy ? -EBUSY : -1;
	}
	if (ftruncate(fd, sizeof(struct ofm_shm)) < 0) {
		perror("ftruncate");
		close(fd);
		return -1;
	}
	d->shm = mmap(NULL, sizeof(struct ofm_shm), PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
	if (d->shm == MAP_FAILED) {
		perror("mmap");
		close(fd);
		return -1;
	}

	struct ofm_shm *s = d->shm;
	if (s->magic != OFM_SHM_MAGIC || s->version != OFM_SHM_VERSION) {
		memset(s, 0, sizeof(*s));
		char path[512];
		config_path(d, "matrix.bin", path, sizeof(path));
		int r = ofm_matrix_load(s, path);
		if (r < 0)
			ofm_matrix_default(s);
		if (r == -ENOENT)
			fprintf(stderr, "openface-mixer: no %s yet, using the default routing\n", path);
		else if (r < 0)
			fprintf(stderr, "openface-mixer: %s is damaged or not a format this engine "
				"knows; ignoring it and using the default routing "
				"(playback n to output n)\n", path);
		else
			fprintf(stderr, "openface-mixer: loaded matrix from %s\n", path);
		s->n_src = N_SRC;
		s->n_out = N_OUT;
		s->version = OFM_SHM_VERSION;
		s->magic = OFM_SHM_MAGIC;
	}
	s->engine_pid = (uint32_t)getpid();
	s->exit_when_idle = 0;
	return 0;
}

/* ---------- registry tracking & auto-linking ---------- */

static struct obj *obj_find(struct data *d, uint32_t id)
{
	for (int i = 0; i < d->n_objs; i++)
		if (d->objs[i].id == id)
			return &d->objs[i];
	return NULL;
}

static struct obj *node_by_prefix(struct data *d, const char *prefix, int exact)
{
	for (int i = 0; i < d->n_objs; i++) {
		struct obj *o = &d->objs[i];
		if (o->type != 1)
			continue;
		if (exact ? strcmp(o->name, prefix) == 0 : strncmp(o->name, prefix, strlen(prefix)) == 0)
			return o;
	}
	return NULL;
}

/* kind: "alsa_output." for the interface's playback node, "alsa_input." for its capture node */
static struct obj *node_by_card(struct data *d, const char *kind, const char *prefix)
{
	for (int i = 0; i < d->n_objs; i++) {
		struct obj *o = &d->objs[i];
		if (o->type == 1 && strncmp(o->name, kind, strlen(kind)) == 0 &&
		    ofm_card_match(o->card, prefix))
			return o;
	}
	return NULL;
}

static struct obj *port_find(struct data *d, uint32_t node_id, const char *name, int dir_out)
{
	for (int i = 0; i < d->n_objs; i++) {
		struct obj *o = &d->objs[i];
		if (o->type == 2 && o->node_id == node_id && o->dir_out == dir_out && strcmp(o->name, name) == 0)
			return o;
	}
	return NULL;
}

static int link_confirmed(struct data *d, uint32_t out_port, uint32_t in_port)
{
	for (int i = 0; i < d->n_objs; i++) {
		struct obj *o = &d->objs[i];
		if (o->type == 3 && o->out_port == out_port && o->in_port == in_port)
			return 1;
	}
	return 0;
}

static int link_exists(struct data *d, uint32_t out_port, uint32_t in_port)
{
	if (link_confirmed(d, out_port, in_port))
		return 1;
	struct link_req *r;
	spa_list_for_each(r, &d->links, link)
		if (r->out_port == out_port && r->in_port == in_port)
			return 1;
	return 0;
}

static void link_req_free(struct link_req *r)
{
	spa_list_remove(&r->link);
	spa_hook_remove(&r->listener);
	free(r);
}

static void link_proxy_removed(void *data)
{
	struct link_req *r = data;
	pw_proxy_destroy(r->proxy);
}

static void link_proxy_destroy(void *data)
{
	link_req_free(data);
}

static void link_proxy_error(void *data, int seq, int res, const char *message)
{
	struct link_req *r = data;
	fprintf(stderr, "openface-mixer: link %u->%u failed: %s\n", r->out_port, r->in_port, message);
	pw_proxy_destroy(r->proxy);
}

static const struct pw_proxy_events link_proxy_events = {
	PW_VERSION_PROXY_EVENTS,
	.removed = link_proxy_removed,
	.destroy = link_proxy_destroy,
	.error = link_proxy_error,
};

static void make_link(struct data *d, struct obj *op, struct obj *ip)
{
	if (d->no_autolink || d->core == NULL || op == NULL || ip == NULL ||
	    link_exists(d, op->id, ip->id))
		return;

	struct pw_properties *p = pw_properties_new(NULL, NULL);
	pw_properties_setf(p, PW_KEY_LINK_OUTPUT_NODE, "%u", op->node_id);
	pw_properties_setf(p, PW_KEY_LINK_OUTPUT_PORT, "%u", op->id);
	pw_properties_setf(p, PW_KEY_LINK_INPUT_NODE, "%u", ip->node_id);
	pw_properties_setf(p, PW_KEY_LINK_INPUT_PORT, "%u", ip->id);
	struct pw_proxy *proxy = pw_core_create_object(d->core, "link-factory",
			PW_TYPE_INTERFACE_Link, PW_VERSION_LINK, &p->dict, 0);
	pw_properties_free(p);
	if (proxy == NULL)
		return;

	struct link_req *r = calloc(1, sizeof(*r));
	r->proxy = proxy;
	r->out_port = op->id;
	r->in_port = ip->id;
	r->d = d;
	spa_list_append(&d->links, &r->link);
	pw_proxy_add_listener(proxy, &r->listener, &link_proxy_events, r);
}

/* The interface's playback node (source false) or capture node (source true), if PipeWire has
 * it: found by the node name's prefix ("alsa_output.usb-RME_Digiface_USB", capture
 * "alsa_input.usb-RME_Digiface_USB") or by the card name advertised on the node. */
static struct obj *device_node(struct data *d, bool source)
{
	const char *prefix = d->be->out_node ? d->be->out_node(d->hw) : d->be->out_node_prefix;
	const char *card = d->be->out_node_card;
	const char *kind = source ? "alsa_input." : "alsa_output.";
	char in_prefix[160];

	if (card)
		return node_by_card(d, kind, prefix ? prefix : card);
	if (prefix == NULL)
		return NULL;
	if (source && strncmp(prefix, "alsa_output.", 12) == 0) {
		snprintf(in_prefix, sizeof(in_prefix), "alsa_input.%s", prefix + 12);
		prefix = in_prefix;
	}
	return node_by_prefix(d, prefix, 0);
}

/* The interface's port for PCM channel ch: playback_AUXn, which a sink feeds, or capture_AUXn,
 * which a source records. In a stereo profile instead of Pro Audio, channels 1 and 2 are only
 * there as FL and FR (stereo true). */
static struct obj *device_port(struct data *d, struct obj *dev, bool source, int ch, bool stereo)
{
	char name[32];
	if (stereo)
		snprintf(name, sizeof(name), "%s_%s", source ? "capture" : "playback",
			 ch ? "FR" : "FL");
	else
		snprintf(name, sizeof(name), "%s_AUX%d", source ? "capture" : "playback", ch);
	return port_find(d, dev->id, name, source);
}

/* The ports a sink or source is linked through, per channel: from[i] (an output port) to
 * to[i]. Returns its channel count at the current speed, or 0 while a node or port is missing. */
__attribute__((unused)) static int node_ports(struct data *d, const struct pw_node *n, struct obj *from[2],
		      struct obj *to[2])
{
	static const char *const pos[2][2] = { { "MONO", NULL }, { "FL", "FR" } };
	const struct pw_node_cfg *c = &n->cfg;
	if (c->aggregate)
		return 0;
	const int8_t *chan = c->chan[d->speed];
	int chans = chan[1] < 0 ? 1 : 2;
	struct obj *dp[2];
	char name[80];

	snprintf(name, sizeof(name), "%s.%s", c->name, c->source ? "in" : "out");
	struct obj *loop = node_by_prefix(d, name, 1);
	struct obj *dev = c->source ? NULL : device_node(d, false);
	if (loop == NULL || chan[0] < 0 || (!c->source && dev == NULL))
		return 0;
	if (c->source) {
		if (!d->routing)
			return 0;
		dev = device_node(d, true);
		if (!dev)
			return 0;
		snprintf(name, sizeof(name), "ofm-mixer-%s", d->be->key);
		struct obj *routing_node = node_by_prefix(d, name, 1);
		if (!routing_node)
			return 0;
		int found = 0;
		for (unsigned int i = 0; i < d->routing->plan.count && found < chans; i++) {
			struct routing_channel *r = &d->routing->plan.channels[i];
			if (r->capture && strcmp(r->source_name, c->name) == 0) {
				struct obj *hardware = device_port(d, dev, true, chan[found], false);
				if (!hardware && chan[found] < 2)
					hardware = device_port(d, dev, true, chan[found], true);
				struct obj *input = port_find(d, routing_node->id, r->input, false);
				if (!hardware || !input || !link_exists(d, hardware->id, input->id))
					return 0;
				dp[found++] = port_find(d, routing_node->id, r->output, true);
			}
		}
		if (found != chans)
			return 0;
	} else {
		for (int i = 0; i < chans; i++)
			dp[i] = device_port(d, dev, false, chan[i], false);
		if (chan[0] < 2 && chan[chans - 1] < 2 &&
		    (dp[0] == NULL || dp[chans - 1] == NULL))
			for (int i = 0; i < chans; i++)
				dp[i] = device_port(d, dev, false, chan[i], true);
	}
	for (int i = 0; i < chans; i++) {
		char lp_name[16];
		snprintf(lp_name, sizeof(lp_name), "%s_%s", c->source ? "input" : "output",
			 pos[chans - 1][i]);
		struct obj *lp = port_find(d, loop->id, lp_name, !c->source);
		if (lp == NULL || dp[i] == NULL)
			return 0;
		from[i] = c->source ? dp[i] : lp;
		to[i] = c->source ? lp : dp[i];
	}
	return chans;
}

static int playback_port_name(const struct data *d, const struct pw_node_cfg *cfg,
			      unsigned int channel, const char *kind, char *name, size_t size);
static const char *capture_position(unsigned int index, unsigned int count, char *aux, size_t size);

static struct routing *routing_for_device(const struct data *d, const char *name)
{
	for (int i = 0; i < d->n_routings; i++)
		if (strcmp(d->routings[i]->device_name, name) == 0)
			return d->routings[i];
	return NULL;
}

__attribute__((unused)) static bool desktop_link(struct data *d, const struct pw_node *n)
{
	const struct pw_node_cfg *c = &n->cfg;
	struct obj *sink = node_by_prefix(d, c->name, 1);
	struct obj *dev = device_node(d, false);
	bool complete = sink && dev;
	if (!complete)
		return false;
	for (unsigned int i = 0; i < c->n_channels; i++) {
		int ch = c->desktop_chan[d->speed][i];
		char name[MAX_CHANNEL_NAME + sizeof("monitor_")];
		if (ch < 0) {
			complete = false;
			continue;
		}
		snprintf(name, sizeof(name), "monitor_%s", c->channel_names[i]);
		struct obj *from = port_find(d, sink->id, name, true);
		struct obj *to = device_port(d, dev, false, ch, false);
		if (!to && ch < 2)
			to = device_port(d, dev, false, ch, true);
		make_link(d, from, to);
		if (!from || !to || !link_confirmed(d, from->id, to->id))
			complete = false;
	}
	return complete;
}

static bool routing_desktop_link(struct data *d, struct routing *r, unsigned int index, bool create)
{
	struct routing_channel *channel = &r->plan.channels[index];
	struct obj *node = node_by_prefix(d, r->name, 1);
	struct obj *from = NULL, *to = NULL;
	unsigned int pos = 0, count = 0;
	if (!node)
		return false;
	for (unsigned int i = 0; i < r->plan.count; i++) {
		if (r->plan.channels[i].capture == channel->capture) {
			count++;
			if (i < index)
				pos++;
		}
	}
	if (channel->capture) {
		char loop_name[96], port_name[32], aux[16];
		snprintf(loop_name, sizeof(loop_name), "%s.in", r->source_name);
		struct obj *loop = node_by_prefix(d, loop_name, 1);
		snprintf(port_name, sizeof(port_name), "input_%s",
			 capture_position(pos, count, aux, sizeof(aux)));
		from = port_find(d, node->id, channel->output, true);
		if (loop)
			to = port_find(d, loop->id, port_name, false);
	} else {
		struct pw_node_cfg *cfg = NULL;
		for (int i = 0; i < d->n_nodes; i++)
			if (d->nodes[i]->cfg.aggregate &&
			    strcmp(d->nodes[i]->cfg.name, r->device_name) == 0) {
				cfg = &d->nodes[i]->cfg;
				break;
			}
		struct obj *sink = node_by_prefix(d, r->device_name, 1);
		if (cfg && sink && pos < cfg->n_channels) {
			char port_name[MAX_CHANNEL_NAME + sizeof("monitor_")];
			snprintf(port_name, sizeof(port_name), "monitor_%s", cfg->channel_names[pos]);
			from = port_find(d, sink->id, port_name, true);
		}
		to = port_find(d, node->id, channel->input, false);
	}
	if (create)
		make_link(d, from, to);
	return from && to && link_confirmed(d, from->id, to->id);
}

static void routing_link(struct data *d)
{
	struct obj *capture_device = device_node(d, true);
	struct obj *playback_device = device_node(d, false);
	for (int n = 0; n < d->n_routings; n++) {
		struct routing *r = d->routings[n];
		struct obj *node = node_by_prefix(d, r->name, 1);
		if (!node)
			continue;
		for (unsigned int i = 0; i < r->plan.count; i++) {
			struct routing_channel *c = &r->plan.channels[i];
			routing_desktop_link(d, r, i, true);
			int ch = c->pcm[d->speed];
			struct obj *dev = c->capture ? capture_device : playback_device;
			if (!dev || ch < 0)
				continue;
			struct obj *hardware = device_port(d, dev, c->capture, ch, false);
			if (!hardware && ch < 2)
				hardware = device_port(d, dev, c->capture, ch, true);
			struct obj *port = port_find(d, node->id, c->capture ? c->input : c->output,
						     !c->capture);
			make_link(d, c->capture ? hardware : port, c->capture ? port : hardware);
		}
	}
}

static bool routing_hardware_linked(struct data *d, struct obj *node, struct obj *device,
				    const struct routing_channel *channel)
{
	int pcm = channel->pcm[d->speed];
	if (!node || !device || pcm < 0)
		return false;
	struct obj *hardware = device_port(d, device, channel->capture, pcm, false);
	if (!hardware && pcm < 2)
		hardware = device_port(d, device, channel->capture, pcm, true);
	struct obj *port = port_find(d, node->id, channel->capture ? channel->input : channel->output,
				     !channel->capture);
	return hardware && port && link_confirmed(d, channel->capture ? hardware->id : port->id,
						 channel->capture ? port->id : hardware->id);
}

static void desktop_hardware_status(struct data *d)
{
	uint32_t playback[OFM_DESKTOP_PLAY_WORDS] = { 0 };
	uint32_t capture[OFM_DESKTOP_CAPTURE_WORDS] = { 0 };
	if (!d->core)
		goto done;
	struct obj *out = device_node(d, false);
	struct obj *in = device_node(d, true);
	for (int n = 0; n < d->n_nodes; n++) {
		const struct pw_node_cfg *cfg = &d->nodes[n]->cfg;
		if (cfg->aggregate && cfg->playback_enabled && out) {
			struct routing *r = routing_for_device(d, cfg->name);
			struct obj *node = r ? node_by_prefix(d, r->name, 1) : NULL;
			for (unsigned int i = 0; node && i + 1 < cfg->n_channels; i += 2) {
				bool complete = true;
				for (unsigned int side = 0; side < 2; side++) {
					char route_name[160];
					struct routing_channel *route = NULL;
					if (playback_port_name(d, cfg, i + side, "hardware_playback",
							       route_name, sizeof(route_name)) == 0)
						for (unsigned int ri = 0; ri < r->plan.count; ri++)
							if (!r->plan.channels[ri].capture &&
							    strcmp(r->plan.channels[ri].output,
								   route_name) == 0) {
								route = &r->plan.channels[ri];
								complete = complete &&
									routing_desktop_link(d, r, ri, false);
								break;
							}
					complete = complete && route &&
						routing_hardware_linked(d, node, out, route);
				}
				int first = cfg->desktop_chan[0][i];
				if (complete && first >= 0) {
					unsigned int bit = (unsigned int)first / 2;
					playback[bit / 32] |= 1u << (bit % 32);
				}
			}
		} else if (cfg->source && in) {
			struct routing *r = routing_for_device(d, cfg->device_name);
			struct obj *node = r ? node_by_prefix(d, r->name, 1) : NULL;
			unsigned int found = 0;
			bool complete = node != NULL;
			unsigned int channels = cfg->chan[0][1] >= 0 ? 2 : 1;
			for (unsigned int i = 0; r && i < r->plan.count; i++) {
				const struct routing_channel *channel = &r->plan.channels[i];
				if (!channel->capture || strcmp(channel->source_name, cfg->name))
					continue;
				found++;
				complete = complete &&
					routing_hardware_linked(d, node, in, channel) &&
					routing_desktop_link(d, r, i, false);
			}
			int slot = capture_level_slot(d, cfg->name);
			int first = cfg->chan[0][0];
			if (complete && found == channels && first >= 0 && slot != -2) {
				unsigned int bit = slot >= 0 ? (unsigned int)slot :
					(unsigned int)first * 2 + (channels == 2);
				capture[bit / 32] |= 1u << (bit % 32);
			}
		}
	}
done:
	memcpy(d->shm->desktop_play_link, playback, sizeof(playback));
	memcpy(d->shm->desktop_capture_link, capture, sizeof(capture));
}

/* Link each duplex Desktop Audio node to its assigned physical channels. */
static void relink(struct data *d)
{
	routing_link(d);
	unsigned int linked = 0;
	for (int i = 0; i < d->n_routings; i++) {
		struct routing *r = d->routings[i];
		struct obj *node = node_by_prefix(d, r->name, 1);
		bool complete = node != NULL;
		for (unsigned int ch = 0; node && ch < r->plan.count; ch++) {
			struct obj *device = r->plan.channels[ch].capture ?
				device_node(d, true) : device_node(d, false);
			complete = complete && routing_hardware_linked(
				d, node, device, &r->plan.channels[ch]) &&
				routing_desktop_link(d, r, ch, false);
		}
		linked += complete;
	}
	d->shm->pw_nodes = (uint32_t)d->n_routings;
	d->shm->pw_linked = linked;
	d->shm->sink_linked = d->n_routings > 0 && linked == (unsigned int)d->n_routings;
	desktop_hardware_status(d);
}

static void registry_global(void *data, uint32_t id, uint32_t permissions,
		const char *type, uint32_t version, const struct spa_dict *props)
{
	struct data *d = data;
	struct obj o = { .id = id };
	const char *v;

	if (props == NULL)
		return;

	if (strcmp(type, PW_TYPE_INTERFACE_Node) == 0) {
		o.type = 1;
		if ((v = spa_dict_lookup(props, PW_KEY_NODE_NAME)) == NULL)
			return;
		snprintf(o.name, sizeof(o.name), "%s", v);
		/* ALSA card properties may be present only in node info, not registry globals.
		 * WirePlumber normally publishes the card name as node.nick in the registry. */
		if ((v = spa_dict_lookup(props, "alsa.card_name")) != NULL ||
		    (v = spa_dict_lookup(props, "api.alsa.card.name")) != NULL ||
		    (v = spa_dict_lookup(props, PW_KEY_NODE_NICK)) != NULL)
			snprintf(o.card, sizeof(o.card), "%s", v);
	} else if (strcmp(type, PW_TYPE_INTERFACE_Port) == 0) {
		o.type = 2;
		if ((v = spa_dict_lookup(props, PW_KEY_PORT_NAME)) == NULL)
			return;
		snprintf(o.name, sizeof(o.name), "%s", v);
		if ((v = spa_dict_lookup(props, PW_KEY_NODE_ID)) == NULL)
			return;
		o.node_id = (uint32_t)atoi(v);
		v = spa_dict_lookup(props, PW_KEY_PORT_DIRECTION);
		o.dir_out = v && strcmp(v, "out") == 0;
	} else if (strcmp(type, PW_TYPE_INTERFACE_Link) == 0) {
		o.type = 3;
		if ((v = spa_dict_lookup(props, PW_KEY_LINK_OUTPUT_PORT)) == NULL)
			return;
		o.out_port = (uint32_t)atoi(v);
		if ((v = spa_dict_lookup(props, PW_KEY_LINK_INPUT_PORT)) == NULL)
			return;
		o.in_port = (uint32_t)atoi(v);
	} else {
		return;
	}

	if (d->n_objs >= MAX_OBJ) {
		if (!d->objs_full)
			fprintf(stderr, "openface-mixer: PipeWire has more than %d nodes, ports and "
				"links; the engine does not see the rest, so the playback sink "
				"may stay unlinked\n", MAX_OBJ);
		d->objs_full = true;
		return;
	}
	d->objs[d->n_objs++] = o;
	d->graph_dirty = true;
	d->graph_quiet_ticks = 0;
}

static void registry_global_remove(void *data, uint32_t id)
{
	struct data *d = data;
	struct obj *o = obj_find(d, id);
	if (o == NULL)
		return;
	*o = d->objs[--d->n_objs];
	d->graph_dirty = true;
	d->graph_quiet_ticks = 0;
}

static const struct pw_registry_events registry_events = {
	PW_VERSION_REGISTRY_EVENTS,
	.global = registry_global,
	.global_remove = registry_global_remove,
};

/* ---------- desktop sinks and sources ---------- */

static bool node_name_ok(const char *s)
{
	for (; *s; s++)
		if (!isalnum((unsigned char)*s) && *s != '_' && *s != '.' && *s != '-')
			return false;
	return true;
}

/* Text that can go between the quotes of the module's arguments: no quote, backslash or
 * control character. */
static bool node_desc_ok(const char *s)
{
	if (*s == '\0')
		return false;
	for (; *s; s++)
		if ((unsigned char)*s < 0x20 || *s == 0x7f || *s == '"' || *s == '\\')
			return false;
	return true;
}

static bool desktop_layout_parse(const char *text, enum desktop_layout *layout,
				 unsigned int *pairs)
{
	static const struct {
		const char *name;
		enum desktop_layout layout;
		unsigned int pairs;
	} layouts[] = {
		{ "stereo", DESKTOP_STEREO, 1 }, { "quad", DESKTOP_QUAD, 2 },
		{ "5.1", DESKTOP_51, 3 }, { "6.0-front", DESKTOP_60_FRONT, 3 },
		{ "7.1", DESKTOP_71, 4 }, { "cube", DESKTOP_CUBE, 4 },
	};
	for (size_t i = 0; i < sizeof(layouts) / sizeof(layouts[0]); i++)
		if (strcmp(text, layouts[i].name) == 0) {
			*layout = layouts[i].layout;
			*pairs = layouts[i].pairs;
			return true;
		}
	return false;
}

static bool desktop_map_value(char **cursor, int *value)
{
	char *end;
	errno = 0;
	long parsed = strtol(*cursor, &end, 10);
	if (errno || end == *cursor || parsed < -1 || parsed >= N_PLAY)
		return false;
	*cursor = end;
	*value = (int)parsed;
	return true;
}

/* sinks.conf has legacy per-pair lines and grouped duplex-device lines:
 *	sink-device NAME LAYOUT [L1 R1 L2 R2 L4 R4]... DESCRIPTION
 *	duplex-device NAME LAYOUT ENABLED [L1 R1 L2 R2 L4 R4]... DESCRIPTION
 *	source-device DEVICE SOURCE [L1 R1 L2 R2 L4 R4] DESCRIPTION
 * Empty lines and lines starting with # are skipped. */
static int nodes_parse_entries(char *text, struct pw_node_cfg *cfg, int max)
{
	int n = 0;
	char *save = NULL;

	memset(cfg, 0, sizeof(*cfg) * max);
	for (char *line = strtok_r(text, "\n", &save); line; line = strtok_r(NULL, "\n", &save)) {
		char kind[16], *desc;
		int ch[6], off = -1;
		size_t len;

		if (line[0] == '#' || line[strspn(line, " \t\r")] == '\0')
			continue;
		if (n == max)
			return -1;
		if (sscanf(line, "%15s", kind) != 1)
			return -1;
		struct pw_node_cfg *c = &cfg[n++];
		if (strcmp(kind, "sink-device") == 0 ||
		    strcmp(kind, "duplex-device") == 0) {
			char layout_name[16];
			unsigned int pairs;
			char *cursor;
			int enabled = 1;
			int parsed = strcmp(kind, "duplex-device") == 0 ?
				sscanf(line, "%*15s %63s %15s %d %n", c->name, layout_name,
				       &enabled, &off) :
				sscanf(line, "%*15s %63s %15s %n", c->name, layout_name, &off);
			if (parsed != (strcmp(kind, "duplex-device") == 0 ? 3 : 2) ||
			    off < 0 || !node_name_ok(c->name) ||
			    (enabled != 0 && enabled != 1) ||
			    !desktop_layout_parse(layout_name, &c->layout, &pairs))
				return -1;
			cursor = line + off;
			c->source = false;
			c->link = false;
			c->aggregate = true;
			c->playback_enabled = enabled;
			c->n_channels = pairs * 2;
			for (unsigned int pair = 0; pair < pairs; pair++) {
				for (int mode = 0; mode < 3; mode++) {
					int left, right;
					if (!desktop_map_value(&cursor, &left) ||
					    !desktop_map_value(&cursor, &right) ||
					    (left < 0) != (right < 0) || (mode == 0 && left < 0))
						return -1;
					c->desktop_chan[mode][2 * pair] = (int8_t)left;
					c->desktop_chan[mode][2 * pair + 1] = (int8_t)right;
				}
			}
			desc = cursor + strspn(cursor, " \t");
			len = strlen(desc);
			while (len && (desc[len - 1] == '\r' || desc[len - 1] == ' '))
				desc[--len] = '\0';
			if (!node_desc_ok(desc) || len >= sizeof(c->desc))
				return -1;
			memcpy(c->desc, desc, len + 1);
			for (unsigned int channel = 0; channel < c->n_channels; channel++) {
				int written = snprintf(c->channel_names[channel],
						       sizeof(c->channel_names[channel]),
						       "%s Pair %u/audio_in %u", c->desc,
						       channel / 2 + 1, channel % 2 + 1);
				if (written < 0 || (size_t)written >=
						    sizeof(c->channel_names[channel]))
					return -1;
			}
			continue;
		}
		if (strcmp(kind, "source-device") == 0) {
			if (sscanf(line, "%*15s %63s %63s %d %d %d %d %d %d %n",
				   c->device_name, c->name, &ch[0], &ch[1], &ch[2], &ch[3],
				   &ch[4], &ch[5], &off) != 8 || off < 0 ||
			    !node_name_ok(c->device_name))
				return -1;
		} else if (sscanf(line, "%15s %63s %d %d %d %d %d %d %n", kind, c->name, &ch[0],
				  &ch[1], &ch[2], &ch[3], &ch[4], &ch[5], &off) != 8 || off < 0)
			return -1;
		desc = line + off;
		len = strlen(desc);
		while (len && (desc[len - 1] == '\r' || desc[len - 1] == ' '))
			desc[--len] = '\0';
		c->source = strcmp(kind, "source") == 0 || strcmp(kind, "source-device") == 0;
		c->link = strcmp(kind, "sink-unlinked") != 0;
		if ((!c->source && strcmp(kind, "sink") != 0 &&
		     strcmp(kind, "sink-unlinked") != 0) || !node_name_ok(c->name) ||
		    !node_desc_ok(desc) || len >= sizeof(c->desc))
			return -1;
		memcpy(c->desc, desc, len + 1);
		for (int m = 0; m < 3; m++) {
			int l = ch[2 * m], r = ch[2 * m + 1];
			if (l < -1 || l >= N_PLAY || r < -1 || r >= N_PLAY || (l < 0 && r >= 0) ||
			    (!c->source && (l < 0) != (r < 0)))
				return -1;
			c->chan[m][0] = (int8_t)l;
			c->chan[m][1] = (int8_t)r;
		}
	}
	return n;
}

static int desktop_channel_name(char *port, const char *label, unsigned int side)
{
	const char *pair = strrchr(label, ' ');
	if (pair && pair[1] >= '0' && pair[1] <= '9') {
		char *slash, *end;
		errno = 0;
		long first = strtol(pair + 1, &slash, 10);
		if (!errno && slash != pair + 1 && *slash == '/' &&
		    slash[1] >= '0' && slash[1] <= '9') {
			errno = 0;
			long second = strtol(slash + 1, &end, 10);
			if (!errno && end != slash + 1 && *end == '\0' && first < LONG_MAX &&
			    first > 0 && second == first + 1)
				return snprintf(port, MAX_CHANNEL_NAME, "%.*s %ld/audio_in %u",
						(int)(pair - label), label, side ? second : first,
						side + 1);
		}
	}
	return snprintf(port, MAX_CHANNEL_NAME, "%s/audio_in %u", label, side + 1);
}

/* Collect legacy output pairs, then associate legacy capture entries with the first device. */
static int nodes_parse(char *text, struct pw_node_cfg *cfg, int max)
{
	struct pw_node_cfg entries[MAX_NODES], desktop = { 0 };
	unsigned int pairs = 0;
	int n, out = 0;

	if (max < 1 || max > MAX_NODES)
		return -1;
	n = nodes_parse_entries(text, entries, max);
	if (n < 0)
		return -1;
	memset(cfg, 0, sizeof(*cfg) * max);

	for (int i = 0; i < n; i++) {
		struct pw_node_cfg *entry = &entries[i];
		if (entry->aggregate) {
			if (out == max)
				return -1;
			cfg[out++] = *entry;
		} else if (!entry->source && !entry->link) {
			const char *label = strncmp(entry->desc, "ofm:", 4) == 0 ?
				entry->desc + 4 : entry->desc;
			if (pairs == MAX_SINK_PAIRS || *label == '\0')
				return -1;
			for (int side = 0; side < 2; side++) {
				char *port = desktop.channel_names[pairs * 2 + side];
				if (desktop_channel_name(port, label, (unsigned int)side) >=
				    MAX_CHANNEL_NAME)
					return -1;
				for (int mode = 0; mode < 3; mode++)
					desktop.desktop_chan[mode][pairs * 2 + side] =
						entry->chan[mode][side];
			}
			pairs++;
		} else {
			if (out == max)
				return -1;
			cfg[out++] = *entry;
		}
	}

	if (pairs) {
		if (out == max)
			return -1;
		desktop.source = false;
		desktop.link = false;
		desktop.aggregate = true;
		desktop.playback_enabled = true;
		desktop.n_channels = pairs * 2;
		snprintf(desktop.name, sizeof(desktop.name), "ofm");
		snprintf(desktop.desc, sizeof(desktop.desc), "Openface Mixer Desktop Audio");
		memmove(cfg + 1, cfg, out * sizeof(*cfg));
		cfg[0] = desktop;
		out++;
	}
	const char *first_device = NULL;
	for (int i = 0; i < out; i++)
		if (cfg[i].aggregate) {
			first_device = cfg[i].name;
			break;
		}
	for (int i = 0; i < out; i++) {
		if (!cfg[i].source)
			continue;
		if (cfg[i].device_name[0] == '\0') {
			if (!first_device)
				continue;
			snprintf(cfg[i].device_name, sizeof(cfg[i].device_name), "%s", first_device);
		}
		bool found = false;
		for (int j = 0; j < out; j++)
			found = found || (cfg[j].aggregate &&
					  strcmp(cfg[j].name, cfg[i].device_name) == 0);
		if (!found)
			return -1;
	}
	return out;
}

/* Without a sinks.conf, or with one that is damaged, no desktop device is selected. */
static int nodes_default(const struct data *d, struct pw_node_cfg *cfg)
{
	(void)d;
	memset(cfg, 0, sizeof(*cfg));
	return 0;
}

/* What the virtual desktop sinks should be now: sinks.conf, or none. */
static int nodes_read(const struct data *d, struct pw_node_cfg *cfg)
{
	char path[512], text[16384];
	config_path(d, NODES_FILE, path, sizeof(path));
	FILE *f = fopen(path, "r");
	if (f == NULL) {
		if (errno != ENOENT)
			fprintf(stderr, "openface-mixer: cannot read %s: %m\n", path);
		return nodes_default(d, cfg);
	}
	size_t len = fread(text, 1, sizeof(text), f);
	bool whole = feof(f) && !ferror(f);
	fclose(f);
	int n = -1;
	if (whole && len < sizeof(text)) {
		text[len] = '\0';
		n = nodes_parse(text, cfg, MAX_NODES);
	}
	if (n < 0) {
		fprintf(stderr, "openface-mixer: %s is damaged; ignoring it and making no desktop "
			"audio devices\n", path);
		return nodes_default(d, cfg);
	}
	return n;
}

static void nodes_apply(struct data *d)
{
	for (int i = 0; i < d->n_nodes; i++) {
		struct pw_node *n = d->nodes[i];
		bool wanted = d->core && !d->pw_lost && !d->no_sink &&
			d->be->is_open(d->hw) && n->cfg.aggregate && n->cfg.playback_enabled;
		if (wanted && !n->module)
			d->pw->load(d, n);
		else if (!wanted && n->module)
			d->pw->unload(d, n);
	}
}

static bool node_same_device(const struct pw_node_cfg *old, const struct pw_node_cfg *next)
{
	if (!old->source || !next->source)
		return memcmp(old, next, sizeof(*old)) == 0;
	if ((old->chan[0][1] >= 0) != (next->chan[0][1] >= 0))
		return false;
	struct pw_node_cfg copy = *old;
	memcpy(copy.chan, next->chan, sizeof(copy.chan));
	return memcmp(&copy, next, sizeof(copy)) == 0;
}

/* Reads the list again (the GUI changed it). Sinks and sources that are still the same keep
 * their loopback, so the programs playing to them carry on. */
static void nodes_load(struct data *d)
{
	struct pw_node_cfg cfg[MAX_NODES];
	struct pw_node *now[MAX_NODES] = { NULL };
	capture_levels_load(d, false);
	int n = nodes_read(d, cfg);

	for (int i = 0; i < n; i++) {
		for (int j = 0; j < d->n_nodes && now[i] == NULL; j++)
			if (d->nodes[j] && node_same_device(&d->nodes[j]->cfg, &cfg[i]))
				now[i] = d->nodes[j], d->nodes[j] = NULL;
		if (now[i] == NULL && (now[i] = calloc(1, sizeof(*now[i]))) != NULL)
			now[i]->cfg = cfg[i];
		else if (now[i])
			now[i]->cfg = cfg[i];
	}
	for (int j = 0; j < d->n_nodes; j++) {
		if (d->nodes[j] && d->nodes[j]->module)
			d->pw->unload(d, d->nodes[j]);
		free(d->nodes[j]);
	}
	d->n_nodes = 0;
	for (int i = 0; i < n; i++)
		if (now[i])
			d->nodes[d->n_nodes++] = now[i];
}

static void nodes_free(struct data *d)
{
	for (int i = 0; i < d->n_nodes; i++)
		free(d->nodes[i]);
	d->n_nodes = 0;
}

static void node_destroyed(void *data)
{
	struct pw_node *n = data;
	spa_hook_remove(&n->module_listener);
	n->module = NULL;
	n->linked = false;
}

static const struct pw_impl_module_events node_module_events = {
	PW_VERSION_IMPL_MODULE_EVENTS,
	.destroy = node_destroyed,
};

/* Legacy individual sinks keep playback-sink priority on their first sink. */
static int args_append(char *args, size_t len, size_t *used, const char *format, ...)
{
	va_list ap;
	int n;

	if (*used >= len)
		return -1;
	va_start(ap, format);
	n = vsnprintf(args + *used, len - *used, format, ap);
	va_end(ap);
	if (n < 0 || (size_t)n >= len - *used)
		return -1;
	*used += (size_t)n;
	return 0;
}

static const char *desktop_channel_position(const struct pw_node_cfg *cfg, unsigned int channel)
{
	/* Standard layouts let GNOME's speaker test identify the selected stereo pairs. */
	static const char *const stereo[] = { "FL", "FR" };
	static const char *const quad[] = { "FL", "FR", "RL", "RR" };
	static const char *const five_one[] = { "FL", "FR", "FC", "LFE", "SL", "SR" };
	static const char *const six_zero_front[] = { "FL", "FR", "FLC", "FRC", "SL", "SR" };
	static const char *const seven_one[] = {
		"FL", "FR", "FC", "LFE", "RL", "RR", "SL", "SR"
	};
	static const char *const cube[] = {
		"FL", "FR", "RL", "RR", "TFL", "TFR", "TRL", "TRR"
	};
	static const char *const extended[] = {
		"FL", "FR", "RL", "RR", "TFL", "TFR", "TRL", "TRR",
		"FLC", "FRC", "RLC", "RRC", "SL", "SR", "FLW", "FRW",
		"FLH", "FRH", "TFLC", "TFRC", "TSL", "TSR"
	};

	switch (cfg->layout) {
	case DESKTOP_STEREO: return stereo[channel];
	case DESKTOP_QUAD: return quad[channel];
	case DESKTOP_51: return five_one[channel];
	case DESKTOP_60_FRONT: return six_zero_front[channel];
	case DESKTOP_71: return seven_one[channel];
	case DESKTOP_CUBE: return cube[channel];
	default: break;
	}
	if (cfg->n_channels == 2)
		return stereo[channel];
	if (cfg->n_channels == 4)
		return quad[channel];
	if (cfg->n_channels == 6)
		return six_zero_front[channel];
	if (cfg->n_channels == 8)
		return cube[channel];
	return channel < sizeof(extended) / sizeof(extended[0]) ? extended[channel] : NULL;
}

static int playback_port_name(const struct data *d, const struct pw_node_cfg *cfg,
			      unsigned int channel, const char *kind, char *name, size_t size)
{
	const char *channel_name = cfg->channel_names[channel];
	const char *position = desktop_channel_position(cfg, channel);
	char suffix[32], aux[16];
	int pcm = cfg->desktop_chan[0][channel];
	snprintf(suffix, sizeof(suffix), "/audio_in %u", channel % 2 + 1);
	size_t channel_name_len = strlen(channel_name), suffix_len = strlen(suffix);

	if (channel_name_len <= suffix_len ||
	    strcmp(channel_name + channel_name_len - suffix_len, suffix) != 0 ||
	    pcm < 0)
		return -1;
	if (!position) {
		snprintf(aux, sizeof(aux), "AUX%u", channel - 22);
		position = aux;
	}
	int written = snprintf(name, size, "%s:ofm:%s/%.*s %d:%s", d->be->key, kind,
			       (int)(channel_name_len - suffix_len), channel_name,
			       pcm + 1, position);
	return written >= 0 && (size_t)written < size ? 0 : -1;
}

static const char *capture_port_label(const struct data *d, const struct pw_node_cfg *cfg)
{
	const char *label = strncmp(cfg->desc, "ofm:", 4) == 0 ? cfg->desc + 4 : cfg->desc;
	char prefix[128];
	int len = snprintf(prefix, sizeof(prefix), "%s Input ", d->be->name);

	if (len > 0 && (size_t)len < sizeof(prefix) &&
	    strncmp(label, prefix, (size_t)len) == 0)
		label += len;
	return label;
}

static int node_args(const struct data *d, const struct pw_node *n, char *args, size_t len)
{
	const struct pw_node_cfg *c = &n->cfg;
	const char *pos = c->chan[d->speed][1] < 0 ? "MONO" : "FL FR";
	char description[128];
	int written;
	bool first = true;

	written = snprintf(description, sizeof(description), "%s: %s", d->be->key, c->desc);
	if (written < 0 || (size_t)written >= sizeof(description))
		return -1;
	if (c->aggregate) {
		size_t used = 0;
		if (args_append(args, len, &used,
				"{ node.description = \"%s\" node.group = \"OpenfaceMixer\""
				" application.name = \"Openface Mixer\" audio.position = [",
				description) < 0)
			return -1;
		for (unsigned int i = 0; i < c->n_channels; i++) {
			const char *position = desktop_channel_position(c, i);
			if (position ? args_append(args, len, &used, " %s", position) < 0 :
				       args_append(args, len, &used, " AUX%u",
						   i - 22) < 0)
				return -1;
		}
		if (args_append(args, len, &used,
				" ] capture.props = { node.name = \"%s\" media.class = Audio/Sink"
				" monitor.channel-volumes = true"
				" node.device-port-name-prefix = \"\" node.channel-names = [",
				c->name) < 0)
			return -1;
		for (unsigned int i = 0; i < c->n_channels; i++)
			if (args_append(args, len, &used, " \"%s\"", c->channel_names[i]) < 0)
				return -1;
		if (args_append(args, len, &used,
				" ] }"
				" playback.props = { node.name = \"%s.monitor\" node.autoconnect = false"
				" node.dont-reconnect = true } }", c->name) < 0)
			return -1;
		return 0;
	}

	for (int i = 0; i < d->n_nodes && d->nodes[i] != n; i++)
		first = first && d->nodes[i]->cfg.source;
	if (c->source)
		written = snprintf(args, len,
			"{ node.description = \"%s\" node.group = \"OpenfaceMixer\""
			"  capture.props = { node.name = \"%s.in\" node.autoconnect = false"
			"                    node.dont-reconnect = true audio.position = [ %s ] }"
			"  playback.props = { node.name = \"%s\" media.class = Audio/Source"
			"                     audio.position = [ %s ] } }",
			description, c->name, pos, c->name, pos);
	else
		written = snprintf(args, len,
			"{ node.description = \"%s\" node.group = \"OpenfaceMixer\""
			"  capture.props = { node.name = \"%s\" media.class = Audio/Sink"
			"                    audio.position = [ FL FR ]%s }"
			"  playback.props = { node.name = \"%s.out\" node.autoconnect = false"
			"                     node.dont-reconnect = true audio.position = [ FL FR ] } }",
			description, c->name,
			first ? " priority.session = 100 priority.driver = 100" : "",
			c->name);
	return written >= 0 && (size_t)written < len ? 0 : -1;
}

static void node_load(struct data *d, struct pw_node *n)
{
	char args[16384];
	if (node_args(d, n, args, sizeof(args)) < 0) {
		fprintf(stderr, "openface-mixer: arguments too long for %s\n", n->cfg.desc);
		return;
	}
	n->module = pw_context_load_module(d->context, "libpipewire-module-loopback", args, NULL);
	if (n->module == NULL) {
		fprintf(stderr, "openface-mixer: could not create %s: %m\n", n->cfg.desc);
		return;
	}
	pw_impl_module_add_listener(n->module, &n->module_listener, &node_module_events, n);
}

static void node_unload(struct data *d, struct pw_node *n)
{
	pw_impl_module_destroy(n->module);   /* node_destroyed() lets go of it */
}

/* ---------- application routing ports ---------- */

static int routing_plan_make_for_device(const struct data *d,
					const struct pw_node_cfg *device,
					struct routing_plan *plan)
{
	memset(plan, 0, sizeof(*plan));
	for (int n = 0; n < d->n_nodes; n++) {
		const struct pw_node_cfg *cfg = &d->nodes[n]->cfg;
		unsigned int channels;

		if (cfg == device && cfg->aggregate && cfg->playback_enabled)
			channels = cfg->n_channels;
		else if (cfg->source && strcmp(cfg->device_name, device->name) == 0)
			channels = cfg->chan[0][1] >= 0 || cfg->chan[1][1] >= 0 ||
				   cfg->chan[2][1] >= 0 ? 2 : 1;
		else
			continue;
		for (unsigned int i = 0; i < channels; i++) {
			if (plan->count == MAX_ROUTING_CHANNELS)
				return -1;
			struct routing_channel *c = &plan->channels[plan->count++];
			c->capture = cfg->source;
			c->gain_slot = c->capture ? capture_level_slot(d, cfg->name) : -1;
			int in, out;
			if (c->capture) {
				snprintf(c->source_name, sizeof(c->source_name), "%s", cfg->name);
				const char *label = capture_port_label(d, cfg);
				const char *position = channels == 1 ? "MONO" :
					(i == 0 ? "FL" : "FR");
				in = snprintf(c->input, sizeof(c->input),
					      "%s:ofm:hardware_capture/%s:%s", d->be->key,
					      label, position);
				out = snprintf(c->output, sizeof(c->output),
					       "%s:ofm:capture/%s:%s", d->be->key,
					       label, position);
			} else {
				if (playback_port_name(d, cfg, i, "playback", c->input,
						       sizeof(c->input)) < 0 ||
				    playback_port_name(d, cfg, i, "hardware_playback", c->output,
						       sizeof(c->output)) < 0)
					return -1;
				in = (int)strlen(c->input);
				out = (int)strlen(c->output);
			}
			if (in < 0 || (size_t)in >= sizeof(c->input) ||
			    out < 0 || (size_t)out >= sizeof(c->output))
				return -1;
			for (int mode = 0; mode < 3; mode++)
				c->pcm[mode] = c->capture ? cfg->chan[mode][i] :
							     cfg->desktop_chan[mode][i];
		}
	}
	return 0;
}

static int routing_plan_make(const struct data *d, struct routing_plan *plan)
{
	memset(plan, 0, sizeof(*plan));
	for (int n = 0; n < d->n_nodes; n++) {
		const struct pw_node_cfg *device = &d->nodes[n]->cfg;
		if (!device->aggregate)
			continue;
		struct routing_plan current;
		if (routing_plan_make_for_device(d, device, &current) < 0 ||
		    current.count > MAX_ROUTING_CHANNELS - plan->count)
			return -1;
		memcpy(&plan->channels[plan->count], current.channels,
		       current.count * sizeof(current.channels[0]));
		plan->count += current.count;
	}
	return 0;
}

static void routing_process(void *data, struct spa_io_position *position)
{
	struct routing *r = data;
	uint32_t frames = position->clock.duration;
	size_t bytes = frames * sizeof(float);
	for (unsigned int i = 0; i < r->plan.count; i++) {
		const float *in = pw_filter_get_dsp_buffer(r->inputs[i], frames);
		float *out = pw_filter_get_dsp_buffer(r->outputs[i], frames);
		if (out) {
			if (!in)
				memset(out, 0, bytes);
			else if (!r->plan.channels[i].capture)
				memcpy(out, in, bytes);
			else {
				float gain = capture_gain_load(r->shm, r->plan.channels[i].gain_slot);
				for (uint32_t n = 0; n < frames; n++)
					out[n] = in[n] * gain;
			}
		}
	}
}

static void routing_state(void *data, enum pw_filter_state old,
			  enum pw_filter_state state, const char *error)
{
	struct routing *r = data;
	(void)old;
	if (state == PW_FILTER_STATE_ERROR) {
		fprintf(stderr, "openface-mixer: application routing failed: %s\n",
			error ? error : "unknown PipeWire error");
		r->error = true;
	}
}

static const struct pw_filter_events routing_events = {
	PW_VERSION_FILTER_EVENTS,
	.state_changed = routing_state,
	.process = routing_process,
};

static void routing_source_destroyed(void *data)
{
	struct routing *r = data;
	spa_hook_remove(&r->source_listener);
	r->source_module = NULL;
	r->error = true;
}

static const struct pw_impl_module_events routing_source_events = {
	PW_VERSION_IMPL_MODULE_EVENTS,
	.destroy = routing_source_destroyed,
};

static void routing_drop(struct data *d)
{
	d->routing = NULL;
	for (int i = 0; i < d->n_routings; i++) {
		struct routing *r = d->routings[i];
		if (r->source_module)
			pw_impl_module_destroy(r->source_module);
		spa_hook_remove(&r->listener);
		pw_filter_destroy(r->filter);
		free(r);
		d->routings[i] = NULL;
	}
	d->n_routings = 0;
}

static void *routing_port(struct pw_filter *filter, enum pw_direction direction, const char *name)
{
	struct pw_properties *props = pw_properties_new(PW_KEY_FORMAT_DSP, "32 bit float mono audio",
						      PW_KEY_PORT_NAME, name, NULL);
	if (!props)
		return NULL;
	return pw_filter_add_port(filter, direction, PW_FILTER_PORT_FLAG_MAP_BUFFERS, 1,
				  props, NULL, 0);
}

static const char *capture_position(unsigned int index, unsigned int count, char *aux, size_t size)
{
	static const char *const positions[] = {
		"FL", "FR", "FC", "LFE", "RL", "RR", "SL", "SR", "FLC", "FRC", "RC", "TC",
		"TFL", "TFC", "TFR", "TRL", "TRC", "TRR", "RLC", "RRC", "FLW", "FRW", "LFE2",
		"FLH", "FCH", "FRH", "TFLC", "TFRC", "TSL", "TSR", "LLFE", "RLFE"
	};
	if (count == 1)
		return "MONO";
	if (index < sizeof(positions) / sizeof(positions[0]))
		return positions[index];
	snprintf(aux, size, "AUX%u", index - (unsigned int)(sizeof(positions) / sizeof(positions[0])));
	return aux;
}

static int routing_source_args(const struct data *d, const struct pw_node_cfg *device,
			       const struct routing *r, char *args, size_t len)
{
	unsigned int count = 0;
	for (unsigned int i = 0; i < r->plan.count; i++)
		count += r->plan.channels[i].capture;
	if (!count)
		return 0;
	if (count > 32)
		return -1;
	size_t used = 0;
	if (args_append(args, len, &used,
			"{ node.description = \"%s: %s\" node.group = \"OpenfaceMixer\""
			" application.name = \"Openface Mixer\" audio.position = [",
			d->be->key, device->desc) < 0)
		return -1;
	for (unsigned int i = 0; i < count; i++) {
		char aux[16];
		if (args_append(args, len, &used, " %s",
				capture_position(i, count, aux, sizeof(aux))) < 0)
			return -1;
	}
	if (args_append(args, len, &used,
			" ] capture.props = { node.name = \"%s.in\" node.autoconnect = false"
			" node.dont-reconnect = true }"
			" playback.props = { node.name = \"%s\" media.class = Audio/Source } }",
			r->source_name, r->source_name) < 0)
		return -1;
	return 1;
}

static void links_free(struct data *d);

static bool routing_update_mappings(struct data *d)
{
	int count = 0;
	bool changed = false;
	for (int i = 0; i < d->n_nodes; i++) {
		const struct pw_node_cfg *device = &d->nodes[i]->cfg;
		if (!device->aggregate)
			continue;
		struct routing_plan plan;
		if (routing_plan_make_for_device(d, device, &plan) < 0)
			return false;
		if (!plan.count)
			continue;
		struct routing *r = routing_for_device(d, device->name);
		if (!r || r->error || r->plan.count != plan.count)
			return false;
		count++;
		for (unsigned int j = 0; j < plan.count; j++) {
			struct routing_channel old = r->plan.channels[j];
			if (memcmp(old.pcm, plan.channels[j].pcm, sizeof(old.pcm)) != 0)
				changed = true;
			memcpy(old.pcm, plan.channels[j].pcm, sizeof(old.pcm));
			if (memcmp(&old, &plan.channels[j], sizeof(old)) != 0)
				return false;
		}
	}
	if (count != d->n_routings)
		return false;
	if (changed) {
		links_free(d);
		for (int i = 0; i < d->n_nodes; i++) {
			const struct pw_node_cfg *device = &d->nodes[i]->cfg;
			struct routing *r = device->aggregate ? routing_for_device(d, device->name) : NULL;
			if (!r)
				continue;
			struct routing_plan plan;
			if (routing_plan_make_for_device(d, device, &plan) < 0)
				return false;
			for (unsigned int j = 0; j < plan.count; j++)
				memcpy(r->plan.channels[j].pcm, plan.channels[j].pcm,
				       sizeof(r->plan.channels[j].pcm));
		}
		d->graph_dirty = true;
		d->graph_quiet_ticks = 0;
	}
	return true;
}

static void routing_sync(struct data *d)
{
	if (!d->core || d->pw_lost || d->no_sink || !d->be->is_open(d->hw)) {
		routing_drop(d);
		return;
	}
	struct routing_plan combined;
	if (routing_plan_make(d, &combined) < 0) {
		fprintf(stderr, "openface-mixer: desktop device routing exceeds its channel limit\n");
		routing_drop(d);
		return;
	}
	if (routing_update_mappings(d))
		return;
	routing_drop(d);
	for (int i = 0; i < d->n_nodes; i++) {
		const struct pw_node_cfg *device = &d->nodes[i]->cfg;
		if (!device->aggregate)
			continue;
		struct routing_plan plan;
		if (routing_plan_make_for_device(d, device, &plan) < 0) {
			fprintf(stderr, "openface-mixer: cannot construct duplex device ports\n");
			routing_drop(d);
			return;
		}
		if (!plan.count)
			continue;
		struct routing *r = calloc(1, sizeof(*r));
		if (!r) {
			fprintf(stderr, "openface-mixer: cannot allocate duplex device routing\n");
			routing_drop(d);
			return;
		}
		snprintf(r->device_name, sizeof(r->device_name), "%s", device->name);
		snprintf(r->name, sizeof(r->name), "%s.routing", device->name);
		snprintf(r->source_name, sizeof(r->source_name), "%s.capture", device->name);
		r->plan = plan;
		r->shm = d->shm;
		char description[160];
		snprintf(description, sizeof(description), "%s: %s", d->be->key, device->desc);
		struct pw_properties *props = pw_properties_new(PW_KEY_NODE_NAME, r->name,
				PW_KEY_NODE_DESCRIPTION, description, PW_KEY_MEDIA_CLASS, "Audio/Duplex",
				PW_KEY_MEDIA_TYPE, "Audio", PW_KEY_MEDIA_CATEGORY, "Duplex",
				PW_KEY_MEDIA_ROLE, "DSP", PW_KEY_NODE_AUTOCONNECT, "false",
				"node.virtual", "true", "wireplumber.is-virtual", "true", NULL);
		if (!props) {
			fprintf(stderr, "openface-mixer: cannot allocate duplex device properties\n");
			free(r);
			routing_drop(d);
			return;
		}
		r->filter = pw_filter_new(d->core, r->name, props);
		if (!r->filter) {
			fprintf(stderr, "openface-mixer: cannot create duplex device %s: %m\n",
				device->desc);
			free(r);
			routing_drop(d);
			return;
		}
		pw_filter_add_listener(r->filter, &r->listener, &routing_events, r);
		d->routings[d->n_routings++] = r;
		if (!d->routing)
			d->routing = r;
		for (unsigned int channel = 0; channel < plan.count; channel++) {
			r->inputs[channel] = routing_port(r->filter, PW_DIRECTION_INPUT,
							 plan.channels[channel].input);
			r->outputs[channel] = routing_port(r->filter, PW_DIRECTION_OUTPUT,
							  plan.channels[channel].output);
			if (!r->inputs[channel] || !r->outputs[channel]) {
				fprintf(stderr, "openface-mixer: cannot create duplex device port\n");
				routing_drop(d);
				return;
			}
		}
		int result = pw_filter_connect(r->filter, PW_FILTER_FLAG_RT_PROCESS, NULL, 0);
		if (result < 0) {
			fprintf(stderr, "openface-mixer: cannot connect duplex device %s: %s\n",
				device->desc, strerror(-result));
			routing_drop(d);
			return;
		}
		char args[16384];
		int source = routing_source_args(d, device, r, args, sizeof(args));
		if (source < 0) {
			fprintf(stderr, "openface-mixer: desktop device %s exceeds 32 capture channels"
				" or its source arguments are too long\n", device->desc);
			routing_drop(d);
			return;
		}
		if (source) {
			r->source_module = pw_context_load_module(
				d->context, "libpipewire-module-loopback", args, NULL);
			if (!r->source_module) {
				fprintf(stderr, "openface-mixer: cannot create desktop source %s: %m\n",
					device->desc);
				routing_drop(d);
				return;
			}
			pw_impl_module_add_listener(r->source_module, &r->source_listener,
						    &routing_source_events, r);
		}
	}
}

/* ---------- hardware mixer ---------- */

/* The device is retried every second, so one that is lost again right after each open is logged
 * for the first two rounds and then once in HW_LOG_EVERY. */
static bool hw_log(const struct data *d)
{
	return d->hw_fails < 2 || d->hw_fails % HW_LOG_EVERY == 0;
}

static void hw_lost(struct data *d, int err)
{
	if (hw_log(d))
		fprintf(stderr, "openface-mixer: lost the %s mixer: %d%s\n", d->be->name, err,
			d->hw_fails ? " (still failing)" : "");
	d->hw_fails++;
	d->be->close(d->hw);
	d->shm->hw_state = err == -ENODATA ? DFU_STATE_NO_REPLY : DFU_STATE_ERROR;
	d->shm->hw_nodes = 0;
	d->shm->rate = 0;
}

static void *meter_thread(void *userdata)
{
	struct data *d = userdata;
	struct ofm_shm *s = d->shm;

	pthread_mutex_lock(&d->usb_lock);
	while (!d->meter_quit) {
		int r = -1;
		if (d->be->is_open(d->hw) && !d->hw_need_full)
			r = d->be->meters(d->hw, s);
		s->hw_levels = r == 0;

		/* the wait lets go of usb_lock; hw_tick ends it early when a GUI starts to look */
		unsigned int us = d->watched ? d->be->meter_us : d->be->meter_idle_us;
		struct timespec until;
		clock_gettime(CLOCK_MONOTONIC, &until);
		until.tv_sec += us / 1000000;
		until.tv_nsec += us % 1000000 * 1000L;
		if (until.tv_nsec >= 1000000000L) {
			until.tv_sec++;
			until.tv_nsec -= 1000000000L;
		}
		pthread_cond_timedwait(&d->meter_wake, &d->usb_lock, &until);
	}
	pthread_mutex_unlock(&d->usb_lock);
	return NULL;
}

/* A GUI that reads the meters moves its heartbeat with every read. While it does, the meter
 * thread reads the device at the full rate, and it is woken at once when the reading starts. */
static void watch_gui(struct data *d)
{
	if (d->shm->gui_heartbeat != d->gui_heartbeat) {
		d->gui_heartbeat = d->shm->gui_heartbeat;
		d->gui_seen = d->hw_ticks;
		if (!d->watched)
			pthread_cond_signal(&d->meter_wake);
		d->watched = true;
	} else if (d->hw_ticks - d->gui_seen >= HW_WATCH_TICKS) {
		d->watched = false;
	}
}

static void hw_tick_locked(struct data *d)
{
	struct ofm_shm *s = d->shm;
	const struct ofm_backend *be = d->be;
	bool reset = false;
	int r;

	d->hw_ticks++;
	s->heartbeat++;
	watch_gui(d);

	if (!be->is_open(d->hw)) {
		if (d->hw_ticks % HW_RETRY_TICKS != 1)
			return;
		s->hw_state = be->open(d->hw);
		if (be->out_node)
			relink(d);   /* its PipeWire node is known by name once the unit is found */
		if (!be->is_open(d->hw))
			return;
		d->hw_need_full = true;
		d->hw_opened = d->hw_ticks;
		if (hw_log(d))
			fprintf(stderr, "openface-mixer: opened the %s mixer\n", be->name);
	}

	if (d->hw_need_full || d->hw_ticks % HW_STATUS_TICKS == 0) {
		r = be->status(d->hw, s, &reset);
		if (r < 0) {
			hw_lost(d, r);
			return;
		}
		if (d->hw_fails && d->hw_ticks - d->hw_opened >= HW_STABLE_TICKS) {
			if (!hw_log(d))   /* the lines that would say so were left out */
				fprintf(stderr, "openface-mixer: the %s mixer works again\n",
					be->name);
			d->hw_fails = 0;
		}
		if (reset) {
			fprintf(stderr, "openface-mixer: hardware mixer was reset, restoring\n");
			d->hw_need_full = true;
		}
	}

	r = be->sync(d->hw, s, d->hw_need_full);
	if (r < 0 && r != -ENOSPC) {
		hw_lost(d, r);
		return;
	}
	if (d->hw_need_full) {
		d->hw_need_full = false;
		if (hw_log(d))
			fprintf(stderr, "openface-mixer: hardware mixer on, %d routes\n",
				be->routes(d->hw));
	}
	s->hw_state = r == -ENOSPC ? DFU_STATE_NO_NODES :
		      be->answered && !be->answered(d->hw) ? DFU_STATE_NO_REPLY : DFU_STATE_ACTIVE;
	s->hw_nodes = (uint32_t)be->routes(d->hw);
}

/* ---------- PipeWire ---------- */

static int speed_index(uint32_t rate)
{
	return rate > 100000 ? 2 : rate > 50000 ? 1 : 0;   /* as the GUI's model.speed_mode() */
}

/* PipeWire went away (it crashed or was restarted): the sinks, sources and links went with it.
 * The next tick lets go of the connection and connects again once PipeWire is back. The
 * interface is not told anything and keeps mixing. */
static void core_error(void *userdata, uint32_t id, int seq, int res, const char *message)
{
	struct data *d = userdata;
	if (id != PW_ID_CORE || res != -EPIPE || d->pw_lost)
		return;
	fprintf(stderr, "openface-mixer: lost the connection to PipeWire; the hardware mixer "
		"carries on, and the engine connects again when PipeWire is back\n");
	d->pw_lost = true;
}

static void core_done(void *userdata, uint32_t id, int seq)
{
	struct data *d = userdata;
	if (id == PW_ID_CORE && seq == d->exit_sync)
		d->exit_sync = -1;
}

static const struct pw_core_events core_events = {
	PW_VERSION_CORE_EVENTS,
	.done = core_done,
	.error = core_error,
};

static int pw_up(struct data *d)
{
	d->core = pw_context_connect(d->context, NULL, 0);
	if (d->core == NULL)
		return errno ? -errno : -EIO;
	pw_core_add_listener(d->core, &d->core_listener, &core_events, d);
	d->registry = pw_core_get_registry(d->core, PW_VERSION_REGISTRY, 0);
	pw_registry_add_listener(d->registry, &d->registry_listener, &registry_events, d);
	return 0;
}

static void links_free(struct data *d)
{
	struct link_req *r, *t;
	spa_list_for_each_safe(r, t, &d->links, link)
		pw_proxy_destroy(r->proxy);
}

static void pw_down(struct data *d)
{
	links_free(d);
	pw_proxy_destroy((struct pw_proxy *)d->registry);
	pw_core_disconnect(d->core);
	d->registry = NULL;
	d->core = NULL;
}

static const struct pw_ops pw_real = {
	.up = pw_up,
	.down = pw_down,
	.load = node_load,
	.unload = node_unload,
	.routing_sync = routing_sync,
	.routing_drop = routing_drop,
};

/* Lets go of the connection, with every sink, source and link made through it. */
static void pw_drop(struct data *d)
{
	d->pw_lost = true;
	nodes_apply(d);
	d->pw->routing_drop(d);
	d->pw->down(d);
	d->pw_lost = false;
	d->n_objs = 0;
	d->objs_full = false;
	d->graph_dirty = false;
	d->graph_quiet_ticks = d->graph_pending_ticks = 0;
	d->exit_sync = 0;
	d->shm->pw_connected = 0;
	relink(d);
}

static void pw_connect(struct data *d)
{
	d->pw_tried = d->hw_ticks;
	if (d->pw->up(d) < 0) {
		if (!d->pw_said)
			fprintf(stderr, "openface-mixer: PipeWire is not running; the hardware mixer "
				"runs without it, and selected desktop audio devices appear when it starts\n");
		d->pw_said = true;
		return;
	}
	fprintf(stderr, "openface-mixer: connected to PipeWire\n");
	d->pw_said = false;
	d->shm->pw_connected = 1;
	nodes_apply(d);
	d->pw->routing_sync(d);
	relink(d);
}

static bool routing_failed(const struct data *d)
{
	for (int i = 0; i < d->n_routings; i++)
		if (d->routings[i]->error)
			return true;
	return false;
}

/* Runs after every hardware tick: connects to PipeWire while it isn't (once a second), and
 * follows the GUI's list and the interface's speed. */
static void pw_tick(struct data *d)
{
	struct ofm_shm *s = d->shm;

	if (d->pw_lost) {
		pw_drop(d);
		d->pw_tried = d->hw_ticks;   /* the next try in a second: PipeWire takes a moment */
	} else if (d->core == NULL && d->hw_ticks - d->pw_tried >= HW_RETRY_TICKS)
		pw_connect(d);
	bool hw_open = d->be->is_open(d->hw);
	if (hw_open != d->pw_hw_open) {
		d->pw_hw_open = hw_open;
		nodes_apply(d);
		d->pw->routing_sync(d);
		relink(d);
	}
	if (d->graph_dirty && (++d->graph_quiet_ticks >= PW_SETTLE_TICKS ||
				++d->graph_pending_ticks >= PW_SETTLE_LIMIT)) {
		d->graph_dirty = false;
		d->graph_quiet_ticks = d->graph_pending_ticks = 0;
		relink(d);
	}
	if (s->pw_reload != d->pw_reload) {
		d->pw_reload = s->pw_reload;
		nodes_load(d);
		nodes_apply(d);
		d->pw->routing_sync(d);
		d->graph_dirty = true;
		d->graph_quiet_ticks = 0;
	}
	if (s->rate && speed_index(s->rate) != d->speed) {
		d->speed = speed_index(s->rate);
		links_free(d);
		nodes_apply(d);
		d->graph_dirty = true;
		d->graph_quiet_ticks = 0;
	}
	if (d->core && !d->no_sink && d->hw_ticks % HW_RETRY_TICKS == 0) {
		nodes_apply(d);
		if (!d->n_routings || routing_failed(d))
			d->pw->routing_sync(d);
	}
}

static bool external_playback_linked(const struct data *d)
{
	for (int i = 0; i < d->n_objs; i++) {
		const struct obj *link = &d->objs[i];
		if (link->type != 3)
			continue;
		for (int j = 0; j < d->n_objs; j++) {
			const struct obj *port = &d->objs[j];
			if (port->type != 2 || port->id != link->in_port || port->dir_out)
				continue;
			for (int n = 0; n < d->n_routings; n++) {
				const struct routing *r = d->routings[n];
				struct obj *node = node_by_prefix((struct data *)d, r->name, 1);
				if (!node || port->node_id != node->id)
					continue;
				for (unsigned int ch = 0; ch < r->plan.count; ch++)
					if (!r->plan.channels[ch].capture &&
					    strcmp(port->name, r->plan.channels[ch].input) == 0)
						return true;
			}
		}
	}
	return false;
}

static bool desktop_ports_assigned(const struct data *d)
{
	for (int i = 0; i < d->n_nodes; i++)
		if (d->nodes[i]->cfg.source ||
		    (d->nodes[i]->cfg.aggregate && d->nodes[i]->cfg.playback_enabled &&
		     d->nodes[i]->cfg.n_channels > 0))
			return true;
	return false;
}

static void check_exit(struct data *d)
{
	if (!d->shm->exit_when_idle || desktop_ports_assigned(d)) {
		d->exit_sync = 0;
	} else if (!d->core) {
		pw_main_loop_quit(d->loop);
	} else if (!d->exit_sync) {
		d->exit_sync = pw_core_sync(d->core, PW_ID_CORE, 0);
		if (d->exit_sync < 0) {
			fprintf(stderr, "openface-mixer: cannot check PipeWire links before exit\n");
			d->exit_sync = -2;
		}
	} else if (d->exit_sync == -1 && !d->objs_full && !external_playback_linked(d)) {
		pw_main_loop_quit(d->loop);
	}
}

/* Runs on the main loop: USB transfers block. */
static void hw_tick(void *userdata, uint64_t expirations)
{
	struct data *d = userdata;
	pthread_mutex_lock(&d->usb_lock);
	hw_tick_locked(d);
	pthread_mutex_unlock(&d->usb_lock);
	pw_tick(d);
	check_exit(d);
}

/* ---------- setup ---------- */

static void do_quit(void *userdata, int signal_number)
{
	struct data *d = userdata;
	pw_main_loop_quit(d->loop);
}

static void engine_defaults(struct data *d)
{
	memset(d, 0, sizeof(*d));
}

int main(int argc, char *argv[])
{
	struct data d;
	engine_defaults(&d);

	static const struct ofm_backend *const backends[] = {
		&ofm_backend_digiface, &ofm_backend_ff802, &ofm_backend_ufxfw,
		&ofm_backend_ff802usb, &ofm_backend_ucx2,
		&ofm_backend_ufx, &ofm_backend_ufx2, &ofm_backend_ufx3, &ofm_backend_ufxplus,
		&ofm_backend_ff800, &ofm_backend_ff400, &ofm_backend_raydat, &ofm_backend_aio,
		&ofm_backend_aiopro, &ofm_backend_aes,
	};
	d.be = &ofm_backend_digiface;
	for (int i = 1; i < argc; i++) {
		const struct ofm_backend *be = NULL;
		if (strcmp(argv[i], "--device") == 0 && i + 1 < argc)
			for (size_t b = 0; b < sizeof(backends) / sizeof(backends[0]); b++)
				if (strcmp(argv[i + 1], backends[b]->key) == 0)
					be = backends[b];
		if (strcmp(argv[i], "--no-sink") == 0)
			d.no_sink = true;
		else if (strcmp(argv[i], "--no-autolink") == 0)
			d.no_autolink = 1;
		else if (be != NULL)
			d.be = be, i++;
		else {
			fprintf(stderr, "usage: %s [--device KEY] [--no-sink] "
				"[--no-autolink]\n", argv[0]);
			return 2;
		}
	}

	pw_init(&argc, &argv);
	spa_list_init(&d.links);
	d.pw = &pw_real;

	int shm = shm_setup(&d);
	if (shm < 0)
		return shm == -EBUSY ? EXIT_RUNNING : 1;

	/* The signals go to the main loop. Set up before any thread exists (libusb starts one in
	 * create), or SIGTERM would end the process through that thread with nothing cleaned up. */
	d.loop = pw_main_loop_new(NULL);
	pw_loop_add_signal(pw_main_loop_get_loop(d.loop), SIGINT, do_quit, &d);
	pw_loop_add_signal(pw_main_loop_get_loop(d.loop), SIGTERM, do_quit, &d);

	d.hw = d.be->create();
	if (d.hw == NULL) {
		fprintf(stderr, "openface-mixer: cannot initialise the %s backend\n", d.be->name);
		return 1;
	}
	if (d.be->attach)
		d.be->attach(d.hw, d.shm);
	d.gui_heartbeat = d.shm->gui_heartbeat;   /* where a GUI that has gone left it */
	d.pw_reload = d.shm->pw_reload;
	d.speed = speed_index(d.shm->rate);
	d.shm->pw_connected = 0;
	pthread_mutex_init(&d.usb_lock, NULL);
	pthread_condattr_t monotonic;
	pthread_condattr_init(&monotonic);
	pthread_condattr_setclock(&monotonic, CLOCK_MONOTONIC);
	pthread_cond_init(&d.meter_wake, &monotonic);

	/* The hardware mixer needs no PipeWire; selected virtual sinks are loaded when available. */
	d.context = pw_context_new(pw_main_loop_get_loop(d.loop), NULL, 0);
	capture_levels_load(&d, true);
	nodes_load(&d);
	relink(&d);
	pw_connect(&d);

	struct timespec interval = { 0, HW_TICK_MS * 1000000L };
	d.hw_timer = pw_loop_add_timer(pw_main_loop_get_loop(d.loop), hw_tick, &d);
	pw_loop_update_timer(pw_main_loop_get_loop(d.loop), d.hw_timer, &interval, &interval, false);
	d.meter_thread_started = pthread_create(&d.meter_thread, NULL, meter_thread, &d) == 0;

	fprintf(stderr, "openface-mixer: engine running for the %s\n", d.be->name);
	pw_main_loop_run(d.loop);

	/* the hardware mixer keeps running with the last mix, like TotalMix's stored state */
	if (d.meter_thread_started) {
		pthread_mutex_lock(&d.usb_lock);
		d.meter_quit = true;
		pthread_cond_signal(&d.meter_wake);
		pthread_mutex_unlock(&d.usb_lock);
		pthread_join(d.meter_thread, NULL);
	}
	pw_loop_destroy_source(pw_main_loop_get_loop(d.loop), d.hw_timer);
	d.be->destroy(d.hw);
	d.shm->hw_levels = 0;
	d.shm->hw_state = DFU_STATE_NO_DEVICE;
	d.shm->engine_pid = 0;

	if (d.core)
		pw_drop(&d);
	nodes_free(&d);
	pw_context_destroy(d.context);
	pw_main_loop_destroy(d.loop);
	munmap(d.shm, sizeof(struct ofm_shm));
	pw_deinit();
	return 0;
}
