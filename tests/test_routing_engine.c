/* Run the real PipeWire routing code with a fake hardware identity and no device access. */
#define main engine_main
#include "../engine/openface-mixer-engine.c"
#undef main

static struct data test_data;
static struct ofm_shm test_shm;
static bool test_is_open(void *h)
{
	return true;
}

static struct ofm_backend test_backend = {
	.key = "selftest",
	.name = "Test Device",
	.out_node_prefix = "alsa_output.ofmtest",
	.is_open = test_is_open,
};

static void change_speed(void *userdata, int signal_number)
{
	struct data *d = userdata;
	(void)signal_number;
	d->shm->rate = d->shm->rate == 96000 ? 192000 : 96000;
	pw_tick(d);
}

static void reload_config(void *userdata, int signal_number)
{
	struct data *d = userdata;
	(void)signal_number;
	d->shm->pw_reload++;
	pw_tick(d);
}

static void change_capture_gain(void *userdata, int signal_number)
{
	struct data *d = userdata;
	(void)signal_number;
	float current = capture_gain_load(d->shm, 0);
	capture_gain_store(d->shm, 0, current == 0.5f ? 0.25f : 0.5f);
}

static void reset_speed(void *userdata, int signal_number)
{
	struct data *d = userdata;
	(void)signal_number;
	d->shm->rate = 48000;
	pw_tick(d);
}

static void mute_capture_gain(void *userdata, int signal_number)
{
	struct data *d = userdata;
	(void)signal_number;
	capture_gain_store(d->shm, 0, 0.0f);
}

static void tick(void *userdata, uint64_t expirations)
{
	struct data *d = userdata;
	(void)expirations;
	d->hw_ticks++;
	pw_tick(d);
}

int main(int argc, char **argv)
{
	struct data *d = &test_data;
	d->be = &test_backend;
	d->shm = &test_shm;
	d->pw = &pw_real;
	spa_list_init(&d->links);
	capture_levels_load(d, true);
	nodes_load(d);
	pw_init(&argc, &argv);
	d->loop = pw_main_loop_new(NULL);
	if (!d->loop)
		return fprintf(stderr, "Cannot create test PipeWire loop\n"), 1;
	d->context = pw_context_new(pw_main_loop_get_loop(d->loop), NULL, 0);
	if (!d->context)
		return fprintf(stderr, "Cannot create test PipeWire context\n"), 1;
	pw_loop_add_signal(pw_main_loop_get_loop(d->loop), SIGINT, do_quit, d);
	pw_loop_add_signal(pw_main_loop_get_loop(d->loop), SIGTERM, do_quit, d);
	pw_loop_add_signal(pw_main_loop_get_loop(d->loop), SIGUSR1, change_speed, d);
	pw_loop_add_signal(pw_main_loop_get_loop(d->loop), SIGUSR2, reload_config, d);
	pw_loop_add_signal(pw_main_loop_get_loop(d->loop), SIGRTMIN, change_capture_gain, d);
	pw_loop_add_signal(pw_main_loop_get_loop(d->loop), SIGRTMIN + 1, reset_speed, d);
	pw_loop_add_signal(pw_main_loop_get_loop(d->loop), SIGRTMIN + 2, mute_capture_gain, d);
	pw_connect(d);
	if (!d->core)
		return fprintf(stderr, "Cannot connect test engine to PipeWire\n"), 1;
	struct spa_source *timer = pw_loop_add_timer(pw_main_loop_get_loop(d->loop), tick, d);
	struct timespec interval = { 0, HW_TICK_MS * 1000000L };
	pw_loop_update_timer(pw_main_loop_get_loop(d->loop), timer, &interval, &interval, false);
	pw_main_loop_run(d->loop);
	pw_loop_destroy_source(pw_main_loop_get_loop(d->loop), timer);
	if (d->core)
		pw_drop(d);
	nodes_free(d);
	pw_context_destroy(d->context);
	pw_main_loop_destroy(d->loop);
	pw_deinit();
	return 0;
}
