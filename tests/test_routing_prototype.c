#include <jack/jack.h>
#include <stdatomic.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#define CHANNELS 2
#define PORTS (CHANNELS * 2)

struct test_data {
	jack_port_t *sources[PORTS];
	jack_port_t *sinks[PORTS];
	atomic_uint received;
};

static const float values[PORTS] = { 0.125f, 0.25f, 0.5f, 0.75f };

static int send_audio(jack_nframes_t frames, void *arg)
{
	struct test_data *test = arg;
	for (int i = 0; i < PORTS; i++) {
		float *buffer = jack_port_get_buffer(test->sources[i], frames);
		for (jack_nframes_t n = 0; n < frames; n++)
			buffer[n] = values[i];
	}
	return 0;
}

static int receive_audio(jack_nframes_t frames, void *arg)
{
	struct test_data *test = arg;
	for (int i = 0; i < PORTS; i++) {
		const float *buffer = jack_port_get_buffer(test->sinks[i], frames);
		for (jack_nframes_t n = 0; n < frames; n++)
			if (buffer[n] != values[i])
				return 0;
	}
	atomic_fetch_add_explicit(&test->received, frames, memory_order_relaxed);
	return 0;
}

struct duplex_data {
	jack_port_t *sources[CHANNELS];
	jack_port_t *sinks[CHANNELS];
	float sent[CHANNELS];
	float expected[CHANNELS];
	atomic_uint received;
};

static int duplex_audio(jack_nframes_t frames, void *arg)
{
	struct duplex_data *data = arg;
	int matched = 1;
	for (int i = 0; i < CHANNELS; i++) {
		float *output = jack_port_get_buffer(data->sources[i], frames);
		const float *input = jack_port_get_buffer(data->sinks[i], frames);
		for (jack_nframes_t n = 0; n < frames; n++) {
			output[n] = data->sent[i];
			if (input[n] != data->expected[i])
				matched = 0;
		}
	}
	if (matched)
		atomic_fetch_add_explicit(&data->received, frames, memory_order_relaxed);
	return 0;
}

static int test_duplex(void)
{
	struct duplex_data hw = { .sent = { 0.125f, 0.25f }, .expected = { 0.5f, 0.75f } };
	struct duplex_data app = { .sent = { 0.5f, 0.75f }, .expected = { 0.125f, 0.25f } };
	jack_status_t status;
	int result = 1;
	jack_client_t *hardware = jack_client_open("ofm-test-hardware", JackNoStartServer, &status);
	if (!hardware)
		return fprintf(stderr, "Cannot open hardware test client: 0x%x\n", status), 1;
	jack_client_t *application = jack_client_open("ofm-test-app", JackNoStartServer, &status);
	if (!application) {
		fprintf(stderr, "Cannot open application test client: 0x%x\n", status);
		goto close_hardware;
	}
	for (int i = 0; i < CHANNELS; i++) {
		char name[32];
		snprintf(name, sizeof(name), "send_%d", i + 1);
		hw.sources[i] = jack_port_register(hardware, name, JACK_DEFAULT_AUDIO_TYPE, JackPortIsOutput, 0);
		app.sources[i] = jack_port_register(application, name, JACK_DEFAULT_AUDIO_TYPE, JackPortIsOutput, 0);
		snprintf(name, sizeof(name), "receive_%d", i + 1);
		hw.sinks[i] = jack_port_register(hardware, name, JACK_DEFAULT_AUDIO_TYPE, JackPortIsInput, 0);
		app.sinks[i] = jack_port_register(application, name, JACK_DEFAULT_AUDIO_TYPE, JackPortIsInput, 0);
		if (!hw.sources[i] || !app.sources[i] || !hw.sinks[i] || !app.sinks[i]) {
			fprintf(stderr, "Cannot register duplex test ports\n");
			goto close_application;
		}
	}
	if (jack_set_process_callback(hardware, duplex_audio, &hw) ||
	    jack_set_process_callback(application, duplex_audio, &app) ||
	    jack_activate(hardware) || jack_activate(application)) {
		fprintf(stderr, "Cannot activate duplex test clients\n");
		goto close_application;
	}
	for (int i = 0; i < CHANNELS; i++) {
		char capture_in[80], capture_out[80], playback_in[80], playback_out[80];
		snprintf(capture_in, sizeof(capture_in), "ofm-routing-prototype:hardware_capture_in_%d", i + 1);
		snprintf(capture_out, sizeof(capture_out), "ofm-routing-prototype:capture_out_%d", i + 1);
		snprintf(playback_in, sizeof(playback_in), "ofm-routing-prototype:playback_in_%d", i + 1);
		snprintf(playback_out, sizeof(playback_out), "ofm-routing-prototype:hardware_playback_out_%d", i + 1);
		if (jack_connect(hardware, jack_port_name(hw.sources[i]), capture_in) ||
		    jack_connect(application, capture_out, jack_port_name(app.sinks[i])) ||
		    jack_connect(application, jack_port_name(app.sources[i]), playback_in) ||
		    jack_connect(hardware, playback_out, jack_port_name(hw.sinks[i]))) {
			fprintf(stderr, "Cannot connect duplex test channel %d\n", i + 1);
			goto close_application;
		}
	}
	for (int i = 0; i < 100; i++) {
		if (atomic_load_explicit(&hw.received, memory_order_relaxed) >= 4096 &&
		    atomic_load_explicit(&app.received, memory_order_relaxed) >= 4096) {
			puts("Duplex hardware and application received the correct audio");
			result = 0;
			break;
		}
		usleep(100000);
	}
	if (result)
		fprintf(stderr, "Duplex timeout: hardware %u frames, application %u frames\n",
			atomic_load(&hw.received), atomic_load(&app.received));
close_application:
	jack_client_close(application);
close_hardware:
	jack_client_close(hardware);
	return result;
}

