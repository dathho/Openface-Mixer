#include <errno.h>
#include <jack/jack.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define MAX_CHANNELS 32

struct routing {
	unsigned int channels;
	jack_port_t *capture_in[MAX_CHANNELS];
	jack_port_t *capture_out[MAX_CHANNELS];
	jack_port_t *playback_in[MAX_CHANNELS];
	jack_port_t *playback_out[MAX_CHANNELS];
};

_Static_assert(ATOMIC_INT_LOCK_FREE == 2, "Signal handling requires lock-free atomic int");
static atomic_int running = 1;

static void stop(int sig)
{
	(void)sig;
	atomic_store_explicit(&running, 0, memory_order_relaxed);
}

static void server_shutdown(void *arg)
{
	(void)arg;
	atomic_store_explicit(&running, 0, memory_order_relaxed);
}

static int process(jack_nframes_t nframes, void *arg)
{
	struct routing *r = arg;
	size_t bytes = nframes * sizeof(jack_default_audio_sample_t);

	for (unsigned int i = 0; i < r->channels; i++) {
		void *capture_in = jack_port_get_buffer(r->capture_in[i], nframes);
		void *capture_out = jack_port_get_buffer(r->capture_out[i], nframes);
		void *playback_in = jack_port_get_buffer(r->playback_in[i], nframes);
		void *playback_out = jack_port_get_buffer(r->playback_out[i], nframes);

		memcpy(capture_out, capture_in, bytes);
		memcpy(playback_out, playback_in, bytes);
	}
	return 0;
}

static jack_port_t *add_port(jack_client_t *client, const char *name,
			    unsigned int channel, unsigned long flags)
{
	char port_name[64];
	snprintf(port_name, sizeof(port_name), "%s_%u", name, channel + 1);
	jack_port_t *port = jack_port_register(client, port_name, JACK_DEFAULT_AUDIO_TYPE, flags, 0);
	if (!port)
		fprintf(stderr, "Cannot register port %s\n", port_name);
	return port;
}

int main(int argc, char **argv)
{
	struct routing r = { .channels = 2 };
	jack_status_t status;

	if (argc == 2 && strcmp(argv[1], "--help") == 0) {
		printf("Usage: %s [channels]\n"
		       "Create an unconnected JACK/PipeWire routing prototype (1-%d channels; default 2).\n",
		       argv[0], MAX_CHANNELS);
		return 0;
	}
	if (argc > 2) {
		fprintf(stderr, "Usage: %s [channels]\n", argv[0]);
		return 2;
	}
	if (argc == 2) {
		char *end;
		errno = 0;
		long channels = strtol(argv[1], &end, 10);
		if (errno || end == argv[1] || *end || channels < 1 || channels > MAX_CHANNELS) {
			fprintf(stderr, "Channels must be an integer from 1 to %d\n", MAX_CHANNELS);
			return 2;
		}
		r.channels = (unsigned int)channels;
	}

	jack_client_t *client = jack_client_open("ofm-routing-prototype",
			JackNoStartServer | JackUseExactName, &status);
	if (!client) {
		fprintf(stderr, "Cannot open JACK/PipeWire client (status 0x%x)\n", status);
		return 1;
	}
	for (unsigned int i = 0; i < r.channels; i++) {
		r.capture_in[i] = add_port(client, "hardware_capture_in", i, JackPortIsInput);
		r.capture_out[i] = add_port(client, "capture_out", i, JackPortIsOutput);
		r.playback_in[i] = add_port(client, "playback_in", i, JackPortIsInput);
		r.playback_out[i] = add_port(client, "hardware_playback_out", i, JackPortIsOutput);
		if (!r.capture_in[i] || !r.capture_out[i] || !r.playback_in[i] || !r.playback_out[i]) {
			jack_client_close(client);
			return 1;
		}
	}
	if (jack_set_process_callback(client, process, &r) != 0) {
		fprintf(stderr, "Cannot set JACK process callback\n");
		jack_client_close(client);
		return 1;
	}
	jack_on_shutdown(client, server_shutdown, NULL);
	struct sigaction action = { .sa_handler = stop };
	sigemptyset(&action.sa_mask);
	if (sigaction(SIGINT, &action, NULL) < 0 || sigaction(SIGTERM, &action, NULL) < 0) {
		perror("Cannot install signal handler");
		jack_client_close(client);
		return 1;
	}
	if (jack_activate(client) != 0) {
		fprintf(stderr, "Cannot activate JACK client\n");
		jack_client_close(client);
		return 1;
	}

	printf("ofm-routing-prototype: %u capture and playback channels, initially unconnected.\n"
	       "Connect hardware capture -> hardware_capture_in -> capture_out -> application,\n"
	       "and application -> playback_in -> hardware_playback_out -> hardware playback.\n"
	       "Ctrl-C stops the prototype.\n", r.channels);
	fflush(stdout);
	while (atomic_load_explicit(&running, memory_order_relaxed))
		sleep(1);
	jack_client_close(client);
	return 0;
}
