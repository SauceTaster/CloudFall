CC      ?= cc
CFLAGS  ?= -O2 -Wall -Wextra -std=c11

membus_probe: membus_probe.c
	$(CC) $(CFLAGS) -o $@ $<

.PHONY: clean
clean:
	rm -f membus_probe
