#include <jack/jack.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define CHANNELS 2
#define SPEEDS 2

struct audio_test {
	jack_port_t *capture[SPEEDS][CHANNELS];
	jack_port_t *playback[SPEEDS][CHANNELS];
	jack_port_t *app_in[CHANNELS];
	jack_port_t *app_mono;
	jack_port_t *app_out[CHANNELS];
	atomic_uint capture_frames[SPEEDS];
	atomic_uint playback_frames[SPEEDS];
	atomic_uint reduced_playback_frames;
	atomic_uint silent_frames[SPEEDS];
	atomic_uint capture_silent_frames;
	atomic_uint quarter_frames;
	atomic_uint mono_frames;
	atomic_int watch_playback;
	atomic_uint watched_playback_frames;
	atomic_uint playback_dropouts;
	atomic_uint invalid_playback_samples;
	atomic_uint invalid_capture_samples;
};

static const float capture_value[SPEEDS][CHANNELS] = {
	{ 0.125f, 0.25f }, { 0.375f, 0.5f }
};
static const float playback_value[CHANNELS] = { 0.625f, 0.75f };

static int hardware_capture(jack_nframes_t frames, void *userdata)
{
	struct audio_test *t = userdata;
	for (int speed = 0; speed < SPEEDS; speed++)
		for (int ch = 0; ch < CHANNELS; ch++) {
			float *out = jack_port_get_buffer(t->capture[speed][ch], frames);
			for (jack_nframes_t n = 0; n < frames; n++)
				out[n] = capture_value[speed][ch];
		}
	return 0;
}

static int hardware_playback(jack_nframes_t frames, void *userdata)
{
	struct audio_test *t = userdata;
	for (int speed = 0; speed < SPEEDS; speed++) {
		int matches = 1, silent = 1, reduced = speed == 0;
		int watching = speed == 0 && atomic_load(&t->watch_playback);
		unsigned int dropouts = 0, invalid = 0;
		for (int ch = 0; ch < CHANNELS; ch++) {
			const float *in = jack_port_get_buffer(t->playback[speed][ch], frames);
			for (jack_nframes_t n = 0; n < frames; n++) {
				matches &= in[n] == playback_value[ch];
				silent &= in[n] == 0.0f;
				reduced &= in[n] == playback_value[ch] * 0.125f;
				if (watching && in[n] != playback_value[ch])
					dropouts++;
				if (!(in[n] >= 0.0f && in[n] <= playback_value[ch] + 0.0001f))
					invalid++;
			}
		}
		if (dropouts)
			atomic_fetch_add(&t->playback_dropouts, dropouts);
		if (watching)
			atomic_fetch_add(&t->watched_playback_frames, frames);
		if (invalid)
			atomic_fetch_add(&t->invalid_playback_samples, invalid);
		if (matches)
			atomic_fetch_add(&t->playback_frames[speed], frames);
		if (silent)
			atomic_fetch_add(&t->silent_frames[speed], frames);
		if (reduced)
			atomic_fetch_add(&t->reduced_playback_frames, frames);
	}
	return 0;
}

static int application_audio(jack_nframes_t frames, void *userdata)
{
	struct audio_test *t = userdata;
	int matches[SPEEDS] = { 1, 1 };
	int silent = 1;
	int quarter = 1, mono = 1;
	unsigned int invalid = 0;
	const float *mono_in = jack_port_get_buffer(t->app_mono, frames);
	for (int ch = 0; ch < CHANNELS; ch++) {
		const float *in = jack_port_get_buffer(t->app_in[ch], frames);
		float *out = jack_port_get_buffer(t->app_out[ch], frames);
		for (jack_nframes_t n = 0; n < frames; n++) {
			out[n] = playback_value[ch];
			silent &= in[n] == 0.0f;
			for (int speed = 0; speed < SPEEDS; speed++)
				matches[speed] &= in[n] == capture_value[speed][ch] * 0.5f;
			quarter &= in[n] == capture_value[0][ch] * 0.25f;
			if (!(in[n] >= 0.0f && in[n] <= capture_value[1][ch] * 0.5f + 0.0001f))
				invalid++;
		}
	}
	for (jack_nframes_t n = 0; n < frames; n++) {
		mono &= mono_in[n] == capture_value[0][0] * 0.25f;
		if (!(mono_in[n] >= 0.0f && mono_in[n] <= capture_value[1][0] * 0.25f + 0.0001f))
			invalid++;
	}
	if (invalid)
		atomic_fetch_add(&t->invalid_capture_samples, invalid);
	for (int speed = 0; speed < SPEEDS; speed++)
		if (matches[speed])
			atomic_fetch_add(&t->capture_frames[speed], frames);
	if (silent)
		atomic_fetch_add(&t->capture_silent_frames, frames);
	if (quarter)
		atomic_fetch_add(&t->quarter_frames, frames);
	if (mono)
		atomic_fetch_add(&t->mono_frames, frames);
	return 0;
}

