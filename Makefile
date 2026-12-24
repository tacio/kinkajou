ULTRA := .toolchain/ultra
SRC := $(shell find lib cli -name '*.ultra')

floe: $(ULTRA) $(SRC)
	@rm -f $@.new
	$(ULTRA) build cli/main.ultra --lib-dir lib -o $@.new
	@mv -f $@.new $@

$(ULTRA): toolchain/build.sh $(wildcard toolchain/*.patch)
	toolchain/build.sh
	@touch $@

# The parts of `test`, `fuzz` and `formats` do not depend on each other: use make -j.
UNIT := num_test floe_test formats_test
SHARDS := 1 2 3 4 5 6 7 8 9 10

.PHONY: test modules model $(UNIT) fuzz-quick fuzz $(SHARDS:%=fuzz-%) formats format-fuzz geo-fuzz bench clean
test: modules model $(UNIT) fuzz-quick

# Layers, imports, and every module on its own.
modules: $(ULTRA)
	tools/modules.py

model: $(ULTRA)
	$(ULTRA) check models/pool.ultra

$(UNIT): floe
	$(ULTRA) test tests/$@.ultra

fuzz-quick: floe
	tests/fuzz.py ./floe --cases 300

fuzz: $(SHARDS:%=fuzz-%)
$(SHARDS:%=fuzz-%): floe
	tests/fuzz.py ./floe --cases 2000

# Against Arrow, Polars, DuckDB and GEOS, which uv fetches on the first run.
formats: format-fuzz geo-fuzz
format-fuzz geo-fuzz: floe
	@command -v uv >/dev/null || { echo "make formats needs uv (https://docs.astral.sh/uv/)"; exit 1; }
	tests/$(subst -,_,$@).py ./floe

bench: floe
	bench/run.py ./floe

clean:
	rm -f floe floe.new