int main(int argc, char **argv)
{
	if (argc == 2 && strcmp(argv[1], "--duplex") == 0)
		return test_duplex();
	struct test_data test = { 0 };
	jack_status_t status;
	int result = 1;
	jack_client_t *source = jack_client_open("ofm-test-source", JackNoStartServer, &status);
	if (!source) {
		fprintf(stderr, "Cannot open test source: 0x%x\n", status);
		return 1;
	}
	jack_client_t *sink = jack_client_open("ofm-test-sink", JackNoStartServer, &status);
	if (!sink) {
		fprintf(stderr, "Cannot open test sink: 0x%x\n", status);
		goto close_source;
	}
	for (int i = 0; i < PORTS; i++) {
		char name[16];
		snprintf(name, sizeof(name), "audio_%d", i + 1);
		test.sources[i] = jack_port_register(source, name, JACK_DEFAULT_AUDIO_TYPE,
						    JackPortIsOutput, 0);
		test.sinks[i] = jack_port_register(sink, name, JACK_DEFAULT_AUDIO_TYPE,
						  JackPortIsInput, 0);
		if (!test.sources[i] || !test.sinks[i]) {
			fprintf(stderr, "Cannot register test port %s\n", name);
			goto close_sink;
		}
	}
	if (jack_set_process_callback(source, send_audio, &test) ||
	    jack_set_process_callback(sink, receive_audio, &test) ||
	    jack_activate(source) || jack_activate(sink)) {
		fprintf(stderr, "Cannot activate test clients\n");
		goto close_sink;
	}
	for (int i = 0; i < PORTS; i++) {
		char input[80], output[80];
		const char *direction = i < CHANNELS ? "capture" : "playback";
		unsigned int channel = (unsigned int)(i % CHANNELS) + 1;
		snprintf(input, sizeof(input), "ofm-routing-prototype:%s%s_in_%u",
			 i < CHANNELS ? "hardware_" : "", direction, channel);
		snprintf(output, sizeof(output), "ofm-routing-prototype:%s%s_out_%u",
			 i < CHANNELS ? "" : "hardware_", direction, channel);
		if (jack_connect(source, jack_port_name(test.sources[i]), input) ||
		    jack_connect(sink, output, jack_port_name(test.sinks[i]))) {
			fprintf(stderr, "Cannot connect test channel %d\n", i + 1);
			goto close_sink;
		}
	}
	for (int i = 0; i < 100; i++) {
		if (atomic_load_explicit(&test.received, memory_order_relaxed) >= 4096) {
			printf("Four distinct capture/playback channels passed without crosstalk\n");
			result = 0;
			break;
		}
		usleep(100000);
	}
	if (result)
		fprintf(stderr, "Timed out waiting for matching audio on all four channels\n");
close_sink:
	jack_client_close(sink);
close_source:
	jack_client_close(source);
	return result;
}