static jack_client_t *client(const char *name)
{
	jack_status_t status;
	jack_client_t *c = jack_client_open(name, JackNoStartServer | JackUseExactName, &status);
	if (!c)
		fprintf(stderr, "Cannot open %s: 0x%x\n", name, status);
	return c;
}

static int wait_audio(struct audio_test *t, int speed)
{
	for (int i = 0; i < 120; i++) {
		if (atomic_load(&t->capture_frames[speed]) >= 4096 &&
		    atomic_load(&t->playback_frames[speed]) >= 4096)
			return 0;
		usleep(100000);
	}
	fprintf(stderr, "Timed out at speed %d: capture %u playback %u frames\n", speed,
		atomic_load(&t->capture_frames[speed]), atomic_load(&t->playback_frames[speed]));
	return -1;
}

static int open_hardware(struct audio_test *t, jack_client_t **capture, jack_client_t **playback)
{
	*capture = client("alsa_input.ofmtest");
	*playback = client("alsa_output.ofmtest");
	if (!*capture || !*playback)
		return -1;
	for (int speed = 0; speed < SPEEDS; speed++)
		for (int ch = 0; ch < CHANNELS; ch++) {
			char name[32];
			snprintf(name, sizeof(name), "capture_AUX%d", 2 + speed * 4 + ch);
			t->capture[speed][ch] = jack_port_register(*capture, name,
					JACK_DEFAULT_AUDIO_TYPE, JackPortIsOutput, 0);
			snprintf(name, sizeof(name), "playback_AUX%d", speed * 4 + ch);
			t->playback[speed][ch] = jack_port_register(*playback, name,
					JACK_DEFAULT_AUDIO_TYPE, JackPortIsInput, 0);
			if (!t->capture[speed][ch] || !t->playback[speed][ch])
				return -1;
		}
	if (jack_set_process_callback(*capture, hardware_capture, t) ||
	    jack_set_process_callback(*playback, hardware_playback, t) ||
	    jack_activate(*capture) || jack_activate(*playback)) {
		fprintf(stderr, "Cannot activate fake hardware\n");
		return -1;
	}
	return 0;
}

static int set_capture_source(const char *path, int remapped)
{
	FILE *f = fopen(path, "w");
	if (!f) {
		perror("Cannot write test routing configuration");
		return -1;
	}
	int result = fprintf(f,
		"sink-unlinked test_play 0 1 4 5 -1 -1 ofm:Main\n"
		"source test_input %d %d 6 7 -1 -1 ofm:Test Device Input AN 1/2\n"
		"source test_mono 2 -1 6 -1 -1 -1 ofm:Test Device Input AN 9\n",
		remapped ? 6 : 2, remapped ? 7 : 3);
	if (fclose(f) != 0 || result < 0) {
		perror("Cannot save test routing configuration");
		return -1;
	}
	return 0;
}

