# directory of this Makefile's tools/gate (valid when the Makefile is used with `make -C TREE -f REPO/Makefile`)
GATE_DIR := $(dir $(abspath $(lastword $(MAKEFILE_LIST))))tools/gate

CROSS_COMPILE ?= mipsel-linux-

CC      = $(CROSS_COMPILE)gcc
STRIP   = $(CROSS_COMPILE)strip

CFLAGS  = -std=c11 -D_GNU_SOURCE -Os -Wall -Wextra -Werror=implicit-function-declaration
CFLAGS += -fPIC -DMIPS_FPU_LE -Isrc
CFLAGS += -ffunction-sections -fdata-sections -flto
CFLAGS += -fno-asynchronous-unwind-tables -fmerge-all-constants -fno-ident

LDFLAGS  = -shared -fPIC
LDFLAGS += -Wl,-z,max-page-size=0x1000 -Wl,--gc-sections -Wl,--no-as-needed -lm -lpthread -flto
LDFLAGS += -Wl,--version-script=$(SRCDIR)/libaudioProcess.map -Wl,-soname,libaudioProcess.so

AR      = $(CROSS_COMPILE)ar

TARGET  = libaudioProcess.so
TARGET_A = libaudioProcess.a
SRCDIR  = src

# Clean-Room C11 Modules
MOD_SRC = $(addprefix $(SRCDIR)/, \
	aec.c agc.c ns.c hpf.c lpf.c \
	howling.c drc.c eq.c drc_eq.c biquad.c config.c fft.c abi_v1.c)

ALL_SRC = $(MOD_SRC)

OBJS = $(ALL_SRC:.c=.o)

all: $(TARGET) $(TARGET_A)

$(TARGET): $(OBJS) $(SRCDIR)/libaudioProcess.map
	$(CC) $(LDFLAGS) -o $@ $(OBJS)
	$(STRIP) $@

$(TARGET_A): $(OBJS)
	$(AR) rcs $@ $(OBJS)

$(SRCDIR)/%.o: $(SRCDIR)/%.c
	$(CC) $(CFLAGS) -c -o $@ $<

$(SRCDIR)/fft.o: $(SRCDIR)/fft_tables.h

clean:
	rm -f $(OBJS) $(TARGET) $(TARGET_A)

abi-check: $(TARGET)
	@sh scripts/check_abi.sh $(TARGET) $(CROSS_COMPILE)nm

size: $(TARGET)
	@ls -lh $(TARGET)
	@readelf -d $(TARGET) | grep NEEDED
	@echo "Exported symbols:"
	@nm -D --defined-only $(TARGET) | grep -c ' T '

test:
	gcc -std=c11 -D_GNU_SOURCE -DNS_TEST_HOOKS -O2 -rdynamic -Isrc src/aec.c src/agc.c src/ns.c src/biquad.c src/config.c src/hpf.c src/lpf.c src/drc.c src/eq.c src/drc_eq.c src/howling.c src/fft.c src/abi_v1.c tests/unit_tests.c -ldl -lm -o tests/unit_tests_bin
	./tests/unit_tests_bin
	rm -f tests/unit_tests_bin

bench:
	gcc -std=c11 -D_GNU_SOURCE -rdynamic -Isrc -O2 tests/bench_and_test.c -ldl -lm -o tests/bench_bin

process_wav:
	gcc -std=c11 -D_GNU_SOURCE -Isrc -O2 tests/process_wav.c -ldl -lm -o tests/process_wav_bin

eval-quality: process_wav
	python3 scripts/eval_quality_tcd.py $(BASELINE) $(CANDIDATE)

.PHONY: all clean size test bench process_wav eval-quality

# ---- release-gate tests (tools/gate): unit tests and the AEC defect sweep under ASan+UBSan on the host, and as MIPS binaries under QEMU.
# QEMU defaults to the Thingino fork's XBurstR2 model; override with e.g. QEMU="$(PREFIX)/bin/qemu-mipsel -cpu XBurstR2 -L /usr/mipsel-linux-gnu".
GATE_OUT ?= build/gate
QEMU ?= qemu-mipsel -cpu XBurstR2 -L /usr/mipsel-linux-gnu
UNIT_SRC = $(addprefix src/, aec.c agc.c ns.c biquad.c config.c hpf.c lpf.c drc.c eq.c drc_eq.c howling.c fft.c abi_v1.c) tests/unit_tests.c
SWEEP_SRC = $(GATE_DIR)/test/sweep.c src/aec.c src/fft.c src/config.c src/abi_v1.c src/agc.c src/ns.c src/biquad.c src/hpf.c src/lpf.c src/drc.c src/eq.c src/drc_eq.c src/howling.c

test-asan:
	@mkdir -p $(GATE_OUT)
	gcc -std=c11 -D_GNU_SOURCE -DNS_TEST_HOOKS -O1 -g -fsanitize=address,undefined -fno-omit-frame-pointer -rdynamic -Isrc $(UNIT_SRC) -ldl -lm -o $(GATE_OUT)/unit_asan
	$(GATE_OUT)/unit_asan
	gcc -std=c11 -D_GNU_SOURCE -O1 -g -fsanitize=address,undefined -fno-omit-frame-pointer -Isrc $(SWEEP_SRC) -lm -o $(GATE_OUT)/sweep_asan
	$(GATE_OUT)/sweep_asan

test-mips:
	@mkdir -p $(GATE_OUT)
	$(CROSS_COMPILE)gcc -std=c11 -D_GNU_SOURCE -DNS_TEST_HOOKS -DMIPS_FPU_LE -Os -rdynamic -Isrc $(UNIT_SRC) -ldl -lm -o $(GATE_OUT)/unit_mips
	$(QEMU) $(GATE_OUT)/unit_mips
	$(CROSS_COMPILE)gcc -std=c11 -D_GNU_SOURCE -DMIPS_FPU_LE -Os -Isrc $(SWEEP_SRC) -lm -o $(GATE_OUT)/sweep_mips
	$(QEMU) $(GATE_OUT)/sweep_mips

.PHONY: test-asan test-mips
