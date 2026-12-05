# Openface Mixer — common developer tasks. Run `make help`.
CC      ?= cc
CFLAGS  ?= -O2 -Wall -Wextra -Wno-unused-parameter
PW_FLAGS = $(shell pkg-config --cflags --libs libpipewire-0.3 libusb-1.0)
ENGINE   = engine/openface-mixer-engine

.PHONY: all engine routing-prototype test-routing-prototype test-desktop-audio run run-engine test lint install uninstall clean help

all: engine ## Build everything (just the engine; the GUI is plain Python)

engine: $(ENGINE) ## Build the C mixer engine

ENGINE_SRC = engine/openface-mixer-engine.c engine/backend_digiface.c engine/digiface_usb.c \
	     engine/fireface_fw.c engine/fireface_usb.c engine/hdspe.c engine/matrix_file.c
ENGINE_HDR = engine/backend.h engine/digiface_usb.h engine/fireface_fw.h engine/fireface_usb.h \
	     engine/hdspe.h engine/matrix_file.h \
	     engine/shm_layout.h

$(ENGINE): $(ENGINE_SRC) $(ENGINE_HDR)
	$(CC) $(CFLAGS) $(LDFLAGS) -pthread -o $@ $(ENGINE_SRC) $(PW_FLAGS) -lm

routing-prototype: engine/openface-routing-prototype ## Build the standalone JACK routing experiment

engine/openface-routing-prototype: engine/openface-routing-prototype.c
	$(CC) $(CFLAGS) $(LDFLAGS) -o $@ $< $(shell pkg-config --cflags --libs jack)

test-routing-prototype: routing-prototype ## Test standalone and integrated routing on private PipeWire
	CC="$(CC)" python3 tests/run_routing_prototype_test.py

test-desktop-audio: ## Test desktop sink/source routing on private PipeWire
	CC="$(CC)" python3 -m tests.test_desktop_split_integration

run: engine ## Run the GUI from the source tree (starts the local engine build if none is running)
	python3 -m openface_mixer

run-engine: engine ## Run the engine in the foreground (stop the systemd service first; DEVICE=ff802|ufxfw|ff802usb|ucx2|ufx|ufx2|ufx3|ufxplus|ff800|ff400|raydat|aio|aiopro|aes)
	./$(ENGINE) --device $(or $(DEVICE),digiface)

test: ## Run the unit tests (no audio hardware or display needed)
	python3 -m unittest discover -s tests -t . -v
	$(CC) $(CFLAGS) -o tests/test_digiface_usb tests/test_digiface_usb.c engine/digiface_usb.c \
		engine/backend_digiface.c $(shell pkg-config --cflags libusb-1.0) -lm
	./tests/test_digiface_usb
	$(CC) $(CFLAGS) -o tests/test_fireface_fw tests/test_fireface_fw.c engine/fireface_fw.c -lm
	./tests/test_fireface_fw
	$(CC) $(CFLAGS) -o tests/test_fireface_usb tests/test_fireface_usb.c engine/fireface_usb.c \
		engine/fireface_fw.c -lm
	./tests/test_fireface_usb
	$(CC) $(CFLAGS) -o tests/test_hdspe tests/test_hdspe.c engine/hdspe.c -lm
	./tests/test_hdspe
	$(CC) $(CFLAGS) -o tests/test_matrix_file tests/test_matrix_file.c engine/matrix_file.c -lm
	./tests/test_matrix_file
	$(CC) $(CFLAGS) -pthread -o tests/test_engine_loop tests/test_engine_loop.c \
		$(filter-out engine/openface-mixer-engine.c,$(ENGINE_SRC)) $(PW_FLAGS) -lm
	./tests/test_engine_loop

lint: ## Byte-compile and run pyflakes (syntax errors, unused imports, undefined names)
	python3 -m compileall -q openface_mixer tests
	python3 -m pyflakes openface_mixer tests

install: ## Install for the current user (~/.local, or PREFIX=...). Packages: DESTDIR=... PREFIX=/usr
	./scripts/install.sh

uninstall: ## Remove the user install (keeps saved mixes)
	./scripts/uninstall.sh

clean: ## Remove build output
	rm -f $(ENGINE) engine/openface-routing-prototype tests/test_digiface_usb tests/test_fireface_fw tests/test_fireface_usb tests/test_hdspe \
		tests/test_matrix_file tests/test_engine_loop
	find . -name __pycache__ -prune -exec rm -rf {} +

help: ## Show this help
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-11s %s\n", $$1, $$2}'