int main(int argc, char **argv)
{
	if (argc == 2 && (strcmp(argv[1], "--hardware") == 0 ||
			  strcmp(argv[1], "--hardware-report") == 0)) {
		struct audio_test hardware = { 0 };
		jack_client_t *capture = NULL, *playback = NULL;
		if (open_hardware(&hardware, &capture, &playback))
			return 1;
		puts("hardware ready");
		fflush(stdout);
		if (strcmp(argv[1], "--hardware-report") == 0) {
			while (atomic_load(&hardware.playback_frames[0]) < 4096)
				usleep(100000);
			puts("playback received");
			fflush(stdout);
			while (atomic_load(&hardware.reduced_playback_frames) < 4096)
				usleep(100000);
			puts("reduced playback received");
			fflush(stdout);
			atomic_store(&hardware.silent_frames[0], 0);
			while (atomic_load(&hardware.silent_frames[0]) < 4096)
				usleep(100000);
			puts("muted playback received");
			fflush(stdout);
		}
		for (;;)
			pause();
	}
	if (argc != 3)
		return fprintf(stderr, "Expected test engine PID and configuration path\n"), 2;
	pid_t engine_pid = (pid_t)strtol(argv[1], NULL, 10);
	struct audio_test t = { 0 };
	int result = 1;
	jack_client_t *capture = NULL;
	jack_client_t *playback = NULL;
	jack_client_t *app = client("ofm-routing-test-app");
	if (!app || open_hardware(&t, &capture, &playback))
		goto done;

	for (int ch = 0; ch < CHANNELS; ch++) {
		char name[32];
		snprintf(name, sizeof(name), "in_%d", ch + 1);
		t.app_in[ch] = jack_port_register(app, name, JACK_DEFAULT_AUDIO_TYPE, JackPortIsInput, 0);
		snprintf(name, sizeof(name), "out_%d", ch + 1);
		t.app_out[ch] = jack_port_register(app, name, JACK_DEFAULT_AUDIO_TYPE, JackPortIsOutput, 0);
		if (!t.app_in[ch] || !t.app_out[ch])
			goto done;
	}
	t.app_mono = jack_port_register(app, "mono", JACK_DEFAULT_AUDIO_TYPE, JackPortIsInput, 0);
	if (!t.app_mono)
		goto done;
	if (jack_set_process_callback(app, application_audio, &t) || jack_activate(app)) {
		fprintf(stderr, "Cannot activate audio test clients\n");
		goto done;
	}
	for (int ch = 0; ch < CHANNELS; ch++) {
		char capture_name[160], playback_name[160];
		snprintf(capture_name, sizeof(capture_name),
			 "Openface Mixer (Test Device):ofm:capture/AN 1/2:%s",
			 ch ? "FR" : "FL");
		snprintf(playback_name, sizeof(playback_name),
			 "Openface Mixer (Test Device):ofm:playback/Main %d:%s",
			 ch + 1,
			 ch ? "FR" : "FL");
		int ready = 0;
		for (int i = 0; i < 100; i++) {
			if (jack_port_by_name(app, capture_name) && jack_port_by_name(app, playback_name)) {
				ready = 1;
				break;
			}
			usleep(100000);
		}
		if (!ready || jack_connect(app, capture_name, jack_port_name(t.app_in[ch])) ||
		    jack_connect(app, jack_port_name(t.app_out[ch]), playback_name)) {
			fprintf(stderr, "Cannot connect application channel %d\n", ch + 1);
			const char **ports = jack_get_ports(app, NULL, NULL, 0);
			if (ports) {
				for (int i = 0; ports[i]; i++)
					fprintf(stderr, "  JACK port: %s\n", ports[i]);
				jack_free(ports);
			}
			goto done;
		}
	}
	const char *mono_name = "Openface Mixer (Test Device):ofm:capture/AN 9:MONO";
	if (jack_connect(app, mono_name, jack_port_name(t.app_mono))) {
		fprintf(stderr, "Cannot connect independent mono capture\n");
		goto done;
	}
	if (wait_audio(&t, 0))
		goto done;
	for (int i = 0; i < 100 && atomic_load(&t.mono_frames) < 4096; i++)
		usleep(100000);
	if (atomic_load(&t.mono_frames) < 4096)
		goto done;
	atomic_store(&t.mono_frames, 0);
	if (kill(engine_pid, SIGRTMIN))
		goto done;
	for (int i = 0; i < 100 && (atomic_load(&t.quarter_frames) < 4096 ||
				      atomic_load(&t.mono_frames) < 4096); i++)
		usleep(100000);
	if (atomic_load(&t.quarter_frames) < 4096 || atomic_load(&t.mono_frames) < 4096 ||
	    !jack_port_connected_to(t.app_mono, mono_name)) {
		fprintf(stderr, "Live capture gain change failed or disconnected a port\n");
		goto done;
	}
	printf("Independent mono/stereo recording gains work without disconnecting ports\n");
	atomic_store(&t.capture_silent_frames, 0);
	atomic_store(&t.mono_frames, 0);
	if (kill(engine_pid, SIGRTMIN + 2))
		goto done;
	for (int i = 0; i < 100 && (atomic_load(&t.capture_silent_frames) < 4096 ||
				      atomic_load(&t.mono_frames) < 4096); i++)
		usleep(100000);
	if (atomic_load(&t.capture_silent_frames) < 4096 || atomic_load(&t.mono_frames) < 4096) {
		fprintf(stderr, "Muted stereo capture affected the independent mono source\n");
		goto done;
	}
	/* Restore the saved gain before the existing speed and reconnect checks. */
	if (kill(engine_pid, SIGRTMIN))
		goto done;
	printf("Hardware links and independent duplex audio work at single speed\n");
	atomic_store(&t.capture_frames[1], 0);
	atomic_store(&t.mono_frames, 0);
	atomic_store(&t.playback_frames[0], 0);
	if (set_capture_source(argv[2], 1) || kill(engine_pid, SIGUSR2))
		goto done;
	for (int i = 0; i < 120; i++) {
		if (atomic_load(&t.capture_frames[1]) >= 4096 &&
		    atomic_load(&t.mono_frames) >= 4096 &&
		    atomic_load(&t.playback_frames[0]) >= 4096)
			break;
		usleep(100000);
	}
	if (atomic_load(&t.capture_frames[1]) < 4096 || atomic_load(&t.mono_frames) < 4096 ||
	    atomic_load(&t.playback_frames[0]) < 4096 ||
	    !jack_port_connected_to(t.app_mono, mono_name)) {
		fprintf(stderr, "Remapped capture did not retain independent sources and audio\n");
		goto done;
	}
	for (int ch = 0; ch < CHANNELS; ch++) {
		char capture_name[160], playback_name[160];
		snprintf(capture_name, sizeof(capture_name),
			 "Openface Mixer (Test Device):ofm:capture/AN 1/2:%s",
			 ch ? "FR" : "FL");
		snprintf(playback_name, sizeof(playback_name),
			 "Openface Mixer (Test Device):ofm:playback/Main %d:%s",
			 ch + 1,
			 ch ? "FR" : "FL");
		if (!jack_port_connected_to(t.app_in[ch], capture_name) ||
		    !jack_port_connected_to(t.app_out[ch], playback_name)) {
			fprintf(stderr, "Remapping disconnected application channel %d\n", ch + 1);
			goto done;
		}
	}
	printf("Hardware source remaps without disconnecting application ports or other inputs\n");
	atomic_store(&t.capture_frames[0], 0);
	if (set_capture_source(argv[2], 0) || kill(engine_pid, SIGUSR2) || wait_audio(&t, 0))
		goto done;
	atomic_store(&t.playback_dropouts, 0);
	atomic_store(&t.watch_playback, 1);
	if (kill(engine_pid, SIGUSR2))
		goto done;
	usleep(300000);
	atomic_store(&t.watch_playback, 0);
	if (atomic_load(&t.watched_playback_frames) < 4096 ||
	    atomic_load(&t.playback_dropouts)) {
		fprintf(stderr, "Unchanged selection: %u measured frames, %u interrupted samples\n",
			atomic_load(&t.watched_playback_frames), atomic_load(&t.playback_dropouts));
		goto done;
	}
	atomic_store(&t.capture_frames[0], 0);
	atomic_store(&t.playback_frames[0], 0);
	if (wait_audio(&t, 0))
		goto done;
	printf("Unchanged selection keeps application and hardware links without playback interruption\n");
	if (kill(engine_pid, SIGUSR1) || wait_audio(&t, 1))
		goto done;
	atomic_store(&t.silent_frames[0], 0);
	for (int i = 0; i < 100 && atomic_load(&t.silent_frames[0]) < 4096; i++)
		usleep(100000);
	if (atomic_load(&t.silent_frames[0]) < 4096) {
		fprintf(stderr, "Old playback channels stayed connected after speed change\n");
		goto done;
	}
	printf("Hardware links remap at double speed; old playback channels are silent\n");
	jack_client_close(capture);
	jack_client_close(playback);
	capture = playback = NULL;
	atomic_store(&t.capture_silent_frames, 0);
	for (int i = 0; i < 100 && atomic_load(&t.capture_silent_frames) < 4096; i++)
		usleep(100000);
	if (atomic_load(&t.capture_silent_frames) < 4096) {
		fprintf(stderr, "Capture did not become silent after hardware disconnect\n");
		goto done;
	}
	usleep(500000);
	atomic_store(&t.capture_frames[1], 0);
	atomic_store(&t.playback_frames[1], 0);
	if (open_hardware(&t, &capture, &playback) || wait_audio(&t, 1))
		goto done;
	printf("Hardware links recover after disconnect and reconnect\n");
	if (kill(engine_pid, SIGUSR1))
		goto done;
	usleep(300000);
	atomic_store(&t.capture_silent_frames, 0);
	for (int speed = 0; speed < SPEEDS; speed++)
		atomic_store(&t.silent_frames[speed], 0);
	for (int i = 0; i < 100; i++) {
		if (atomic_load(&t.capture_silent_frames) >= 4096 &&
		    atomic_load(&t.silent_frames[0]) >= 4096 &&
		    atomic_load(&t.silent_frames[1]) >= 4096)
			break;
		usleep(100000);
	}
	if (atomic_load(&t.capture_silent_frames) < 4096 ||
	    atomic_load(&t.silent_frames[0]) < 4096 ||
	    atomic_load(&t.silent_frames[1]) < 4096) {
		fprintf(stderr, "Unavailable quad-speed channels did not become silent\n");
		goto done;
	}
	printf("Unavailable quad-speed channels remain visible and silent\n");
	if (atomic_load(&t.invalid_capture_samples) || atomic_load(&t.invalid_playback_samples)) {
		fprintf(stderr, "Unexpected audio during transitions: capture %u, playback %u samples\n",
			atomic_load(&t.invalid_capture_samples), atomic_load(&t.invalid_playback_samples));
		goto done;
	}
	printf("No out-of-range capture or playback samples during transitions\n");
	result = 0;
done:
	if (app)
		jack_client_close(app);
	if (playback)
		jack_client_close(playback);
	if (capture)
		jack_client_close(capture);
	return result;
}
