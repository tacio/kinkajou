ULTRA := .toolchain/ultra
SRC := $(shell find lib cli -name '*.ultra')

kj: $(ULTRA) $(SRC)
	@rm -f $@.new
	$(ULTRA) build cli/main.ultra --lib-dir lib -o $@.new
	@mv -f $@.new $@

$(ULTRA): toolchain/build.sh $(wildcard toolchain/*.patch)
	toolchain/build.sh
	@touch $@

# The parts of `test`, `fuzz` and `formats` do not depend on each other: use make -j.
UNIT := num_test heap_test draft_test kinkajou_test formats_test source_test session_test memory_test
SHARDS := 1 2 3 4 5 6 7 8 9 10

.PHONY: test modules rebuild release model $(UNIT) fuzz-quick fuzz $(SHARDS:%=fuzz-%) save-test formats format-fuzz geo-fuzz bench clean
test: modules model rebuild $(UNIT) fuzz-quick save-test

# Layers, imports, and every module on its own.
modules: $(ULTRA)
	tools/modules.py

# The source that kj carries gives the same kj again.
rebuild: kj
	tools/rebuild.sh ./kj

model: $(ULTRA)
	$(ULTRA) check models/pool.ultra
	$(ULTRA) check models/stop.ultra

$(UNIT): kj
	timeout 120 $(ULTRA) test tests/$@.ultra

fuzz-quick: kj
	tests/fuzz.py ./kj --cases 300

# Output files, when kj is killed or the disk is full.
save-test: kj
	tests/save_test.py ./kj

fuzz: $(SHARDS:%=fuzz-%)
$(SHARDS:%=fuzz-%): kj
	tests/fuzz.py ./kj --cases 2000

# Against Arrow, Polars, DuckDB and GEOS, which uv fetches on the first run.
# The same cases every time, or others with SEED=N.
formats: format-fuzz geo-fuzz
format-fuzz geo-fuzz: kj
	@command -v uv >/dev/null || { echo "make formats needs uv (https://docs.astral.sh/uv/)"; exit 1; }
	tests/$(subst -,_,$@).py ./kj $(if $(SEED),--seed $(SEED))

# The archive and its checksums, in dist/. See docs/releasing.md.
release: rebuild
	tools/release.sh

bench: kj
	bench/run.py ./kj

clean:
	rm -f kj kj.new
