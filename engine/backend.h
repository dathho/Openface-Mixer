/*
 * One supported interface, as the engine sees it: how to reach its DSP mixer, keep it in line
 * with the shared-memory mix, and read its meters. openface-mixer-engine.c picks one with
 * --device and runs it from its main-loop timer and meter thread.
 */
#ifndef OPENFACE_MIXER_BACKEND_H
#define OPENFACE_MIXER_BACKEND_H

#include <ctype.h>
#include <stdbool.h>
#include <string.h>

#include "shm_layout.h"

struct ofm_backend {
	const char *key;              /* --device value, e.g. "digiface" (the GUI's device key) */
	const char *name;             /* for log messages */
	const char *out_node_prefix;  /* PipeWire node name prefix of its ALSA playback device */
	const char *out_node_card;    /* or, for PCI cards whose node names carry only the slot,
	                               * the prefix of the playback node's ALSA card name */
	/* or, for FireWire units, whose node names carry their GUID: the prefix once the unit
	 * has been found, NULL before. With out_node_card: the full name of the card in use (one
	 * of several of a model), NULL before one was opened */
	const char *(*out_node)(void *h);
	unsigned int meter_us;        /* meter poll interval while a GUI reads the meters */
	unsigned int meter_idle_us;   /* and while none does */

	void *(*create)(void);
	/* Optional, called once after create: the shared memory, for a backend whose open depends
	 * on what the GUI wrote there. */
	void (*attach)(void *h, const struct ofm_shm *s);
	void (*destroy)(void *h);
	/* Opens the device. Returns a DFU_STATE_* value (digiface_usb.h); is_open() says if it is. */
	int (*open)(void *h);
	void (*close)(void *h);
	bool (*is_open)(void *h);
	/* Reads the device status into s (rate, dev_status). Sets *reset when the device has lost
	 * the mix (the driver reset it) and everything has to be sent again. Returns 0 or < 0. */
	int (*status)(void *h, struct ofm_shm *s, bool *reset);
	/* Sends what changed in s since the last call, or everything with full. Returns 0,
	 * -ENOSPC if the mix did not fit (applied partially), or another error < 0. */
	int (*sync)(void *h, struct ofm_shm *s, bool full);
	/* Mixer crosspoints in use. */
	int (*routes)(void *h);
	/* Reads the meters and raises the peaks in s. Returns 0 or < 0. */
	int (*meters)(void *h, struct ofm_shm *s);
	/* Optional: false while the open device has not answered (hw_state NO_REPLY, not ACTIVE). */
	bool (*answered)(void *h);
};

/* Max-hold for the shared-memory peak meters. */
static inline void raise_peak(float *dst, float v)
{
	if (v > *dst)
		*dst = v;
}

/* True if an ALSA card name starts with prefix as a whole name: "RME AIO" matches "RME AIO" and
 * "RME AIO_1a2b3c" but not "RME AIO Pro_1a2b3c". A prefix ending in punctuation
 * ("Fireface 802 (") just has to start the name. */
static inline bool ofm_card_match(const char *name, const char *prefix)
{
	size_t n = strlen(prefix);
	if (strncmp(name, prefix, n) != 0)
		return false;
	if (n == 0 || !isalnum((unsigned char)prefix[n - 1]))
		return true;
	const char *p = name + n;
	if (*p == ' ')
		p++;
	return !isalnum((unsigned char)*p);
}

extern const struct ofm_backend ofm_backend_digiface;
extern const struct ofm_backend ofm_backend_ff802;
extern const struct ofm_backend ofm_backend_ufxfw;
extern const struct ofm_backend ofm_backend_ff802usb;
extern const struct ofm_backend ofm_backend_ucx2;
extern const struct ofm_backend ofm_backend_ufx;
extern const struct ofm_backend ofm_backend_ufx2;
extern const struct ofm_backend ofm_backend_ufx3;
extern const struct ofm_backend ofm_backend_ufxplus;
extern const struct ofm_backend ofm_backend_ff800;
extern const struct ofm_backend ofm_backend_ff400;
extern const struct ofm_backend ofm_backend_raydat;
extern const struct ofm_backend ofm_backend_aio;
extern const struct ofm_backend ofm_backend_aiopro;
extern const struct ofm_backend ofm_backend_aes;

#endif
